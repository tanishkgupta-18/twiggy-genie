"""Official Streamable HTTP transport and request-scoped bearer authorization."""

from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from mcp.server import Server, ServerRequestContext
from mcp.server.transport_security import TransportSecuritySettings
from mcp.shared.exceptions import MCPError
from mcp_types import (
    INVALID_PARAMS,
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
)
from sqlalchemy import Engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import Settings
from app.mcp_tools import TOOLS, RegisteredTool, ToolServices, failure
from app.order_models import CheckoutChannel
from app.security import TokenPurpose, TokenRejected, authenticate_mcp_owner

MCP_PATH = "/mcp"
MCP_OWNER = "twiggy_verified_mcp_owner"


@dataclass(frozen=True)
class MCPRuntime:
    server: Server[Any]
    application: Starlette
    engine: Engine | None
    settings: Settings


def _apply_db_timeout(db: Session, settings: Settings) -> None:
    timeout = f"{int(settings.mcp_statement_timeout_seconds * 1000)}ms"
    db.execute(
        text("SELECT set_config('statement_timeout', :timeout, true)"),
        {"timeout": timeout},
    )


def _authenticate(engine: Engine, settings: Settings, token: str) -> tuple[UUID, TokenPurpose]:
    with Session(engine) as db:
        _apply_db_timeout(db, settings)
        return authenticate_mcp_owner(db, settings, token)


def _invoke(
    engine: Engine,
    settings: Settings,
    principal: tuple[UUID, TokenPurpose],
    tool: RegisteredTool,
    arguments: dict[str, object],
) -> CallToolResult:
    with Session(engine) as db:
        _apply_db_timeout(db, settings)
        owner, purpose = principal
        channel = (
            CheckoutChannel.GENIE if purpose is TokenPurpose.GENIE else CheckoutChannel.EXTERNAL
        )
        return tool.invoke(ToolServices(db, owner, settings, channel), arguments)


def create_mcp_runtime(settings: Settings, engine: Engine | None) -> MCPRuntime:
    async def list_tools(
        ctx: ServerRequestContext[Any],
        params: PaginatedRequestParams | None,
    ) -> ListToolsResult:
        if params is not None and params.cursor is not None:
            raise MCPError(INVALID_PARAMS, "Unknown tool discovery cursor")
        return ListToolsResult(tools=[item.schema for item in TOOLS.values()])

    async def call_tool(
        ctx: ServerRequestContext[Any], params: CallToolRequestParams
    ) -> CallToolResult:
        tool = TOOLS.get(params.name)
        if tool is None:
            raise MCPError(INVALID_PARAMS, "Unknown tool")
        request = ctx.request
        owner = getattr(request.state, MCP_OWNER, None) if isinstance(request, Request) else None
        if not isinstance(owner, tuple) or not isinstance(owner[0], UUID):
            return failure("AUTHENTICATION_REQUIRED", "A verified MCP principal is required")
        if engine is None:
            return failure("SERVICE_UNAVAILABLE", "Database operation unavailable")
        try:
            return await run_in_threadpool(
                _invoke,
                engine,
                settings,
                cast(tuple[UUID, TokenPurpose], owner),
                tool,
                params.arguments or {},
            )
        except SQLAlchemyError:
            return failure("SERVICE_UNAVAILABLE", "Database operation unavailable")

    server: Server[Any] = Server(
        "Twiggy Genie",
        version="0.1.0",
        instructions=(
            "Use source IDs from discovery. Search filters are temporary. "
            "Persist hard constraints before editing the cart. Show the exact preview and get "
            "human approval before placement. Above INR 2000 requires separate acknowledgement."
        ),
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )
    application = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        max_request_body_size=64 * 1024,
        transport_security=TransportSecuritySettings(
            allowed_hosts=[
                part.strip() for part in settings.allowed_mcp_hosts.split(",") if part.strip()
            ],
            allowed_origins=[
                part.strip() for part in settings.allowed_mcp_origins.split(",") if part.strip()
            ],
        ),
    )
    return MCPRuntime(server, application, engine, settings)


class MCPMount:
    """Dispatch the exact public path to the mounted SDK ASGI app, after auth."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != MCP_PATH:
            await self.app(scope, receive, send)
            return
        request = Request(scope, receive)
        runtime = cast(MCPRuntime, request.app.state.mcp_runtime)
        values = request.headers.getlist("authorization")
        parts = values[0].split() if len(values) == 1 else []
        owner = None
        if len(parts) == 2 and parts[0].lower() == "bearer" and len(parts[1]) <= 2048:
            if runtime.engine is None or runtime.settings.jwt_secret is None:
                await self._unavailable(scope, receive, send)
                return
            try:
                owner = await run_in_threadpool(
                    _authenticate, runtime.engine, runtime.settings, parts[1]
                )
            except TokenRejected:
                pass
            except SQLAlchemyError:
                await self._unavailable(scope, receive, send)
                return
        if owner is None:
            await JSONResponse(
                {"detail": "Authentication failed"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        state = {**scope.get("state", {}), MCP_OWNER: owner}
        # The SDK builds separate Request objects for each HTTP message; the
        # verified principal travels with this ASGI request and nowhere else.
        await runtime.application({**scope, "state": state}, receive, send)

    @staticmethod
    async def _unavailable(scope: Scope, receive: Receive, send: Send) -> None:
        await JSONResponse(
            {"detail": "Authentication unavailable"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )(scope, receive, send)
