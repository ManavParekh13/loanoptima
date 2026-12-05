from __future__ import annotations

from fastapi import APIRouter, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import DB, CurrentUser
from app.core.errors import ConflictError, UnauthorizedError
from app.core.security import hash_password, verify_password
from app.db.models import User
from app.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest, TokenResponse, UserOut
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

# Verified against when the email is unknown, so response time does not reveal
# whether an account exists.
_DUMMY_HASH = hash_password("timing-equaliser-not-a-password", iterations=1000)


def _response(user: User, pair: auth_service.TokenPair) -> TokenResponse:
    return TokenResponse(
        access_token=pair.access_token,
        expires_in=pair.expires_in,
        refresh_token=pair.refresh_token,
        refresh_expires_in=pair.refresh_expires_in,
        user=UserOut.model_validate(user),
    )


def _token(db: DB, user: User) -> TokenResponse:
    return _response(user, auth_service.issue(db, user))


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, db: DB) -> TokenResponse:
    if db.scalar(select(User.id).where(User.email == body.email)) is not None:
        raise ConflictError("An account with this email already exists", code="EMAIL_TAKEN")
    user = User(email=body.email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("An account with this email already exists", code="EMAIL_TAKEN") from exc
    db.refresh(user)
    return _token(db, user)


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, db: DB) -> TokenResponse:
    user = db.scalar(select(User).where(User.email == body.email))
    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        raise UnauthorizedError("Invalid email or password", code="INVALID_CREDENTIALS")
    if not verify_password(body.password, user.password_hash):
        raise UnauthorizedError("Invalid email or password", code="INVALID_CREDENTIALS")
    return _token(db, user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(body: RefreshRequest, db: DB) -> TokenResponse:
    """Exchange a refresh token for a new access + refresh pair (the old refresh token is spent)."""
    user, pair = auth_service.rotate(db, body.refresh_token)
    return _response(user, pair)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(body: RefreshRequest, db: DB) -> Response:
    """End the session: its refresh tokens and access tokens stop working immediately."""
    auth_service.logout(db, body.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser) -> User:
    return user
