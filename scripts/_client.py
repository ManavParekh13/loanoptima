"""Tiny stdlib JSON client shared by the ops scripts (no third-party deps)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class Client:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/") + "/api/v1"
        self.token: str | None = None

    def call(self, method: str, path: str, body: dict | None = None, expect: int | tuple = (200, 201, 204)):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)  # noqa: S310
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - fixed http(s) base URL
                status, raw = resp.status, resp.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        expected = expect if isinstance(expect, tuple) else (expect,)
        payload = json.loads(raw) if raw else None
        if status not in expected:
            raise SystemExit(f"{method} {path} -> {status} (expected {expected}): {payload}")
        return payload
