"""Refresh-token sessions, logout, and the shared (Redis) rate limiter."""

import asyncio

import fakeredis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.middleware import MemoryCounter, RateLimitMiddleware, RedisCounter
from tests.conftest import register

ME = "/api/v1/auth/me"


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_login_returns_short_access_and_long_refresh_tokens(client):
    body = register(client)
    assert body["expires_in"] == 15 * 60
    assert body["refresh_expires_in"] == 14 * 24 * 3600
    assert len(body["refresh_token"]) >= 40


def test_refresh_rotates_and_the_new_pair_works(client):
    first = register(client)
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert r.status_code == 200, r.text
    second = r.json()
    assert second["refresh_token"] != first["refresh_token"]
    assert client.get(ME, headers=bearer(second["access_token"])).status_code == 200
    # the access token issued before the rotation belongs to the same session and keeps working
    assert client.get(ME, headers=bearer(first["access_token"])).status_code == 200


def test_reusing_a_spent_refresh_token_revokes_the_whole_session(client):
    first = register(client)
    second = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]}).json()
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "REFRESH_TOKEN_REUSED"
    # the legitimate holder's newer tokens are dead too
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": second["refresh_token"]}).status_code == 401
    assert client.get(ME, headers=bearer(second["access_token"])).status_code == 401


def test_logout_revokes_access_and_refresh_tokens_immediately(client):
    body = register(client)
    assert client.get(ME, headers=bearer(body["access_token"])).status_code == 200
    assert client.post("/api/v1/auth/logout", json={"refresh_token": body["refresh_token"]}).status_code == 204
    assert client.get(ME, headers=bearer(body["access_token"])).status_code == 401
    assert client.post("/api/v1/auth/refresh", json={"refresh_token": body["refresh_token"]}).status_code == 401


def test_logout_ends_only_that_session(client):
    email, password = "two-devices@example.com", "s3cure-pass!"
    phone = register(client, email, password)
    laptop = client.post("/api/v1/auth/login", json={"email": email, "password": password}).json()
    client.post("/api/v1/auth/logout", json={"refresh_token": phone["refresh_token"]})
    assert client.get(ME, headers=bearer(laptop["access_token"])).status_code == 200


def test_unknown_refresh_token_is_rejected_without_detail(client):
    r = client.post("/api/v1/auth/refresh", json={"refresh_token": "x" * 64})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_REFRESH_TOKEN"


# --------------------------------------------------------------------------- rate limiting


def _limited_app(counter, per_minute=3) -> TestClient:
    app = FastAPI()

    @app.get("/api/v1/ping")
    def ping():
        return {"ok": True}

    app.add_middleware(RateLimitMiddleware, per_minute=per_minute, counter=counter)
    return TestClient(app)


def test_redis_counter_is_shared_between_workers():
    server = fakeredis.FakeServer()
    # two "workers", each with its own client to the same Redis
    w1 = _limited_app(RedisCounter(fakeredis.FakeAsyncRedis(server=server)))
    w2 = _limited_app(RedisCounter(fakeredis.FakeAsyncRedis(server=server)))
    codes = [w.get("/api/v1/ping").status_code for w in (w1, w2, w1, w2)]
    assert codes == [200, 200, 200, 429]
    limited = w2.get("/api/v1/ping")
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(limited.headers["Retry-After"]) <= 60


def test_in_process_counters_are_per_worker():
    w1, w2 = _limited_app(MemoryCounter()), _limited_app(MemoryCounter())
    assert [w.get("/api/v1/ping").status_code for w in (w1, w2, w1, w2)] == [200, 200, 200, 200]


def test_redis_outage_falls_back_to_local_counting(caplog):
    server = fakeredis.FakeServer()
    server.connected = False
    counter = RedisCounter(fakeredis.FakeAsyncRedis(server=server))
    app = _limited_app(counter, per_minute=2)
    assert [app.get("/api/v1/ping").status_code for _ in range(3)] == [200, 200, 429]
    assert "Redis unavailable" in caplog.text


@pytest.mark.parametrize("hits", [1, 5])
def test_redis_keys_expire(hits):
    server = fakeredis.FakeServer()
    client = fakeredis.FakeAsyncRedis(server=server)
    counter = RedisCounter(client)

    async def run():
        for _ in range(hits):
            await counter.hit("k", 1, 70)
        return await client.ttl("k"), int(await client.get("k"))

    ttl, count = asyncio.run(run())
    assert 0 < ttl <= 70
    assert count == hits
