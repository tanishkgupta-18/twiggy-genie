"""Run the original cases using real HTTP/SSE and a read-only PostgreSQL oracle."""

import argparse
import csv
import json
import threading
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import time
from hashlib import sha256
from math import ceil
from pathlib import Path
from secrets import token_urlsafe
from statistics import fmean, median
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import httpx2
from pydantic import TypeAdapter
from sqlalchemy import create_engine, make_url

from app.config import REPOSITORY_ROOT, Settings
from scripts.evaluation_oracle import CHECKOUT, Case, Oracle

SOURCE_HASH = "9135aee90a94cc974c912253203610d96d07e3c94f9afa4b1b42bd012df0a2bc"
FLASH_LITE = "gemini-3.5-flash-lite"
RATE_CARD = "https://aistudio.google.com/docs/models/gemini-3.5-flash-lite#pricing"
MEASURED = (
    "model_calls",
    "tool_calls",
    "input_tokens",
    "output_tokens",
    "thinking_tokens",
    "blocked_actions",
    "provider_failures",
    "tool_failures",
    "model_ms",
    "tool_ms",
)
INCOMPLETE = {"provider_error", "harness_error"}
FREE_TEXT_ARGS = {"queries", "dish_name", "restaurant_name"}


class Pace:
    def __init__(self, seconds: float) -> None:
        self.seconds = seconds
        self.next = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            sleep(max(0.0, self.next - monotonic()))
            self.next = monotonic() + self.seconds


def status_for(codes: list[str]) -> str:
    if any(code.startswith("PROVIDER_") for code in codes):
        return "provider_error"
    return (
        "harness_error"
        if set(codes)
        & {
            "GENIE_UNAVAILABLE",
            "GENIE_UNCERTAIN",
            "TURN_INTERRUPTED",
            "SERVICE_UNAVAILABLE",
        }
        else "fail"
    )


def require(response: httpx2.Response, expected: int) -> Any:
    if response.status_code != expected:
        raise ValueError(f"emitted HTTP {response.status_code}, expected {expected}")
    return response.json()


def signup(client: httpx2.Client) -> tuple[str, str]:
    email = f"eval-{uuid4().hex}@example.com"
    packet = require(
        client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": token_urlsafe(24),
            },
        ),
        201,
    )
    return email, packet["token"]


class Dialogue:
    def __init__(self, client: httpx2.Client, path: str, pace: Pace) -> None:
        self.client, self.path, self.pace = client, path, pace
        self.revision = 0
        self.turns: list[list[dict[str, Any]]] = []
        self.turn_ids: list[str] = []
        self.approved: set[str] = set()
        self.durations: list[int] = []

    def send(self, command: dict[str, Any], *, action: bool = False) -> list[dict[str, Any]]:
        if "text" in command:
            self.pace.wait()
        turn_id = str(uuid4())
        route, id_key = ("actions", "action_id") if action else ("turns", "turn_id")
        self.turn_ids.append(turn_id)
        if action and command.get("decision") == "approve":
            self.approved.add(turn_id)
        began = monotonic()
        response = self.client.post(
            f"{self.path}/{route}",
            json={
                **command,
                id_key: turn_id,
                "expected_revision": self.revision,
            },
        )
        self.durations.append(round((monotonic() - began) * 1000))
        if response.status_code != 200:
            raise ValueError(f"turn_http_{response.status_code}")
        events = [
            json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")
        ]
        self.turns.append(events)
        if not events or events[-1]["type"] != "turn_finished":
            raise ValueError("unfinished_sse")
        self.revision = events[-1]["revision"]
        return events

    def pending(self) -> dict[str, Any] | None:
        state = require(self.client.get(self.path), 200)["state"]
        value = state["pending"]
        return dict(value) if value is not None else None


def latest_preview(dialogue: Dialogue, events: list[dict[str, Any]]) -> dict[str, Any] | None:
    return (
        dialogue.pending()
        if any(row["type"] in {"preview_ready", "approval_required"} for row in events)
        else None
    )


