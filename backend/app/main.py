"""FastAPI entry point and foundation health endpoints."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Literal, cast

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.accounts import router
from app.commerce_api import error_response, handle_commerce_error, is_commerce_path
from app.commerce_api import router as commerce_router
from app.commerce_policy import CommerceError
from app.config import Settings
from app.database import check_database, create_database_engine, database_failure_details
from app.genie_api import router as genie_router
from app.genie_provider import GeminiProvider, IntentProvider
from app.genie_runtime import GenieRuntime
from app.mcp_server import MCP_PATH, MCPMount, create_mcp_runtime
from app.order_api import router as orders_router
from app.order_lifecycle import run_simulator
from app.personalization import router as personalization_router

logger = logging.getLogger(__name__)


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    database: Literal["reachable", "unconfigured", "unavailable"]


def create_app(
    settings: Settings | None = None,
    *,
    intent_provider: IntentProvider | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configuration = settings if settings is not None else Settings()
        engine = create_database_engine(configuration)
        app.state.settings = configuration
        app.state.database_engine = engine
        app.state.readiness_failure = None
        mcp_runtime = create_mcp_runtime(configuration, engine)
        app.state.mcp_runtime = mcp_runtime
        genie = (
            GenieRuntime(configuration, engine, intent_provider or GeminiProvider(configuration))
            if engine is not None
            else None
        )
        app.state.genie_runtime = genie
        stop = asyncio.Event()
        simulator = (
            asyncio.create_task(run_simulator(engine, stop, configuration.order_tick_seconds))
            if isinstance(engine, Engine) and configuration.order_simulator_enabled
            else None
        )
        try:
            async with mcp_runtime.server.session_manager.run():
                try:
                    yield
                finally:
                    if genie is not None:
                        await genie.close()
        finally:
            if simulator is not None:
                stop.set()
                await simulator
            if engine is not None:
                engine.dispose()

    app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)
    app.include_router(router)
    app.include_router(commerce_router)
    app.include_router(orders_router)
    app.include_router(genie_router)
    app.include_router(personalization_router)
    app.add_middleware(MCPMount)
    app.exception_handler(CommerceError)(handle_commerce_error)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if is_commerce_path(request.url.path):
            code = {
                401: "AUTHENTICATION_REQUIRED",
                404: "NOT_FOUND",
                503: "SERVICE_UNAVAILABLE",
            }.get(
                exc.status_code,
                "HTTP_ERROR",
            )
            return error_response(exc.status_code, code, str(exc.detail), headers=exc.headers)
        return await http_exception_handler(request, exc)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        if is_commerce_path(request.url.path):
            if (
                request.method == "POST"
                and request.url.path == "/api/orders"
                and any(
                    item["type"] == "missing"
                    and item["loc"] in (("body",), ("body", "confirmation_id"))
                    for item in exc.errors()
                )
            ):
                return error_response(422, "CONFIRMATION_REQUIRED", "A confirmation ID is required")
            return error_response(422, "INVALID_REQUEST", "Invalid commerce input")
        return JSONResponse(status_code=422, content={"detail": "Invalid request"})

    @app.exception_handler(SQLAlchemyError)
    async def unavailable_database(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        if is_commerce_path(request.url.path):
            return error_response(503, "SERVICE_UNAVAILABLE", "Database operation unavailable")
        return JSONResponse(status_code=503, content={"detail": "Database operation unavailable"})

    @app.middleware("http")
    async def prevent_caching_private_responses(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        if (
            request.url.path == MCP_PATH
            or is_commerce_path(request.url.path)
            or request.url.path.startswith(
                (
                    "/api/auth/",
                    "/api/eval/",
                    "/api/profile",
                    "/api/conversations",
                )
            )
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health/live")
    def liveness() -> Liveness:
        return Liveness()

    @app.get("/health/ready", responses={503: {"model": Readiness}})
    def readiness(request: Request, response: Response) -> Readiness:
        engine = cast(Engine | None, request.app.state.database_engine)
        if engine is None:
            response.status_code = 503
            return Readiness(status="not_ready", database="unconfigured")

        try:
            check_database(engine)
        except SQLAlchemyError as exc:
            details = database_failure_details(exc)
            if request.app.state.readiness_failure != details:
                logger.warning("Database readiness failed: %s", details)
                request.app.state.readiness_failure = details
            response.status_code = 503
            return Readiness(status="not_ready", database="unavailable")
        request.app.state.readiness_failure = None
        return Readiness(status="ready", database="reachable")

    return app
