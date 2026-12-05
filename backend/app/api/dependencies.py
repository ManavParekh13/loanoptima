from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.errors import UnauthorizedError
from app.core.security import decode_access_token
from app.db.database import get_db
from app.db.models import Loan, User
from app.services import auth_service, loan_service

bearer = HTTPBearer(auto_error=False, description="JWT access token from /auth/login")

DB = Annotated[Session, Depends(get_db)]


def get_current_user(
    request: Request,
    db: DB,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise UnauthorizedError("Missing bearer token", code="AUTH_REQUIRED")
    claims = decode_access_token(creds.credentials)
    if claims is None:
        raise UnauthorizedError("Invalid or expired token", code="INVALID_TOKEN")
    user_id, session_id = claims
    user = db.get(User, user_id)
    if user is None or not auth_service.session_active(db, session_id):
        raise UnauthorizedError("Invalid or expired token", code="INVALID_TOKEN")
    request.state.user_id = str(user.id)
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def owned_loan(loan_id: uuid.UUID, user: CurrentUser, db: DB) -> Loan:
    return loan_service.get_owned_loan(db, user, loan_id)


OwnedLoan = Annotated[Loan, Depends(owned_loan)]
