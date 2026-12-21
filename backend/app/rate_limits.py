"""Replica-safe fixed-window limits for public account endpoints."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256

from sqlalchemy import delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import RateLimitWindow


def consume_rate_limit(
    db: Session,
    action: str,
    remote_host: str,
    ip_limit: int,
    global_limit: int,
) -> int | None:
    now = datetime.now(UTC)
    window = now.replace(second=0, microsecond=0)
    ip_bucket = sha256(remote_host.encode("utf-8")).hexdigest()

    def hit(bucket: str, limit: int) -> int:
        stmt = insert(RateLimitWindow).values(
            action=action,
            bucket=bucket,
            window_start=window,
            hits=1,
        )
        return db.execute(
            stmt.on_conflict_do_update(
                index_elements=["action", "bucket", "window_start"],
                set_={"hits": func.least(RateLimitWindow.hits + 1, limit + 1)},
            ).returning(RateLimitWindow.hits)
        ).scalar_one()

    with db.begin():
        if hit(ip_bucket, ip_limit) > ip_limit:
            return 60 - now.second
        global_hits = hit("global", global_limit)
        if global_hits == 1:
            db.execute(
                delete(RateLimitWindow).where(
                    RateLimitWindow.action == action,
                    RateLimitWindow.window_start < window - timedelta(minutes=2),
                )
            )
        if global_hits > global_limit:
            return 60 - now.second
    return None
