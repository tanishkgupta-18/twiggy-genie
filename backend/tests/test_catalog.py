import csv
import hashlib
import json
from datetime import time
from pathlib import Path
from typing import Any

import pytest
from conftest import run_migration
from sqlalchemy import Engine, func, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import REPOSITORY_ROOT
from app.models import Base, Dish, Restaurant
from scripts.ingest_catalog import DatasetError, ingest_catalog


def test_empty_upgrade_downgrade_upgrade_and_schema_parity(empty_postgres: Engine) -> None:
    assert inspect(empty_postgres).get_table_names() == []
    run_migration(empty_postgres, "upgrade")
    expected = set(Base.metadata.tables) | {"alembic_version"}
    assert set(inspect(empty_postgres).get_table_names()) == expected
    run_migration(empty_postgres, "check")
    run_migration(empty_postgres, "downgrade")
    assert inspect(empty_postgres).get_table_names() == ["alembic_version"]
    run_migration(empty_postgres, "upgrade")
    run_migration(empty_postgres, "check")
    assert set(inspect(empty_postgres).get_table_names()) == expected


def write_pair(path: Path, stem: str, rows: list[dict[str, Any]]) -> None:
    (path / f"{stem}.json").write_text(json.dumps(rows), encoding="utf-8")
    with (path / f"{stem}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: ";".join(v) if isinstance(v, list) else v for k, v in row.items()})


@pytest.fixture
def small_catalog(tmp_path: Path) -> Path:
    write_pair(
        tmp_path,
        "restaurants",
        [
            {
                "id": "R001",
                "name": "Test restaurant",
                "city": "Pune",
                "cuisine": "Biryani",
                "description": "Untrusted source text",
                "lat": 18.5,
                "lng": 73.8,
                "rating": 4.3,
                "open_hours": "18:00-02:00",
                "is_open": True,
                "price_band": 2,
            }
        ],
    )
    write_pair(
        tmp_path,
        "dishes",
        [
            {
                "id": "D0001",
                "restaurant_id": "R001",
                "name": "Test dish",
                "veg_type": "veg",
                "jain_friendly": True,
                "spice_level": 0,
                "allergens": [],
                "price": 234,
                "prep_minutes": 12,
                "rating": 4.5,
            }
        ],
    )
    return tmp_path


def test_repeat_import_and_foreign_key(migrated_postgres: Engine, small_catalog: Path) -> None:
    first = ingest_catalog(migrated_postgres, small_catalog)
    assert ingest_catalog(migrated_postgres, small_catalog) == first
    assert first["database"] == {"restaurants": 1, "dishes": 1}
    with Session(migrated_postgres) as session:
        dish = session.get(Dish, "D0001")
        restaurant = session.get(Restaurant, "R001")
        assert dish is not None and dish.price_paise == 23400 and dish.orderable
        assert restaurant is not None and restaurant.closes_at == time(2)
        with pytest.raises(IntegrityError):
            session.execute(update(Dish).where(Dish.id == "D0001").values(restaurant_id="R999"))
            session.commit()


@pytest.mark.parametrize(
    ("stem", "field", "value", "error"),
    [
        ("restaurants", "open_hours", "18:00-25:00", "Invalid opening hours"),
        ("restaurants", "lat", 91.0, "record 1 is invalid"),
        ("dishes", "restaurant_id", "R999", "Orphan dish"),
        ("dishes", "veg_type", "unknown", "record 1 is invalid"),
        ("dishes", "prep_minutes", 0, "record 1 is invalid"),
        ("dishes", "price", -1, "record 1 is invalid"),
    ],
)
def test_rejects_malformed_input_without_writes(
    migrated_postgres: Engine,
    small_catalog: Path,
    stem: str,
    field: str,
    value: object,
    error: str,
) -> None:
    records = json.loads((small_catalog / f"{stem}.json").read_text(encoding="utf-8"))
    records[0][field] = value
    write_pair(small_catalog, stem, records)
    with pytest.raises(DatasetError, match=error):
        ingest_catalog(migrated_postgres, small_catalog)
    with Session(migrated_postgres) as session:
        assert session.scalar(select(func.count()).select_from(Restaurant)) == 0
        assert session.scalar(select(func.count()).select_from(Dish)) == 0


def test_rejects_csv_json_mismatch(migrated_postgres: Engine, small_catalog: Path) -> None:
    csv_path = small_catalog / "dishes.csv"
    csv_path.write_text(
        csv_path.read_text(encoding="utf-8").replace("234", "235"), encoding="utf-8"
    )
    with pytest.raises(DatasetError, match="JSON mismatch"):
        ingest_catalog(migrated_postgres, small_catalog)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"allergens": ["not_a_source_label"]}, "unknown_allergen"),
        ({"veg_type": "egg", "jain_friendly": True}, "contradictory_jain_tag"),
        ({"name": "Paneer curry"}, "ingredient_label_conflict"),
    ],
)
def test_quarantines_unsafe_metadata(
    migrated_postgres: Engine,
    small_catalog: Path,
    change: dict[str, Any],
    reason: str,
) -> None:
    records = json.loads((small_catalog / "dishes.json").read_text(encoding="utf-8"))
    records[0].update(change)
    write_pair(small_catalog, "dishes", records)
    report = ingest_catalog(migrated_postgres, small_catalog)
    assert report["quarantined"] == {"D0001": reason}
    assert report["database_non_orderable_dishes"] == 1
    with Session(migrated_postgres) as session:
        dish = session.get(Dish, "D0001")
        assert dish is not None and not dish.orderable and dish.quarantine_reason == reason


def test_supplied_catalog_and_hashes(migrated_postgres: Engine) -> None:
    directory = REPOSITORY_ROOT / "data"
    if not (directory / "restaurants.json").is_file():
        pytest.skip("The organizer dataset is not present in this checkout")
    originals = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}
    report = ingest_catalog(migrated_postgres, directory)
    assert report == ingest_catalog(migrated_postgres, directory)
    assert report["source"] == report["database"] == {"restaurants": 120, "dishes": 3000}
    assert report["quarantined"] == {}
    assert report["database_closed_restaurants"] == 9
    assert originals == {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()
    }
    original = json.loads((directory / "restaurants.json").read_text(encoding="utf-8"))[6]
    with Session(migrated_postgres) as session:
        restaurant = session.get(Restaurant, original["id"])
        assert restaurant is not None and restaurant.description == original["description"]