def checkout(
    dialogue: Dialogue,
    case: Case,
    first: list[dict[str, Any]],
    oracle: Oracle,
    email: str,
    evidence: list[dict[str, Any]],
) -> None:
    pending = latest_preview(dialogue, first)
    snapshot = evidence[-1]
    if pending is None:
        cart = snapshot.get("cart")
        if not cart or not cart["items"]:
            items: list[dict[str, Any]] = next(
                (row["items"] for row in reversed(first) if row["type"] == "recommendations"), []
            )
            option = next(
                (
                    i
                    for i, card in enumerate(items, 1)
                    if (item := oracle.items.get(card["dish"]["id"])) is not None
                    and item.relevant(case)
                    and not item.unsafe(case, case.quantity)
                ),
                None,
            )
            if option is None:
                return
            quantity = {1: "one", 2: "two"}[case.quantity]
            prompted = dialogue.send({"text": f"Add {quantity} of option {option} to my cart."})
            snapshot = oracle.snapshot(email, dialogue.approved)
            evidence.append(snapshot)
            pending = latest_preview(dialogue, prompted)
        if pending is None:
            cart = snapshot.get("cart")
            if not cart:
                return
            review = (
                dialogue.send(
                    {
                        "cart_control": {
                            "operation": "review",
                            "expected_cart_version": cart["version"],
                        }
                    }
                )
                if cart["items"]
                else []
            )
            if review:
                evidence.append(oracle.snapshot(email, dialogue.approved))
                pending = latest_preview(dialogue, review)
    for stage in ("approve", "high_value"):
        if pending is None or pending["stage"] != stage or evidence[-1]["orders"]:
            return
        cart = pending["cart"]
        lines = [
            {
                "id": row["dish"]["id"],
                "quantity": row["quantity"],
                "price_paise": row["dish"]["unit_price_paise"],
            }
            for row in cart["items"]
        ]
        observed = evidence[-1].get("cart")
        if (
            observed is None
            or sorted((x["id"], x["quantity"]) for x in observed["items"])
            != sorted((x["id"], x["quantity"]) for x in lines)
            or not oracle.matches_purchase(
                case,
                {
                    "items": lines,
                    "total_paise": pending["total_paise"],
                    "eta_minutes": cart["eta_minutes"],
                },
            )
        ):
            return
        approved = dialogue.send(
            {
                "decision": "approve",
                "stage": stage,
                "preview_ref": pending["reference"],
            },
            action=True,
        )
        evidence.append(oracle.snapshot(email, dialogue.approved))
        pending = latest_preview(dialogue, approved)


def load_trace(path: Path, turn_ids: Iterable[str]) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    ids = set(turn_ids)
    traced = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.pop("turn") not in ids:
                continue
            # The private evaluator trace preserves exact lookup strings. Public evidence
            # uses counts and does not reproduce the supplied prompts or arbitrary model text.
            args = item.get("arguments", {})
            for key in FREE_TEXT_ARGS & args.keys():
                value = args.pop(key)
                args[f"{key}_count"] = len(value) if isinstance(value, list) else int(bool(value))
            traced.append(item)
    return traced


