"""Reusable authenticated client session for local checks and the future Genie controller."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


@asynccontextmanager
async def open_mcp_client(
    endpoint: str,
    bearer: str,
    *,
    timeout_seconds: float = 20.0,
) -> AsyncIterator[ClientSession]:
    parsed = urlsplit(endpoint)
    if parsed.path != "/mcp" or parsed.query or parsed.fragment or parsed.username is not None:
        raise ValueError("Configure an exact /mcp endpoint without URL credentials")
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "::1", "localhost")
    ):
        raise ValueError("Use HTTPS outside loopback")
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {bearer}"},
        timeout=timeout_seconds,
        trust_env=False,
    ) as http:
        async with streamable_http_client(endpoint, http_client=http) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timeout_seconds) as session:
                await session.initialize()
                yield session
