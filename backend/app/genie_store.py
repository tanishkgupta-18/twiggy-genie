"""Short PostgreSQL transactions for owned conversations and replayable SSE turns."""

import re
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256
from typing import Any, Literal, cast
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.commerce_policy import utc_now
from app.genie_models import Conversation, ConversationMessage, ConversationTurn
from app.genie_schemas import (
    ActionRequest,
    CartControl,
    CartTurnRequest,
    CartUpdated,
    ConversationDetail,
    ConversationState,
    ConversationSummary,
    Finished,
    Message,
    MessageArtifacts,
    MessageDelta,
    OrderUpdated,
    Recommendations,
    Started,
    ToolActivity,
    TurnError,
    TurnEvent,
    TurnRequest,
    Usage,
)
from app.genie_workflow import TrustedAction, approval_phrase
from app.models import Profile
from app.order_models import Order


def safe_message(text: str) -> str:
    return re.sub(
        r"(?i)(?:bearer\s+[A-Za-z0-9._~-]{16,}|"
        r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+|"
        r"AIza[A-Za-z0-9_-]{20,}|(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-]))",
        "[redacted]",
        text,
    )


@dataclass
class ReservedTurn:
    conversation: UUID
    id: UUID
    owner: UUID
    session: UUID
    revision: int
    state: ConversationState
    profile: dict[str, Any]
    text: str
    action: TrustedAction | None
    protected: str | None
    cart_control: CartControl | None = None


