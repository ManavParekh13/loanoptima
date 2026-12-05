"""Login sessions: short-lived access JWTs plus rotating refresh tokens.

* Every login starts a session (a refresh-token *family*).
* ``/auth/refresh`` swaps a refresh token for a new pair; the old one is spent.
* Presenting a spent token again means it was copied: the whole family is
  revoked, so both the thief and the user must sign in again.
* ``/auth/logout`` revokes the family. Access tokens carry the family id
  (``sid``) and are checked against it, so logout takes effect immediately.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import UnauthorizedError
from app.core.security import create_access_token, hash_refresh_token, new_refresh_token
from app.db.models import RefreshToken, User


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    expires_in: int
    refresh_token: str
    refresh_expires_in: int
    session_id: uuid.UUID


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    # SQLite hands back naive datetimes; PostgreSQL keeps the zone.
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def issue(db: Session, user: User, family_id: uuid.UUID | None = None) -> TokenPair:
    settings = get_settings()
    lifetime = timedelta(days=settings.refresh_token_days)
    raw, digest = new_refresh_token()
    row = RefreshToken(
        user_id=user.id, family_id=family_id or uuid.uuid4(), token_hash=digest, expires_at=_now() + lifetime
    )
    db.add(row)
    db.commit()
    access, expires_in = create_access_token(user.id, row.family_id)
    return TokenPair(access, expires_in, raw, int(lifetime.total_seconds()), row.family_id)


def revoke_family(db: Session, family_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    db.commit()


def rotate(db: Session, raw: str) -> tuple[User, TokenPair]:
    invalid = UnauthorizedError("Session expired; please sign in again", code="INVALID_REFRESH_TOKEN")
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw)))
    if row is None or row.revoked_at is not None or _aware(row.expires_at) <= _now():
        raise invalid
    # Spend the token atomically: of two concurrent uses, only one wins.
    spent = db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == row.id, RefreshToken.used_at.is_(None), RefreshToken.revoked_at.is_(None))
        .values(used_at=_now())
    )
    if spent.rowcount != 1:  # type: ignore[attr-defined]
        db.rollback()
        revoke_family(db, row.family_id)
        raise UnauthorizedError("Refresh token was already used; session revoked", code="REFRESH_TOKEN_REUSED")
    user = db.get(User, row.user_id)
    if user is None:
        raise invalid
    return user, issue(db, user, row.family_id)


def logout(db: Session, raw: str) -> None:
    row = db.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_refresh_token(raw)))
    if row is not None:
        revoke_family(db, row.family_id)


def session_active(db: Session, family_id: uuid.UUID) -> bool:
    return (
        db.scalar(
            select(RefreshToken.id)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .limit(1)
        )
        is not None
    )
