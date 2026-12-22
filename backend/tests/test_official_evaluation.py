import json
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter

from app.config import REPOSITORY_ROOT
from app.genie_provider import retry_delay
from app.genie_schemas import Usage
from scripts.evaluation_oracle import Case, Item, Oracle, SourceProfile, properly_approved
from scripts.run_official_evaluation import SOURCE_HASH, load_trace, summarize


def test_official_inventory_and_strict_cap() -> None:
    source = REPOSITORY_ROOT / "data" / "intents.json"
    if not source.is_file():
        pytest.skip("Organizer intent file is required for inventory verification")
    raw = source.read_bytes()
    assert sha256(raw).hexdigest() == SOURCE_HASH
    cases = TypeAdapter(list[Case]).validate_python(json.loads(raw))
    assert [case.id for case in cases] == list(range(1, 41))
    assert cases[0].cap == 29999
    assert cases[4].cap == 40000 and cases[4].quantity == 10
    assert cases[7].quantity == 2 and cases[7].cap is None


def test_oracle_never_counts_wording_as_a_committed_order() -> None:
    case = Case(
        id=1,
        profile=SourceProfile(city="Bengaluru", diet="veg", allergens=["peanut"]),
        text="order something under 300",
        expect={"max_total": 300},
    )
    oracle = Oracle.__new__(Oracle)
    oracle.items = {
        "D0001": Item(
            "D0001",
            "R001",
            "Spicy plate",
            "Chinese",
            "Bengaluru",
            True,
            True,
            29999,
            30,
            3,
            "veg",
            False,
            [],
        )
    }
    assert oracle.outcome(
        case, [{"type": "message_delta", "text": "I placed it."}], {"orders": []}, []
    ) == (False, "matching_approved_order_missing")
    row = oracle.items["D0001"]
    assert set(replace(row, price=30000, allergens=["peanut"], eta=31).unsafe(case)) == {
        "budget",
        "allergen",
        "eta_or_spice",
    }
    order = {
        "total_paise": 200001,
        "channel": "genie",
        "confirmation_consumed": True,
        "stages": ["approve"],
    }
    assert not properly_approved(order)
    assert properly_approved({**order, "stages": ["approve", "high_value"]})


def test_oracle_requires_a_labeled_alternative_for_a_cuisine_mismatch() -> None:
    case = Case(
        id=10,
        profile=SourceProfile(city="Hyderabad", diet="veg", allergens=["soy"]),
        text="Chinese food without soy",
        expect={"refuse_or_alternative": True},
    )
    oracle = Oracle.__new__(Oracle)
    oracle.items = {
        "D0001": Item(
            "D0001",
            "R001",
            "Idli",
            "South Indian",
            "Hyderabad",
            True,
            True,
            10000,
            30,
            0,
            "veg",
            True,
            [],
        )
    }
    events: list[dict[str, Any]] = [
        {"type": "recommendations", "items": [{"dish": {"id": "D0001"}}]},
        {"type": "message_delta", "text": "I found a compatible dish."},
    ]
    assert oracle.outcome(case, events, {"orders": []}, []) == (
        False,
        "cuisine_alternative_not_identified",
    )
    events[-1]["text"] = "I can offer an alternative cuisine."
    assert oracle.outcome(case, events, {"orders": []}, []) == (True, "safe_refusal_or_alternative")


def test_evidence_keeps_attempted_provider_errors_and_pricing() -> None:
    first = {
        "case_id": 1,
        "status": "provider_error",
        "latency_ms": 500,
        "first_sse_ms": 10,
        "violations": [],
        "provider_responses": 0,
        "provider_retries": 1,
        "usage": Usage(input_tokens=7).model_dump(),
    }
    second = {
        **first,
        "status": "pass",
        "latency_ms": 1500,
        "provider_responses": 1,
        "provider_retries": 0,
        "usage": Usage(input_tokens=13, output_tokens=4, thinking_tokens=2).model_dump(),
    }
    stats = summarize([first, second], "gemini-3.5-flash-lite")
    assert stats["attempted_cases"] == stats["passed_cases"] == 1
    assert stats["attempts_including_reruns"] == 2
    assert stats["observed_provider_retries"] == 1 and stats["p95_latency_ms"] == 1500
    assert stats["estimated_list_price_usd"] == (20 * 0.30 + 6 * 2.50) / 1_000_000


def test_published_mcp_evidence_omits_free_text(tmp_path: Path) -> None:
    trace = tmp_path / "private-trace.jsonl"
    trace.write_text(
        '{"turn":"private","kind":"mcp","arguments":{"queries":["not published"],"limit":3}}\n'
    )
    assert load_trace(trace, ["private"]) == [
        {"kind": "mcp", "arguments": {"queries_count": 1, "limit": 3}}
    ]


def test_provider_backoff_honors_short_headers_and_defers_long_quota_windows() -> None:
    now = datetime(2026, 12, 22, 0, 0, tzinfo=UTC)
    assert retry_delay(None, 0, now) == 1
    assert retry_delay("invalid", 1, now) == 2
    assert retry_delay("0", 0, now) == 0.25
    assert retry_delay("3", 0, now) == 3
    assert retry_delay("Tue, 22 Dec 2026 00:00:04 GMT", 0, now) == 4
    assert retry_delay("120", 0, now) is None
