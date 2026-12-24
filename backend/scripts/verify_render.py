"""Check the deployed backend and optionally mint a disposable evaluator session."""

import argparse
import asyncio
import sys
from urllib.parse import urlsplit

import httpx2

from app.mcp_client import open_mcp_client

PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
MANDATORY = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


async def verify(origin: str, *, evaluator: bool) -> None:
    async with httpx2.AsyncClient(
        base_url=origin, trust_env=False, timeout=90, follow_redirects=False
    ) as client:
        for path, expected in (
            ("/health/live", {"status": "alive"}),
            ("/health/ready", {"status": "ready", "database": "reachable"}),
        ):
            response = await client.get(path)
            if response.status_code != 200 or response.json() != expected:
                raise ValueError(f"{path} did not report healthy (HTTP {response.status_code}).")
            print(f"{path} passed.")

        rejected = await client.post("/mcp", json={"jsonrpc": "2.0", "method": "initialize"})
        if rejected.status_code != 401 or rejected.headers.get("www-authenticate") != "Bearer":
            raise ValueError("An unauthenticated request to exact /mcp should return 401 Bearer.")
        print("Exact /mcp rejects unauthenticated requests.")
        if not evaluator:
            return

        mint = await client.post("/api/eval/token", json=PROFILE)
        if mint.status_code != 200:
            raise ValueError(f"Evaluator mint returned HTTP {mint.status_code}.")
        payload = mint.json()
        if (
            not isinstance(payload, dict)
            or set(payload) != {"token"}
            or not isinstance(payload["token"], str)
            or not payload["token"]
        ):
            raise ValueError("Evaluator mint returned an unexpected response shape.")
        print("Evaluator token contract passed.")
        async with open_mcp_client(f"{origin}/mcp", payload["token"], timeout_seconds=30) as mcp:
            found = {tool.name for tool in (await mcp.list_tools()).tools}
            if not MANDATORY <= found or len(found) != 17:
                raise ValueError(
                    "The expected 17 tools, including the eight mandatory tools, are unavailable."
                )
            search = await mcp.call_tool(
                "search_restaurants", {"city": PROFILE["city"], "open_only": False}
            )
            data = (search.structured_content or {}).get("data")
            if search.is_error or not isinstance(data, dict) or not data.get("restaurants"):
                raise ValueError("The authenticated catalog search did not return restaurants.")
            print("Authenticated MCP initialized, listed 17 tools and read the seeded catalog.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="Public Render HTTPS origin")
    parser.add_argument("--evaluator", action="store_true", help="Mint one fresh evaluator user")
    args = parser.parse_args()
    parts = urlsplit(args.origin)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        parser.error("Use an HTTPS origin without credentials, a query or an endpoint path.")
    try:
        asyncio.run(verify(args.origin.rstrip("/"), evaluator=args.evaluator))
    except (httpx2.HTTPError, ValueError, ExceptionGroup) as exc:
        # SDK and HTTP exceptions may carry request headers or bodies.
        print(
            f"Hosted verification failed ({type(exc).__name__}). Check the last completed step.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
