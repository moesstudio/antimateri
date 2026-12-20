"""OAuth 2.1 (PKCE S256 + DCR) and Bearer token verification tests."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI
from fastapi.testclient import TestClient

from antimateri.auth import AuthManager, create_oauth_router


def _build_test_app(secret: str = "super-secret-token") -> tuple[FastAPI, AuthManager]:
    mgr = AuthManager(secret_token=secret, issuer="http://testserver")
    app = FastAPI()
    app.include_router(create_oauth_router(mgr))
    return app, mgr


def test_oauth_metadata_and_pkce_flow() -> None:
    app, mgr = _build_test_app()
    client = TestClient(app)

    meta = client.get("/.well-known/oauth-authorization-server")
    assert meta.status_code == 200
    data = meta.json()
    assert "S256" in data["code_challenge_methods_supported"]

    reg = client.post(
        "/oauth/register",
        json={"client_name": "Gemini Web", "redirect_uris": ["http://localhost:9999/cb"]},
    )
    assert reg.status_code == 201
    client_id = reg.json()["client_id"]

    verifier = "test-pkce-code-verifier-with-enough-entropy-123456"
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )

    auth_resp = client.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": "http://localhost:9999/cb",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "scope": "mcp:tools",
            "secret_token": "super-secret-token",
        },
        follow_redirects=False,
    )
    assert auth_resp.status_code == 302
    loc = auth_resp.headers["location"]
    qs = parse_qs(urlparse(loc).query)
    code = qs["code"][0]
    assert qs["state"][0] == "xyz"

    # Wrong verifier must fail
    bad_tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": "http://localhost:9999/cb",
            "code_verifier": "wrong-verifier",
            "client_id": client_id,
        },
    )
    assert bad_tok.status_code == 400

    # Re-issue code and exchange with valid verifier
    auth_resp2 = client.post(
        "/oauth/authorize",
        data={
            "client_id": client_id,
            "redirect_uri": "http://localhost:9999/cb",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "xyz",
            "scope": "mcp:tools",
            "secret_token": "super-secret-token",
        },
        follow_redirects=False,
    )
    code2 = parse_qs(urlparse(auth_resp2.headers["location"]).query)["code"][0]

    tok = client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code2,
            "redirect_uri": "http://localhost:9999/cb",
            "code_verifier": verifier,
            "client_id": client_id,
        },
    )
    assert tok.status_code == 200
    access_token = tok.json()["access_token"]
    assert mgr.verify_bearer(access_token) is True
    assert mgr.verify_bearer("super-secret-token") is True
    assert mgr.verify_bearer("invalid-token") is False


def test_oauth_rate_limiting_returns_429() -> None:
    mgr = AuthManager(
        secret_token="super-secret-token",
        issuer="http://testserver",
        rate_limit_max=2,
        rate_limit_window=60,
    )
    app = FastAPI()
    app.include_router(create_oauth_router(mgr))
    client = TestClient(app)

    payload = {
        "client_id": "c1",
        "redirect_uri": "http://localhost:9999/cb",
        "code_challenge": "abc",
        "code_challenge_method": "S256",
        "secret_token": "wrong",
    }
    assert client.post("/oauth/authorize", data=payload).status_code == 403
    assert client.post("/oauth/authorize", data=payload).status_code == 403
    assert client.post("/oauth/authorize", data=payload).status_code == 429


def test_oauth_state_persists_across_restarts(tmp_path) -> None:
    state_file = tmp_path / "oauth-state.json"
    mgr1 = AuthManager(
        secret_token="super-secret-token",
        issuer="http://testserver",
        state_file=state_file,
    )
    reg = mgr1.register_client(
        {"client_name": "Gemini Web", "redirect_uris": ["http://localhost:9999/cb"]}
    )
    verifier = "persistent-pkce-verifier-with-enough-length-12345"
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    code = mgr1.create_auth_code(
        client_id=reg["client_id"],
        redirect_uri="http://localhost:9999/cb",
        code_challenge=challenge,
    )
    tok = mgr1.exchange_code(
        code=code,
        redirect_uri="http://localhost:9999/cb",
        client_id=reg["client_id"],
        code_verifier=verifier,
    )
    issued = tok["access_token"]
    assert state_file.exists()

    mgr2 = AuthManager(
        secret_token="super-secret-token",
        issuer="http://testserver",
        state_file=state_file,
    )
    assert reg["client_id"] in mgr2.clients
    assert mgr2.verify_bearer(issued) is True
