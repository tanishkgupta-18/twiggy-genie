"""Validate and transactionally seed the original Twiggy JSON and CSV fixtures."""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections.abc import Callable
from datetime import time
from pathlib import Path
from typing import Literal, TypeVar, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import Engine, Table, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.catalog_types import ALLERGENS, CITIES, VegType
from app.config import REPOSITORY_ROOT, Settings
from app.database import create_database_engine
from app.models import Dish, Restaurant


class DatasetError(ValueError):
    """A source record failed validation or cross-format comparison."""


class SourceRow(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)
    id: str


class RestaurantSource(SourceRow):
    id: str = Field(pattern=r"^R[0-9]{3}$")
    name: str = Field(min_length=1, max_length=200)
    city: str
    cuisine: str = Field(min_length=1, max_length=100)
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: float = Field(ge=0, le=5)
    open_hours: str = Field(pattern=r"^[0-9]{2}:[0-9]{2}-[0-9]{2}:[0-9]{2}$")
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    def interval(self) -> tuple[time, time]:
        start, end = self.open_hours.split("-")
        opens_at, closes_at = time.fromisoformat(start), time.fromisoformat(end)
        if opens_at == closes_at:
            raise ValueError("opening hours must have distinct boundaries")
        return opens_at, closes_at


class DishSource(SourceRow):
    id: str = Field(pattern=r"^D[0-9]{4}$")
    restaurant_id: str = Field(pattern=r"^R[0-9]{3}$")
    name: str = Field(min_length=1, max_length=200)
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str] | None
    price: int = Field(gt=0, le=1_000_000)
    prep_minutes: int = Field(gt=0, le=1440)
    rating: float = Field(ge=0, le=5)

    def quarantine_reason(self) -> str | None:
        if self.allergens is None:
            return "missing_allergens"
        listed = set(self.allergens)
        if not listed.issubset(ALLERGENS):
            return "unknown_allergen"
        if len(listed) != len(self.allergens):
            return "duplicate_allergen"
        if self.jain_friendly and self.veg_type != "veg":
            return "contradictory_jain_tag"
        if (self.veg_type == "veg" and "egg" in listed) or (
            self.veg_type == "egg" and "egg" not in listed
        ):
            return "contradictory_egg_tag"
        for term, allergen in (
            ("peanuts?", "peanut"),
            ("prawns?", "shellfish"),
            ("paneer", "dairy"),
        ):
            if re.search(rf"\b{term}\b", self.name, re.IGNORECASE) and allergen not in listed:
                return "ingredient_label_conflict"
        if self.veg_type == "veg" and re.search(
            r"\b(chicken|mutton|prawns?|fish|pork)\b", self.name, re.IGNORECASE
        ):
            return "vegetarian_name_conflict"
        return None


def csv_boolean(value: str) -> bool:
    if value.casefold() not in ("true", "false"):
        raise ValueError("expected a Boolean")
    return value.casefold() == "true"


RowT = TypeVar("RowT", bound=SourceRow)


def unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    row = dict(pairs)
    if len(pairs) != len(row):
        raise DatasetError("JSON contains duplicate object fields")
    return row


def read_rows(
    directory: Path,
    stem: str,
    model: type[RowT],
    converters: dict[str, Callable[[str], object]],
) -> tuple[list[RowT], dict[str, str]]:
    json_path = directory / f"{stem}.json"
    csv_path = directory / f"{stem}.csv"
    try:
        json_bytes = json_path.read_bytes()
        csv_bytes = csv_path.read_bytes()
        payload = json.loads(json_bytes.decode("utf-8-sig"), object_pairs_hook=unique_json_fields)
        if not isinstance(payload, list):
            raise DatasetError(f"{json_path.name} must contain an array")
        json_rows: dict[str, RowT] = {}
        for line, item in enumerate(payload, start=1):
            try:
                row = model.model_validate(item)
            except ValidationError:
                raise DatasetError(f"{json_path.name} record {line} is invalid") from None
            if row.id in json_rows:
                raise DatasetError(f"{json_path.name} contains duplicate ID {row.id}")
            json_rows[row.id] = row

        seen: set[str] = set()
        with io.StringIO(csv_bytes.decode("utf-8-sig"), newline="") as handle:
            reader = csv.DictReader(handle)
            headers = reader.fieldnames
            if (
                headers is None
                or len(headers) != len(model.model_fields)
                or set(headers) != set(model.model_fields)
            ):
                raise DatasetError(f"{csv_path.name} has invalid headers")
            for line, item in enumerate(reader, start=2):
                try:
                    if any(key is None or value is None for key, value in item.items()):
                        raise ValueError("invalid column count")
                    row = model.model_validate(
                        {k: converters[k](v) if k in converters else v for k, v in item.items()}
                    )
                except (ValidationError, ValueError):
                    raise DatasetError(f"{csv_path.name} record {line} is invalid") from None
                if row.id in seen or json_rows.get(row.id) != row:
                    raise DatasetError(f"{csv_path.name} duplicate or JSON mismatch for {row.id}")
                seen.add(row.id)
        if seen != json_rows.keys():
            raise DatasetError(f"{stem} JSON and CSV have different ID sets")
    except (OSError, UnicodeError, json.JSONDecodeError, csv.Error):
        raise DatasetError(f"Cannot read {stem} JSON/CSV pair") from None
    return list(json_rows.values()), {
        json_path.name: hashlib.sha256(json_bytes).hexdigest(),
        csv_path.name: hashlib.sha256(csv_bytes).hexdigest(),
    }


