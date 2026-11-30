"""Reserve application request budgets atomically in the shared SQLite account store."""

import hashlib
import time

from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from app.models.user import RequestBudget


def reserve_requests(db: Session, limits: list[tuple[str, int]], seconds: int) -> tuple[list[str], int]:
    now = int(time.time())
    end = (now // seconds + 1) * seconds
    db.execute(delete(RequestBudget).where(RequestBudget.expires_at <= now))
    reserved = []
    for key, maximum in limits:
        digest = hashlib.sha256(key.encode()).hexdigest()
        stmt = insert(RequestBudget).values(key=digest, expires_at=end, used=1)
        stmt = stmt.on_conflict_do_update(
            index_elements=[RequestBudget.key],
            set_={"used": RequestBudget.used + 1},
            where=RequestBudget.used < maximum,
        )
        if db.execute(stmt).rowcount != 1:
            db.rollback()
            raise HTTPException(429, detail={"code": "REQUEST_BUDGET", "message": "已达到请求次数上限，请稍后重试"},
                                headers={"Retry-After": str(end - now)})
        reserved.append(digest)
    db.commit()
    return reserved, end


def refund_successful_login(db: Session, reservation: tuple[list[str], int]) -> None:
    # Commit together with the new session. Other concurrent failures still count.
    keys, end = reservation
    db.execute(update(RequestBudget).where(
        RequestBudget.key.in_(keys), RequestBudget.expires_at == end, RequestBudget.used > 0,
    ).values(used=RequestBudget.used - 1))