class GenieStore:
    def __init__(self, engine: Engine, timeout: float) -> None:
        self.engine = engine
        self.timeout = timeout

    @staticmethod
    def owned(db: Session, cid: UUID, owner: UUID, *, lock: bool = False) -> Conversation:
        query = select(Conversation).where(Conversation.id == cid, Conversation.owner_id == owner)
        result = db.scalar(query.with_for_update() if lock else query)
        if result is None:
            raise HTTPException(404, "Conversation not found")
        return result

    @staticmethod
    def summary(conversation: Conversation) -> ConversationSummary:
        return ConversationSummary(
            id=conversation.id,
            revision=conversation.revision,
            updated_at=conversation.updated_at,
        )

    def create(self, owner: UUID) -> ConversationSummary:
        with Session(self.engine) as db, db.begin():
            conversation = Conversation(owner_id=owner)
            db.add(conversation)
            db.flush()
            return self.summary(conversation)

    def listing(self, owner: UUID) -> list[ConversationSummary]:
        with Session(self.engine) as db:
            query = (
                select(Conversation)
                .where(Conversation.owner_id == owner)
                .order_by(Conversation.updated_at.desc(), Conversation.id)
                .limit(50)
            )
            return [self.summary(row) for row in db.scalars(query)]

    def detail(self, cid: UUID, owner: UUID) -> ConversationDetail:
        with Session(self.engine) as db, db.begin():
            row = self.owned(db, cid, owner, lock=True)
            self.expire(db, row)
            messages = list(
                db.scalars(
                    select(ConversationMessage)
                    .where(ConversationMessage.conversation_id == cid)
                    .order_by(ConversationMessage.revision.desc(), ConversationMessage.role.asc())
                    .limit(24)
                )
            )
            revisions = {item.revision for item in messages if item.role == "assistant"}
            artifacts: dict[int, MessageArtifacts] = {}
            revision = ConversationTurn.events[-1]["revision"].as_integer()
            if revisions:
                for number, events in db.execute(
                    select(revision, ConversationTurn.events).where(
                        ConversationTurn.conversation_id == cid, revision.in_(revisions)
                    )
                ):
                    result = MessageArtifacts()
                    for event in events:
                        kind = event.get("type")
                        if kind == "recommendations":
                            recommendations = Recommendations.model_validate(event)
                            result.recommendations = recommendations.items
                            result.restaurants = recommendations.restaurants
                        elif kind == "tool_finished":
                            result.activity.append(ToolActivity.model_validate(event))
                        elif kind == "cart_updated":
                            result.cart_snapshot = CartUpdated.model_validate(event)
                        elif kind == "order_updated":
                            result.order_snapshot = OrderUpdated.model_validate(event)
                    artifacts[number] = result
            return ConversationDetail(
                id=row.id,
                revision=row.revision,
                updated_at=row.updated_at,
                state=ConversationState.model_validate(row.state),
                active_turn_id=row.active_turn_id,
                messages=[
                    Message(
                        role=cast(Literal["user", "assistant"], item.role),
                        text=item.body,
                        artifacts=artifacts.get(item.revision)
                        if item.role == "assistant"
                        else None,
                    )
                    for item in reversed(messages)
                ],
            )

    def expire(self, db: Session, row: Conversation) -> None:
        if row.active_turn_id is None:
            return
        active = db.get(ConversationTurn, (row.id, row.active_turn_id), with_for_update=True)
        if active is None or active.finished_at is not None:
            row.active_turn_id = None
            return
        if active.lease_until > utc_now():
            return
        state = ConversationState.model_validate(row.state)
        state.pending = None
        state.error_code = "TURN_INTERRUPTED"
        row.protected_preview = None
        self.complete(
            db,
            row,
            active,
            state,
            None,
            Usage(),
            "A previous turn was interrupted. Review the cart or track the latest order.",
            "TURN_INTERRUPTED",
        )

    def reserve(
        self,
        cid: UUID,
        owner: UUID,
        session: UUID,
        command: TurnRequest | CartTurnRequest | ActionRequest,
    ) -> ReservedTurn | None:
        turn_id = command.action_id if isinstance(command, ActionRequest) else command.turn_id
        digest = sha256(command.model_dump_json().encode()).hexdigest()
        now = utc_now()
        with Session(self.engine) as db, db.begin():
            row = self.owned(db, cid, owner, lock=True)
            self.expire(db, row)
            existing = db.get(ConversationTurn, (cid, turn_id))
            if existing is not None:
                if existing.digest != digest:
                    raise HTTPException(409, "This request ID was used for different content")
                return None
            if row.active_turn_id is not None:
                raise HTTPException(409, "A turn is running for this conversation")
            revision = command.expected_revision
            if revision is not None and revision != row.revision:
                raise HTTPException(409, "This conversation changed. Refresh its state")
            state = ConversationState.model_validate(row.state)
            protected = row.protected_preview
            pending = state.pending
            action = None
            if isinstance(command, ActionRequest):
                if pending is None or (command.preview_ref, command.stage) != (
                    pending.reference,
                    pending.stage,
                ):
                    raise HTTPException(409, "Approval does not match this conversation")
                action = TrustedAction(turn_id, pending.reference, pending.stage, command.decision)
                text = (
                    "Approved the displayed action."
                    if command.decision == "approve"
                    else ("Declined the displayed action.")
                )
            elif isinstance(command, CartTurnRequest):
                text = {
                    "add": "Add the selected dish.",
                    "quantity": "Change the selected quantity.",
                    "remove": "Remove the selected dish.",
                    "clear": "Clear the cart.",
                    "review": "Review my order.",
                    "budget": "Review a new cart spending limit.",
                    "switch_restaurant": "Replace the cart with the selected restaurant and dish.",
                }[command.cart_control.operation]
            else:
                text = safe_message(command.text).strip()
                if not text:
                    raise HTTPException(422, "Enter a message")
                decision = approval_phrase(text, pending.stage if pending else None)
                if (
                    decision
                    and pending is not None
                    and revision is not None
                    and (command.preview_ref is None or command.preview_ref == pending.reference)
                ):
                    action = TrustedAction(turn_id, pending.reference, pending.stage, decision)
                if command.preview_ref is not None and (
                    pending is None
                    or command.preview_ref != pending.reference
                    or revision is None
                    or (action is None and approval_phrase(text) is not None)
                ):
                    raise HTTPException(409, "Text approval does not match this conversation")
            profile = db.get(Profile, owner)
            details: dict[str, object] = (
                {}
                if profile is None
                else {
                    "city": profile.city,
                    "diet": profile.diet,
                    "allergens": list(profile.allergens),
                    "budget_paise": profile.budget_paise,
                }
            )
            row.active_turn_id = turn_id
            row.revision += 1
            row.updated_at = now
            db.add(
                ConversationTurn(
                    conversation_id=cid,
                    id=turn_id,
                    digest=digest,
                    started_at=now,
                    lease_until=now + timedelta(seconds=self.timeout + 15),
                    events=[Started(turn_id=turn_id).model_dump(mode="json")],
                )
            )
            db.add(
                ConversationMessage(
                    conversation_id=cid,
                    revision=row.revision,
                    role="user",
                    body=text,
                )
            )
            return ReservedTurn(
                cid,
                turn_id,
                owner,
                session,
                row.revision,
                state,
                details,
                text,
                action,
                protected,
                command.cart_control if isinstance(command, CartTurnRequest) else None,
            )

    def append(self, cid: UUID, turn_id: UUID, event: TurnEvent) -> None:
        with Session(self.engine) as db, db.begin():
            row = db.get(ConversationTurn, (cid, turn_id), with_for_update=True)
            if row is None or row.finished_at is not None:
                return
            row.events = [*row.events, event.model_dump(mode="json")]

    def read(
        self,
        cid: UUID,
        owner: UUID,
        turn_id: UUID,
        offset: int,
    ) -> tuple[list[dict[str, object]], bool]:
        with Session(self.engine) as db, db.begin():
            row = self.owned(db, cid, owner, lock=True)
            self.expire(db, row)
            turn = db.get(ConversationTurn, (cid, turn_id))
            if turn is None:
                raise HTTPException(404, "Turn not found")
            return turn.events[offset:], turn.finished_at is not None

    def first_delivery(self, cid: UUID, turn_id: UUID) -> None:
        with Session(self.engine) as db, db.begin():
            turn = db.get(ConversationTurn, (cid, turn_id), with_for_update=True)
            if turn is not None and turn.first_event_ms is None:
                turn.first_event_ms = round((utc_now() - turn.started_at).total_seconds() * 1000)

    def finish(
        self,
        work: ReservedTurn,
        protected: str | None,
        usage: Usage,
        message: str,
        error: str | None,
        final_events: list[TurnEvent],
    ) -> None:
        with Session(self.engine) as db, db.begin():
            row = self.owned(db, work.conversation, work.owner, lock=True)
            turn = db.get(ConversationTurn, (work.conversation, work.id), with_for_update=True)
            if turn is None or turn.finished_at is not None or row.active_turn_id != work.id:
                return
            if not error:
                turn.events = [
                    *turn.events,
                    *(event.model_dump(mode="json") for event in final_events),
                ]
            self.complete(db, row, turn, work.state, protected, usage, message, error)

    @staticmethod
    def complete(
        db: Session,
        row: Conversation,
        turn: ConversationTurn,
        state: ConversationState,
        protected: str | None,
        usage: Usage,
        message: str,
        error: str | None,
    ) -> None:
        state.error_code = error
        usage.first_event_ms = turn.first_event_ms
        if error:
            turn.events = [
                *turn.events,
                TurnError(code=error, message=message).model_dump(mode="json"),
            ]
        turn.events = [
            *turn.events,
            MessageDelta(text=message).model_dump(mode="json"),
            Finished(revision=row.revision, metrics=usage).model_dump(mode="json"),
        ]
        now = utc_now()
        turn.finished_at = now
        row.updated_at = now
        row.active_turn_id = None
        row.state = state.model_dump(mode="json")
        row.protected_preview = protected if state.pending is not None else None
        db.add(
            ConversationMessage(
                conversation_id=row.id,
                revision=row.revision,
                role="assistant",
                body=message,
            )
        )

    def find_order(self, owner: UUID, reference: UUID | None) -> UUID | None:
        with Session(self.engine) as db:
            query = select(Order.id).where(Order.user_id == owner)
            if reference is not None:
                query = query.where(Order.confirmation_id == reference)
            return db.scalar(query.order_by(Order.placed_at.desc(), Order.id).limit(1))