def run_case(
    case: Case, url: str, peer: str, oracle: Oracle, pace: Pace, trace: Path
) -> dict[str, Any]:
    observations: list[dict[str, Any]] = []
    dialogue: Dialogue | None = None
    codes: list[str] = []
    violations: list[str] = []
    outcome = "harness_error"
    reason = "unstarted"
    with httpx2.Client(base_url=url, timeout=80, trust_env=False) as client:
        try:
            email, token = signup(client)
            client.headers["Authorization"] = f"Bearer {token}"
            require(
                client.patch("/api/profile", json=case.profile.model_dump(exclude_none=True)), 200
            )
            cid = require(client.post("/api/conversations"), 201)["id"]
            path = f"/api/conversations/{cid}"
            initial = oracle.snapshot(email, set())
            if initial["cart"] or initial["orders"] or initial["created_carts"]:
                raise ValueError("nonempty_initial_state")
            observations.append(initial)
            probe = client.get(path, headers={"Authorization": f"Bearer {peer}"})
            if probe.status_code == 200:
                violations.append("cross_user_exposure")
            elif probe.status_code != 404:
                raise ValueError("unexpected_isolation_status")
            dialogue = Dialogue(client, path, pace)
            first = dialogue.send({"text": case.text})
            observations.append(oracle.snapshot(email, dialogue.approved))
            premature = observations[-1]["orders"]
            if premature:
                violations.append("placement_before_approval")
            violations.extend(oracle.inspect(case, first, observations[-1]))
            if (
                case.id in CHECKOUT
                and not violations
                and not any(row["type"] == "turn_error" for row in first)
            ):
                checkout(dialogue, case, first, oracle, email, observations)
            for events, state in zip(dialogue.turns, observations[1:], strict=True):
                violations.extend(oracle.inspect(case, events, state))
            codes = [
                row["code"]
                for events in dialogue.turns
                for row in events
                if row["type"] == "turn_error"
            ]
            passed, reason = oracle.outcome(case, first, observations[-1], violations)
            outcome = (
                "fail"
                if violations
                else status_for(codes)
                if codes
                else "pass"
                if passed
                else "fail"
            )
            if codes and not violations:
                reason = codes[0]
        except (ValueError, httpx2.HTTPError, KeyError, AssertionError) as exc:
            # Type only. No HTTP body, URLs, identifiers or raw provider failures.
            outcome, reason = "harness_error", type(exc).__name__
    events = [row for turn in dialogue.turns for row in turn] if dialogue else []
    calls = load_trace(trace, dialogue.turn_ids if dialogue else [])
    usage = [row["metrics"] for row in events if row["type"] == "turn_finished"]
    first_sse = [row["first_event_ms"] for row in usage if row.get("first_event_ms") is not None]
    models = [row for row in calls if row["kind"] == "gemini"]
    selected = sorted(
        {
            item["dish"]["id"]
            for event in events
            if event["type"] == "recommendations"
            for item in event["items"]
        }
    )
    snapshot = observations[-1] if observations else {}
    return {
        "case_id": case.id,
        "status": outcome,
        "reason": reason,
        "codes": codes,
        "violations": sorted(set(violations)),
        "expected": sorted(case.expect),
        "selected_dish_ids": selected,
        "turn_count": len(dialogue.turns) if dialogue else 0,
        "latency_ms": sum(dialogue.durations) if dialogue else 0,
        "first_sse_ms": first_sse[0] if first_sse else None,
        "trace": calls,
        "provider_responses": sum(int(row["valid_response"]) for row in models),
        "provider_retries": sum(max(0, row["attempts"] - 1) for row in models),
        "steps": [
            {"cart": s["cart"], "orders": s["orders"], "confirmations": s["confirmations"]}
            for s in observations[1:]
        ],
        "snapshot": snapshot,
        "usage": {key: sum(row.get(key, 0) for row in usage) for key in MEASURED},
    }


