"""Trusted approval controller and detached execution for streamed turns."""

import asyncio
import base64
import json
import logging
from time import perf_counter
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.checkout import CheckoutService
from app.commerce_policy import CommerceError, DeliveryPolicy
from app.config import Settings
from app.genie_provider import IntentProvider
from app.genie_schemas import TurnEvent, Usage
from app.genie_store import GenieStore, ReservedTurn
from app.genie_tools import GenieTools, WorkflowFailure
from app.genie_workflow import Workflow, run_graph
from app.mcp_client import open_mcp_client
from app.models import Profile
from app.order_models import ApprovalStage, CheckoutChannel
from app.order_schemas import CheckoutApproval
from app.personalization import Preferences, learn
from app.security import (
    TokenPurpose,
    TokenRejected,
    authenticate_principal,
    issue_token,
    signing_key,
)

logger = logging.getLogger(__name__)


def preview_vault(settings: Settings) -> Fernet:
    configured = settings.genie_preview_encryption_key
    if configured is not None and not configured.get_secret_value().startswith("replace_with_"):
        try:
            return Fernet(configured.get_secret_value().encode())
        except ValueError:
            raise WorkflowFailure("PREVIEW_KEY_INVALID") from None
    material = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"twiggy/genie/preview-v1",
    ).derive(signing_key(settings).encode())
    return Fernet(base64.urlsafe_b64encode(material))


class GenieRuntime:
    def __init__(self, settings: Settings, engine: Engine, provider: IntentProvider) -> None:
        self.settings = settings
        self.store = GenieStore(engine, settings.genie_turn_timeout_seconds)
        self.provider = provider
        self.delivery = DeliveryPolicy(settings)
        self.tasks: set[asyncio.Task[None]] = set()

    def recommendations_for(self, owner: UUID) -> Preferences:
        with Session(self.store.engine) as db:
            profile = db.get(Profile, owner)
            return learn(db, profile) if profile else Preferences(enabled=False)

    def start(self, turn: ReservedTurn) -> None:
        task = asyncio.create_task(self.run(turn))
        self.tasks.add(task)
        task.add_done_callback(self.finished_task)

    def finished_task(self, task: asyncio.Task[None]) -> None:
        self.tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            logger.warning("Genie turn persistence failed")

    async def close(self) -> None:
        if self.tasks:
            tasks = list(self.tasks)
            _, pending = await asyncio.wait(tasks, timeout=2)
            for task in pending:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def record(
        self, turn: ReservedTurn, token: str, ref: UUID, stage: ApprovalStage, aid: UUID
    ) -> None:
        with Session(self.store.engine) as db:
            try:
                authenticate_principal(db, self.settings, token, TokenPurpose.GENIE)
                CheckoutService(db, turn.owner, self.settings).approve(
                    CheckoutApproval(preview_ref=ref, stage=stage, action_id=aid),
                    channel=CheckoutChannel.GENIE,
                )
            except TokenRejected:
                raise WorkflowFailure("AUTHENTICATION_REQUIRED") from None
            except CommerceError as exc:
                code = exc.issue.code
                if code in {
                    "CONFIRMATION_INVALIDATED",
                    "CONFIRMATION_CART_CHANGED",
                    "CONFIRMATION_PROFILE_CHANGED",
                    "CONFIRMATION_NOT_FOUND",
                }:
                    code = "CONFIRMATION_STALE"
                raise WorkflowFailure(code) from None

    async def run(self, turn: ReservedTurn) -> None:
        started = perf_counter()
        usage = Usage()
        protected = turn.protected
        message = "The turn could not be completed."
        error: str | None = None
        work: Workflow | None = None
        final_events: list[TurnEvent] = []

        async def emit(event: TurnEvent) -> None:
            if event.type in ("preview_ready", "approval_required"):
                final_events.append(event)
            else:
                await asyncio.to_thread(self.store.append, turn.conversation, turn.id, event)

        async def record(ref: UUID, stage: ApprovalStage, action_id: UUID) -> None:
            await asyncio.to_thread(self.record, turn, token, ref, stage, action_id)

        async def recover(reference: UUID | None) -> UUID | None:
            return await asyncio.to_thread(self.store.find_order, turn.owner, reference)

        def seal(reference: UUID, raw: str) -> str:
            payload = json.dumps([str(turn.conversation), str(reference), raw]).encode()
            return preview_vault(self.settings).encrypt(payload).decode()

        def unseal(reference: UUID, cipher: str) -> str:
            try:
                payload = json.loads(preview_vault(self.settings).decrypt(cipher.encode()))
                cid, rid, raw = payload
                if (cid, rid) != (str(turn.conversation), str(reference)) or not isinstance(
                    raw, str
                ):
                    raise ValueError
                return raw
            except (TypeError, ValueError, InvalidToken):
                raise WorkflowFailure("CONFIRMATION_INVALID") from None

        try:
            async with asyncio.timeout(self.settings.genie_turn_timeout_seconds):
                token = issue_token(self.settings, TokenPurpose.GENIE, turn.owner, turn.session)
                async with open_mcp_client(
                    self.settings.mcp_internal_url,
                    token,
                    timeout_seconds=12,
                ) as session:
                    work = Workflow(
                        tools=GenieTools(session, usage, emit),
                        provider=self.provider,
                        usage=usage,
                        emit=emit,
                        saved=turn.state,
                        profile=turn.profile,
                        text=turn.text,
                        revision=turn.revision,
                        result=message,
                        action=turn.action,
                        cart_control=turn.cart_control,
                        protected=turn.protected,
                        seal=seal,
                        open_preview=unseal,
                        record=record,
                        recover_order=recover,
                        preference_memory=lambda: asyncio.to_thread(
                            self.recommendations_for, turn.owner
                        ),
                        local_time=self.delivery.local_time(),
                    )
                    try:
                        await run_graph(work)
                        message = work.result
                    except WorkflowFailure as exc:
                        error, message = exc.code, exc.message
                        if error == "STALE_CART":
                            await work.refresh_cart(report=True)
                    finally:
                        protected = work.protected
        except (TimeoutError, asyncio.CancelledError):
            error = "TURN_INTERRUPTED"
            message = "The turn was interrupted. Review your cart or track the latest order."
            turn.state.pending = None
            protected = None
        except Exception:
            # SDK exception groups and provider responses can contain private request material.
            error = "GENIE_UNCERTAIN"
            message = "Could not finish the turn. Review your cart or track the latest order."
            turn.state.pending = None
            protected = None
        finally:
            usage.elapsed_ms = round((perf_counter() - started) * 1000)
            await asyncio.to_thread(
                self.store.finish,
                turn,
                protected,
                usage,
                message,
                error,
                final_events,
            )
