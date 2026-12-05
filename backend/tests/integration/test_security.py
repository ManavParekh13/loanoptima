import logging
import time
import uuid

import jwt
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import create_access_token, decode_access_token, hash_password, verify_password
from app.main import create_app
from tests.conftest import register


def test_password_hashing_roundtrip():
    h = hash_password("correct horse 1", iterations=1000)
    assert h.startswith("pbkdf2_sha256$1000$")
    assert verify_password("correct horse 1", h)
    assert not verify_password("correct horse 2", h)
    assert not verify_password("x", "garbage")
    assert hash_password("same-pass1", iterations=1000) != hash_password("same-pass1", iterations=1000)  # salted


def test_jwt_roundtrip_and_expiry():
    uid, sid = uuid.uuid4(), uuid.uuid4()
    token, _ = create_access_token(uid, sid)
    assert decode_access_token(token) == (uid, sid)
    s = get_settings()
    base = {"sub": str(uid), "sid": str(sid), "type": "access"}
    expired = jwt.encode({**base, "exp": int(time.time()) - 10}, s.jwt_secret, "HS256")
    assert decode_access_token(expired) is None
    forged = jwt.encode({**base, "exp": int(time.time()) + 60}, "another-secret-that-is-long-enough-32b", "HS256")
    assert decode_access_token(forged) is None
    wrong_type = jwt.encode({**base, "exp": int(time.time()) + 60, "type": "refresh"}, s.jwt_secret, "HS256")
    assert decode_access_token(wrong_type) is None
    no_session = jwt.encode({"sub": str(uid), "type": "access", "exp": int(time.time()) + 60}, s.jwt_secret, "HS256")
    assert decode_access_token(no_session) is None


def test_security_headers_and_request_id(client):
    r = client.get("/api/v1/health")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]
    assert len(r.headers["X-Request-ID"]) == 32
    r2 = client.get("/api/v1/health", headers={"X-Request-ID": "trace-abc-123"})
    assert r2.headers["X-Request-ID"] == "trace-abc-123"
    r3 = client.get("/api/v1/health", headers={"X-Request-ID": "bad id with spaces<script>"})
    assert r3.headers["X-Request-ID"] != "bad id with spaces<script>"


def test_error_request_id_matches_header(client):
    r = client.get("/api/v1/loans", headers={"X-Request-ID": "rid-42"})
    assert r.json()["error"]["request_id"] == "rid-42"
    assert r.headers["X-Request-ID"] == "rid-42"


def test_cors_allows_configured_origin_only(client):
    ok = client.options(
        "/api/v1/loans", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"}
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    bad = client.options(
        "/api/v1/loans", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"}
    )
    assert "access-control-allow-origin" not in bad.headers


def test_rate_limit_returns_429():
    settings = Settings(rate_limit_per_minute=3)
    with TestClient(create_app(settings)) as c:
        codes = [c.get("/api/v1/loans").status_code for _ in range(5)]
        assert codes[:3] == [401, 401, 401]
        assert codes[3:] == [429, 429]
        r = c.get("/api/v1/loans")
        assert r.json()["error"]["code"] == "RATE_LIMITED" and "Retry-After" in r.headers
        assert c.get("/api/v1/health").status_code == 200  # probes are never limited


def test_logs_are_structured_and_never_contain_secrets(client, caplog):
    caplog.set_level(logging.INFO, logger="loanoptima.access")
    password = "Very-Secret-pw-9"
    reg = register(client, "logcheck@example.com", password)
    token = reg["access_token"]
    client.get("/api/v1/loans", headers={"Authorization": f"Bearer {token}"})
    records = [r for r in caplog.records if r.name == "loanoptima.access"]
    assert records, "access log lines expected"
    rec = records[-1]
    for field in ("endpoint", "method", "status_code", "duration_ms", "user_id"):
        assert hasattr(rec, field)
    assert rec.user_id == reg["user"]["id"]
    blob = " ".join(str(r.__dict__) for r in caplog.records)
    assert password not in blob and token not in blob and "logcheck@example.com" not in blob


def test_production_requires_real_secret():
    import pytest

    with pytest.raises(RuntimeError):
        Settings(environment="production", jwt_secret="dev-only-insecure-secret-change-me").validate_for_runtime()


def test_cors_origins_parse_from_comma_separated_env(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "http://a.example, http://b.example")
    assert Settings().cors_origins == ["http://a.example", "http://b.example"]
    monkeypatch.setenv("CORS_ORIGINS", '["http://c.example"]')
    assert Settings().cors_origins == ["http://c.example"]
