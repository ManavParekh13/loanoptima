"""Test fixtures.

By default the API tests run against in-memory SQLite. Set TEST_DATABASE_URL
(e.g. postgresql+psycopg://user:pw@localhost:5432/loanoptima_test) to run the
same suite against PostgreSQL - CI does this.
"""

from __future__ import annotations

import os

os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", "sqlite://")
os.environ.setdefault("PASSWORD_HASH_ITERATIONS", "1000")
os.environ.setdefault("RATE_LIMIT_PER_MINUTE", "0")
os.environ.setdefault("JWT_SECRET", "test-secret-not-used-anywhere-else-0123456789")
os.environ.setdefault("LOG_LEVEL", "WARNING")

import itertools  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import models  # noqa: E402,F401
from app.db.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402

_counter = itertools.count()

HOME_LOAN = {
    "name": "Home loan",
    "principal": 5000000,
    "annual_interest_rate": 8.5,
    "tenure_months": 240,
    "start_date": "2026-12-05",
    "loan_type": "home",
}


@pytest.fixture(autouse=True)
def _fresh_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


def register(client: TestClient, email: str | None = None, password: str = "s3cure-pass!") -> dict:
    email = email or f"user{next(_counter)}@example.com"
    r = client.post("/api/v1/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def auth(client: TestClient) -> dict[str, str]:
    token = register(client)["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def loan(client: TestClient, auth: dict[str, str]) -> dict:
    r = client.post("/api/v1/loans", json=HOME_LOAN, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()
