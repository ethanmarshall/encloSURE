"""Onshape sign-in: each visitor sends to their own Onshape account, never the server's."""

import io
import json
import urllib.error
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from enclosure import onshape_push
from enclosure.web import app


@pytest.fixture
def oauth(monkeypatch):
    monkeypatch.setenv("ONSHAPE_CLIENT_ID", "client-123")
    monkeypatch.setenv("ONSHAPE_CLIENT_SECRET", "s3cret")
    # The server also has API keys: with sign-in set up they must not be used for visitors.
    monkeypatch.setenv("ONSHAPE_ACCESS_KEY", "owner-key")
    monkeypatch.setenv("ONSHAPE_SECRET_KEY", "owner-secret")


BOX = {"size": [60, 40, 30]}


def connect(client, monkeypatch, token):
    r = client.get("/api/onshape/login?next=/", follow_redirects=False)
    assert r.status_code in (302, 307)
    q = parse_qs(urlparse(r.headers["location"]).query)
    monkeypatch.setattr(onshape_push, "exchange", lambda code, redirect: dict(token))
    r = client.get(f"/api/onshape/callback?code=abc&state={q['state'][0]}", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/"
    return q


def test_login_goes_to_onshape_with_this_sites_callback(oauth):
    c = TestClient(app)
    r = c.get("/api/onshape/login?next=/quote/", follow_redirects=False)
    loc = urlparse(r.headers["location"])
    q = parse_qs(loc.query)
    assert loc.netloc == "oauth.onshape.com" and q["client_id"] == ["client-123"]
    assert q["redirect_uri"] == ["http://testserver/api/onshape/callback"]
    assert "enclosure_onshape_state" in r.cookies


def test_callback_needs_the_matching_state(oauth, monkeypatch):
    c = TestClient(app)
    c.get("/api/onshape/login", follow_redirects=False)
    monkeypatch.setattr(onshape_push, "exchange", lambda code, redirect: {"access_token": "x"})
    assert c.get("/api/onshape/callback?code=abc&state=forged", follow_redirects=False).status_code == 400


def test_not_connected_never_falls_back_to_the_servers_keys(oauth, monkeypatch):
    called = []
    monkeypatch.setattr(onshape_push, "push", lambda *a, **k: called.append(k) or {})
    real = onshape_push._signed_headers
    monkeypatch.setattr(onshape_push, "_signed_headers", lambda *a, **k: called.append("keys") or real(*a, **k))
    r = TestClient(app).post("/api/onshape", json=BOX)
    assert r.status_code == 401
    assert called == []
    assert TestClient(app).get("/api/onshape/me").json() == {"mode": "oauth", "connected": False, "name": ""}


def test_each_visitor_sends_with_their_own_token(oauth, monkeypatch):
    seen = []

    def fake_push(text, name, conn=None):
        seen.append(conn.token["access_token"])
        return {"ids": {}, "document": "https://cad.onshape.com/documents/x", "feature_studio": "", "status": "OK"}

    monkeypatch.setattr(onshape_push, "push", fake_push)
    me, brother = TestClient(app), TestClient(app)
    connect(me, monkeypatch, {"access_token": "ethan-token", "refresh_token": "r1", "expires_at": 9_999_999_999})
    connect(brother, monkeypatch, {"access_token": "brother-token", "refresh_token": "r2", "expires_at": 9_999_999_999})
    assert me.post("/api/onshape", json=BOX).status_code == 200
    assert brother.post("/api/onshape", json=BOX).status_code == 200
    assert seen == ["ethan-token", "brother-token"]
    # The cookie holds the tokens encrypted, not readable.
    assert "brother-token" not in brother.cookies.get("enclosure_onshape")
    # Disconnecting forgets the account in that browser only.
    brother.post("/api/onshape/logout")
    assert brother.post("/api/onshape", json=BOX).status_code == 401
    assert me.post("/api/onshape", json=BOX).status_code == 200


def test_expired_token_is_refreshed_and_kept(oauth, monkeypatch):
    calls = []

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        auth = req.headers.get("Authorization")
        calls.append(auth)
        if auth == "Bearer old":
            raise urllib.error.HTTPError(req.full_url, 401, "expired", {}, io.BytesIO(b"{}"))
        return Resp(json.dumps({"name": "Brother In Law"}).encode())

    monkeypatch.setattr(onshape_push.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(onshape_push, "_token_request",
                        lambda fields: {"access_token": "new", "refresh_token": "r2", "expires_at": 9_999_999_999})
    conn = onshape_push.Conn({"access_token": "old", "refresh_token": "r1", "expires_at": 9_999_999_999})
    assert onshape_push.whoami(conn) == "Brother In Law"
    assert calls == ["Bearer old", "Bearer new"]
    assert conn.changed and conn.token["refresh_token"] == "r2"


def test_without_sign_in_the_servers_keys_still_work(monkeypatch):
    monkeypatch.delenv("ONSHAPE_CLIENT_ID", raising=False)
    monkeypatch.setenv("ONSHAPE_ACCESS_KEY", "k")
    monkeypatch.setenv("ONSHAPE_SECRET_KEY", "s")
    got = []
    monkeypatch.setattr(onshape_push, "push", lambda text, name, conn=None: got.append(conn.oauth) or {"ids": {}})
    assert TestClient(app).post("/api/onshape", json=BOX).status_code == 200
    assert got == [False]
    assert TestClient(app).get("/api/health").json()["onshape_mode"] == "keys"