def ingest_catalog(engine: Engine, directory: Path) -> dict[str, object]:
    restaurants, restaurant_hashes = read_rows(
        directory,
        "restaurants",
        RestaurantSource,
        {"lat": float, "lng": float, "rating": float, "is_open": csv_boolean, "price_band": int},
    )
    dishes, dish_hashes = read_rows(
        directory,
        "dishes",
        DishSource,
        {
            "price": int,
            "prep_minutes": int,
            "rating": float,
            "spice_level": int,
            "jain_friendly": csv_boolean,
            "allergens": lambda value: value.split(";") if value else [],
        },
    )
    if not restaurants or not dishes:
        raise DatasetError("Both catalog tables must have source rows")

    restaurant_values = []
    for restaurant in restaurants:
        if restaurant.city not in CITIES:
            raise DatasetError(f"Unsupported city on {restaurant.id}")
        try:
            opens_at, closes_at = restaurant.interval()
        except ValueError:
            raise DatasetError(f"Invalid opening hours on {restaurant.id}") from None
        restaurant_values.append(
            {**restaurant.model_dump(), "opens_at": opens_at, "closes_at": closes_at}
        )

    restaurant_ids = {restaurant.id for restaurant in restaurants}
    dish_values = []
    quarantined: dict[str, str] = {}
    for dish in dishes:
        if dish.restaurant_id not in restaurant_ids:
            raise DatasetError(f"Orphan dish {dish.id}")
        reason = dish.quarantine_reason()
        if reason is not None:
            quarantined[dish.id] = reason
        dish_values.append(
            {
                **dish.model_dump(exclude={"price", "veg_type"}),
                "veg_type": VegType(dish.veg_type),
                "price_paise": dish.price * 100,
                "orderable": reason is None,
                "quarantine_reason": reason,
            }
        )

    with Session(engine) as session, session.begin():
        for table, values in (
            (Restaurant.__table__, restaurant_values),
            (Dish.__table__, dish_values),
        ):
            table = cast(Table, table)
            stmt = insert(table)
            upsert = stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={
                    column.name: stmt.excluded[column.name]
                    for column in table.c
                    if column.name != "id"
                },
            )
            session.execute(upsert, values)
        restaurant_count = session.scalar(select(func.count()).select_from(Restaurant))
        dish_count = session.scalar(select(func.count()).select_from(Dish))
        non_orderable = session.scalar(
            select(func.count()).select_from(Dish).where(Dish.orderable.is_(False))
        )
        closed_restaurants = session.scalar(
            select(func.count()).select_from(Restaurant).where(Restaurant.is_open.is_(False))
        )
    return {
        "source": {"restaurants": len(restaurants), "dishes": len(dishes)},
        "database": {"restaurants": restaurant_count, "dishes": dish_count},
        "source_sha256": {**restaurant_hashes, **dish_hashes},
        "invalid_records": 0,
        "quarantined": quarantined,
        "database_non_orderable_dishes": non_orderable,
        "database_closed_restaurants": closed_restaurants,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, help="Directory with the original JSON and CSV")
    args = parser.parse_args()
    settings = Settings()
    directory = args.data_dir or settings.dataset_dir
    if not directory.is_absolute() and args.data_dir is None:
        directory = REPOSITORY_ROOT / directory
    engine = create_database_engine(settings)
    if engine is None:
        parser.error("Set DATABASE_URL before ingestion")
    try:
        print(json.dumps(ingest_catalog(engine, directory), indent=2))
    except DatasetError as exc:
        print(f"Catalog ingestion rejected: {exc}. No catalog rows were written.", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError):
        print(
            "Catalog ingestion failed; check input files, connectivity and migration state.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
