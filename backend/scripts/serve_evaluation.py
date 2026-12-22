"""Loopback-only evaluation entry point with private, allowlisted observation."""

import argparse
import json
from collections.abc import Mapping
from contextvars import ContextVar
from pathlib import Path
from typing import Any, TypeVar
from unittest.mock import patch

import uvicorn
from pydantic import BaseModel
from sqlalchemy import make_url

from app import genie_runtime, main
from app.config import Settings
from app.genie_provider import GeminiProvider
from app.genie_runtime import GenieRuntime
from app.genie_schemas import Usage
from app.genie_store import ReservedTurn
from app.genie_tools import GenieTools

T = TypeVar("T", bound=BaseModel)
trace_turn: ContextVar[str | None] = ContextVar("evaluation_turn", default=None)
SAFE_ARGUMENTS = {
    "dish_id",
    "old_dish_id",
    "new_dish_id",
    "restaurant_id",
    "restaurant_name",
    "dish_name",
    "city",
    "diet",
    "exclude_allergens",
    "budget",
    "max_total_paise",
    "max_price",
    "min_spice",
    "max_spice",
    "max_eta_minutes",
    "expected_version",
    "quantity",
    "strict_budget",
    "queries",
    "cuisine",
    "cuisines",
    "limit",
    "ranking",
    "open_only",
    "distinct_names",
    "acknowledged",
    "new_max_total_paise",
}


def serve(port: int, trace: Path) -> None:
    def write(payload: dict[str, Any]) -> None:
        turn = trace_turn.get()
        if turn is not None:
            with trace.open("a", encoding="utf-8") as output:
                output.write(json.dumps({"turn": turn, **payload}, ensure_ascii=False) + "\n")

    class ObservedRuntime(GenieRuntime):
        async def run(self, turn: ReservedTurn) -> None:
            token = trace_turn.set(str(turn.id))
            try:
                await super().run(turn)
            finally:
                trace_turn.reset(token)

    class ObservedTools(GenieTools):
        async def call(self, name: str, schema: type[T], **arguments: Any) -> T:
            start = self.usage.tool_calls
            try:
                return await super().call(name, schema, **arguments)
            finally:
                write(
                    {
                        "kind": "mcp",
                        "tool": name,
                        "attempts": self.usage.tool_calls - start,
                        "arguments": {k: v for k, v in arguments.items() if k in SAFE_ARGUMENTS},
                    }
                )

    class ObservedGemini(GeminiProvider):
        async def request(
            self,
            context: Mapping[str, object],
            system: str,
            model: type[T],
            usage: Usage,
            *,
            attempts: int = 2,
        ) -> T:
            start = usage.model_calls
            success = False
            try:
                response = await super().request(context, system, model, usage, attempts=attempts)
                success = True
                return response
            finally:
                write(
                    {
                        "kind": "gemini",
                        "attempts": usage.model_calls - start,
                        "valid_response": success,
                    }
                )

    settings = Settings()
    if settings.database_url is None:
        raise SystemExit("Set DATABASE_URL to the dedicated loopback evaluation database.")
    database = make_url(settings.database_url.get_secret_value())
    if database.host != "127.0.0.1" or database.database != "twiggy_eval":
        raise SystemExit(
            "The evaluation server requires a dedicated loopback twiggy_eval database."
        )
    if settings.mcp_internal_url != f"http://127.0.0.1:{port}/mcp":
        raise SystemExit("Set MCP_INTERNAL_URL to this evaluation server's loopback endpoint.")
    with (
        patch.object(main, "GenieRuntime", ObservedRuntime),
        patch.object(genie_runtime, "GenieTools", ObservedTools),
    ):
        uvicorn.run(
            main.create_app(settings, intent_provider=ObservedGemini(settings)),
            host="127.0.0.1",
            port=port,
            access_log=False,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--trace", type=Path, required=True)
    args = parser.parse_args()
    args.trace.parent.mkdir(parents=True, exist_ok=True)
    serve(args.port, args.trace)
