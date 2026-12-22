"""Authenticated conversation routes and database-backed SSE replay."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.accounts import bearer, require_jwt, unauthorized
from app.genie_runtime import GenieRuntime
from app.genie_schemas import (
    ActionRequest,
    CartTurnRequest,
    ConversationDetail,
    ConversationSummary,
    TurnRequest,
)
from app.security import TokenIdentity, TokenPurpose, TokenRejected, authenticate_principal

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def genie(request: Request) -> GenieRuntime:
    runtime = cast(GenieRuntime | None, request.app.state.genie_runtime)
    if runtime is None:
        raise HTTPException(503, "Conversations unavailable")
    return runtime


Genie = Annotated[GenieRuntime, Depends(genie)]


def caller(
    runtime: Genie,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> TokenIdentity:
    require_jwt(runtime.settings)
    if credentials is None:
        raise unauthorized()
    # Release the connection before starting the streaming response.
    with Session(runtime.store.engine) as db:
        try:
            return authenticate_principal(
                db,
                runtime.settings,
                credentials.credentials,
                TokenPurpose.WEB,
            )[1]
        except TokenRejected:
            raise unauthorized() from None


Caller = Annotated[TokenIdentity, Depends(caller)]
LastEvent = Annotated[int, Header(alias="Last-Event-ID", ge=0, le=100)]


@router.post("", status_code=201)
def create(runtime: Genie, owner: Caller) -> ConversationSummary:
    return runtime.store.create(owner.user_id)


@router.get("")
def listing(runtime: Genie, owner: Caller) -> list[ConversationSummary]:
    return runtime.store.listing(owner.user_id)


@router.get("/{conversation_id}")
def detail(conversation_id: UUID, runtime: Genie, owner: Caller) -> ConversationDetail:
    return runtime.store.detail(conversation_id, owner.user_id)


async def submit(
    cid: UUID,
    request: Request,
    command: TurnRequest | CartTurnRequest | ActionRequest,
    runtime: GenieRuntime,
    owner: TokenIdentity,
    offset: int,
) -> StreamingResponse:
    assert owner.session_id is not None
    turn_id = command.action_id if isinstance(command, ActionRequest) else command.turn_id
    reserved = await asyncio.to_thread(
        runtime.store.reserve,
        cid,
        owner.user_id,
        owner.session_id,
        command,
    )
    if reserved is not None:
        runtime.start(reserved)

    async def stream() -> AsyncIterator[str]:
        cursor = offset
        idle = 0
        while not await request.is_disconnected():
            events, finished = await asyncio.to_thread(
                runtime.store.read,
                cid,
                owner.user_id,
                turn_id,
                cursor,
            )
            for event in events:
                if cursor == 0:
                    await asyncio.to_thread(runtime.store.first_delivery, cid, turn_id)
                cursor += 1
                data = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
                yield f"id: {cursor}\nevent: {event['type']}\ndata: {data}\n\n"
            if finished:
                return
            idle = 0 if events else idle + 1
            if idle == 40:
                yield ": heartbeat\n\n"
                idle = 0
            await asyncio.sleep(0.2)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post("/{conversation_id}/turns", response_class=StreamingResponse)
async def turn(
    conversation_id: UUID,
    request: Request,
    command: TurnRequest | CartTurnRequest,
    runtime: Genie,
    owner: Caller,
    last_event_id: LastEvent = 0,
) -> StreamingResponse:
    return await submit(conversation_id, request, command, runtime, owner, last_event_id)


@router.post("/{conversation_id}/actions", response_class=StreamingResponse)
async def action(
    conversation_id: UUID,
    request: Request,
    command: ActionRequest,
    runtime: Genie,
    owner: Caller,
    last_event_id: LastEvent = 0,
) -> StreamingResponse:
    return await submit(conversation_id, request, command, runtime, owner, last_event_id)