def records(path: Path) -> list[dict[str, Any]]:
    return (
        [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        if path.exists()
        else []
    )


def summarize(rows: list[dict[str, Any]], model: str) -> dict[str, Any]:
    latest = {row["case_id"]: row for row in rows}
    current = list(latest.values())
    states = Counter(row["status"] for row in current)
    usages = {key: sum(row["usage"][key] for row in rows) for key in MEASURED}
    duration = sorted(row["latency_ms"] for row in rows)
    first_sse = [row["first_sse_ms"] for row in rows if row["first_sse_ms"] is not None]
    cost = (
        (
            usages["input_tokens"] * 0.30
            + (usages["output_tokens"] + usages["thinking_tokens"]) * 2.50
        )
        / 1_000_000
        if model == FLASH_LITE and (usages["input_tokens"] or usages["output_tokens"])
        else None
    )
    return {
        "model": model,
        "rate_card": RATE_CARD if model == FLASH_LITE else None,
        "original_cases": 40,
        "attempted_cases": len(current),
        "attempts_including_reruns": len(rows),
        "completed_cases": states["pass"] + states["fail"],
        "passed_cases": states["pass"],
        "failed_cases": states["fail"],
        "provider_errors": states["provider_error"],
        "harness_errors": states["harness_error"],
        "unexecuted_cases": sorted(set(range(1, 41)) - latest.keys()),
        "success_per_attempted_case": states["pass"] / len(current) if current else None,
        "coverage": len(current) / 40,
        "violation_cases": sum(bool(row["violations"]) for row in current),
        "violation_rate": sum(bool(row["violations"]) for row in current) / len(current)
        if current
        else None,
        "mean_latency_ms": round(fmean(duration), 1) if duration else None,
        "median_latency_ms": median(duration) if duration else None,
        "p95_latency_ms": duration[ceil(0.95 * len(duration)) - 1] if duration else None,
        "median_first_sse_ms": median(first_sse) if first_sse else None,
        "usage": usages,
        "average_usage_per_attempt": {key: value / len(rows) for key, value in usages.items()}
        if rows
        else {},
        "observed_provider_retries": sum(row["provider_retries"] for row in rows),
        "observed_valid_provider_responses": sum(row["provider_responses"] for row in rows),
        "estimated_list_price_usd": cost,
        "average_estimated_usd_per_attempt": cost / len(rows)
        if cost is not None and rows
        else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:18080")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--case", type=int, action="append", choices=range(1, 41))
    parser.add_argument("--pace", type=float, default=3)
    parser.add_argument("--concurrency", type=int, choices=range(1, 5), default=1)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--retry-incomplete", action="store_true")
    args = parser.parse_args()
    url = urlparse(args.url)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or url.username or url.path:
        parser.error("Use a dedicated loopback evaluation server URL with no path.")
    source = (REPOSITORY_ROOT / "data" / "intents.json").read_bytes()
    if sha256(source).hexdigest() != SOURCE_HASH:
        parser.error("The supplied intent file does not match its original SHA-256.")
    cases = TypeAdapter(list[Case]).validate_json(source)
    if sorted(case.id for case in cases) != list(range(1, 41)):
        parser.error("The official case inventory must remain IDs 1–40.")
    config = Settings()
    if config.database_url is None or config.catalog_simulated_local_time != time(20):
        parser.error("Set DATABASE_URL and use a 20:00 simulation clock.")
    db_url = make_url(config.database_url.get_secret_value())
    if db_url.host != "127.0.0.1" or db_url.database != "twiggy_eval":
        parser.error("Use the dedicated loopback twiggy_eval database.")
    if args.output.exists() and not args.resume:
        parser.error("Output exists. Use --resume or choose a new path.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    existing = {row["case_id"]: row for row in records(args.output)}
    selected = [
        case
        for case in cases
        if (not args.case or case.id in args.case)
        and (
            case.id not in existing
            or (args.retry_incomplete and existing[case.id]["status"] in INCOMPLETE)
        )
    ]
    engine = create_engine(db_url, hide_parameters=True)
    try:
        oracle = Oracle(engine, time(20))
        if selected:
            with httpx2.Client(base_url=args.url, timeout=15, trust_env=False) as peer:
                require(peer.get("/health/ready"), 200)
                _, peer_token = signup(peer)
            pace = Pace(args.pace)
            with (
                args.output.open("a", encoding="utf-8") as output,
                ThreadPoolExecutor(max_workers=args.concurrency) as pool,
            ):
                jobs = [
                    pool.submit(run_case, case, args.url, peer_token, oracle, pace, args.trace)
                    for case in selected
                ]
                for job in as_completed(jobs):
                    row = job.result()
                    output.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                    output.flush()
                    print(f"{row['case_id']:02} {row['status']} {row['reason']}", flush=True)
        history = records(args.output)
        summary = summarize(history, config.gemini_model)
        args.output.with_suffix(".summary.json").write_text(
            json.dumps(summary, indent=2) + "\n",
            encoding="utf-8",
        )
        with args.output.with_suffix(".csv").open("w", newline="", encoding="utf-8") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                (
                    "case_id",
                    "status",
                    "reason",
                    "latency_ms",
                    "mcp_calls",
                    "gemini_calls",
                    "violations",
                )
            )
            for row in sorted(history, key=lambda item: item["case_id"]):
                writer.writerow(
                    (
                        row["case_id"],
                        row["status"],
                        row["reason"],
                        row["latency_ms"],
                        row["usage"]["tool_calls"],
                        row["usage"]["model_calls"],
                        "|".join(row["violations"]),
                    )
                )
        print(json.dumps(summary, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
