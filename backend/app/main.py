"""FastAPI entry point and foundation health endpoints."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Literal, cast

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.accounts import router
from app.config import Settings
from app.database import check_database, create_database_engine


class Liveness(BaseModel):
    status: Literal["alive"] = "alive"


class Readiness(BaseModel):
    status: Literal["ready", "not_ready"]
    database: Literal["reachable", "unconfigured", "unavailable"]


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configuration = settings if settings is not None else Settings()
        engine = create_database_engine(configuration)
        app.state.settings = configuration
        app.state.database_engine = engine
        try:
            yield
        finally:
            if engine is not None:
                engine.dispose()

    app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": "Invalid request"})

    @app.exception_handler(SQLAlchemyError)
    async def unavailable_database(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "Database operation unavailable"})

    @app.middleware("http")
    async def prevent_caching_accounts(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        if request.url.path.startswith(("/api/auth/", "/api/eval/", "/api/profile")):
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
        except SQLAlchemyError:
            response.status_code = 503
            return Readiness(status="not_ready", database="unavailable")
        return Readiness(status="ready", database="reachable")

    return app
