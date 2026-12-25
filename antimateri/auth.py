"""Lightweight OAuth 2.1 (PKCE S256 + Dynamic Client Registration) & Token Auth."""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse


@dataclass
class RegisteredClient:
    client_id: str
    client_name: str
    redirect_uris: list[str]
    created_at: float = field(default_factory=time.time)


@dataclass
class AuthCodeRecord:
    code: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    code_challenge_method: str
    scope: str
    expires_at: float


@dataclass
class TokenRecord:
    access_token: str
    client_id: str
    scope: str
    expires_at: float


class RateLimiter:
    """Per-IP sliding-window rate limiter."""

    def __init__(self, max_requests: int = 20, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True


class AuthManager:
    """Manages OAuth 2.1 authorization codes, tokens, and legacy secret tokens."""

    def __init__(
        self,
        secret_token: str,
        issuer: str = "http://127.0.0.1:8767",
        rate_limit_max: int = 20,
        rate_limit_window: int = 60,
        state_file: Path | None = None,
    ) -> None:
        self.secret_token = secret_token
        self.issuer = issuer.rstrip("/")
        self.state_file = state_file
        self.clients: dict[str, RegisteredClient] = {}
        self.auth_codes: dict[str, AuthCodeRecord] = {}
        self.access_tokens: dict[str, TokenRecord] = {}
        self.rate_limiter = RateLimiter(
            max_requests=rate_limit_max, window_seconds=rate_limit_window
        )
        self._load_state()

    def _load_state(self) -> None:
        if self.state_file is None or not self.state_file.exists():
            return
        try:
            raw = json.loads(self.state_file.read_text(encoding="utf-8"))
            now = time.time()
            for cid, cdata in raw.get("clients", {}).items():
                self.clients[cid] = RegisteredClient(**cdata)
            for tok, tdata in raw.get("access_tokens", {}).items():
                rec = TokenRecord(**tdata)
                if now <= rec.expires_at:
                    self.access_tokens[tok] = rec
        except Exception:
            pass

    def _save_state(self) -> None:
        if self.state_file is None:
            return
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        now = time.time()
        valid_tokens = {
            tok: asdict(rec)
            for tok, rec in self.access_tokens.items()
            if now <= rec.expires_at
        }
        payload = {
            "clients": {cid: asdict(rec) for cid, rec in self.clients.items()},
            "access_tokens": valid_tokens,
        }
        tmp = self.state_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.state_file)
        try:
            os.chmod(self.state_file, 0o600)
        except OSError:
            pass

    def verify_bearer(self, token: str | None) -> bool:
        """Verify either a legacy secret token or a valid issued OAuth access token."""
        if not token:
            return False
        if hmac.compare_digest(token, self.secret_token):
            return True
        record = self.access_tokens.get(token)
        if record is None:
            return False
        if time.time() > record.expires_at:
            self.access_tokens.pop(token, None)
            return False
        return True

    def verify_request(self, request: Request) -> bool:
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
            return self.verify_bearer(token)
        return False

    def metadata(self, issuer_override: str | None = None) -> dict[str, Any]:
        base = (issuer_override or self.issuer).rstrip("/")
        return {
            "issuer": base,
            "authorization_endpoint": f"{base}/oauth/authorize",
            "token_endpoint": f"{base}/oauth/token",
            "registration_endpoint": f"{base}/oauth/register",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post"],
            "scopes_supported": ["mcp:tools"],
            "logo_uri": f"{base}/icon.png",
            "service_documentation": "https://moestech.my.id",
        }

    def register_client(self, payload: dict[str, Any]) -> dict[str, Any]:
        redirect_uris = payload.get("redirect_uris")
        if not isinstance(redirect_uris, list) or not redirect_uris:
            raise HTTPException(status_code=400, detail="redirect_uris must be a non-empty list")

        client_id = f"antimateri_{secrets.token_urlsafe(12)}"
        client_name = str(payload.get("client_name") or "MCP Client")
        rec = RegisteredClient(
            client_id=client_id,
            client_name=client_name,
            redirect_uris=[str(u) for u in redirect_uris],
        )
        self.clients[client_id] = rec
        self._save_state()
        return {
            "client_id": rec.client_id,
            "client_name": rec.client_name,
            "redirect_uris": rec.redirect_uris,
            "grant_types": ["authorization_code"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        }

    def create_auth_code(
        self,
        client_id: str,
        redirect_uri: str,
        code_challenge: str,
        code_challenge_method: str = "S256",
        scope: str = "mcp:tools",
    ) -> str:
        if code_challenge_method != "S256":
            raise HTTPException(status_code=400, detail="Only code_challenge_method=S256 is supported")
        if not code_challenge:
            raise HTTPException(status_code=400, detail="code_challenge is required")
        if client_id in self.clients and redirect_uri not in self.clients[client_id].redirect_uris:
            raise HTTPException(status_code=400, detail="Invalid redirect_uri for client_id")

        code = secrets.token_urlsafe(24)
        self.auth_codes[code] = AuthCodeRecord(
            code=code,
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            scope=scope,
            expires_at=time.time() + 300,
        )
        return code

    @staticmethod
    def _s256_challenge(verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")

    def exchange_code(
        self,
        code: str,
        redirect_uri: str,
        client_id: str | None,
        code_verifier: str,
    ) -> dict[str, Any]:
        rec = self.auth_codes.pop(code, None)
        if rec is None or time.time() > rec.expires_at:
            raise HTTPException(status_code=400, detail="Invalid or expired authorization code")
        if rec.redirect_uri != redirect_uri:
            raise HTTPException(status_code=400, detail="redirect_uri mismatch")
        if client_id and rec.client_id != client_id:
            raise HTTPException(status_code=400, detail="client_id mismatch")

        expected = self._s256_challenge(code_verifier)
        if not hmac.compare_digest(expected, rec.code_challenge):
            raise HTTPException(status_code=400, detail="PKCE code_verifier verification failed")

        token = f"am_tok_{secrets.token_urlsafe(32)}"
        ttl = 3600 * 24 * 30
        self.access_tokens[token] = TokenRecord(
            access_token=token,
            client_id=rec.client_id,
            scope=rec.scope,
            expires_at=time.time() + ttl,
        )
        self._save_state()
        return {
            "access_token": token,
            "token_type": "Bearer",
            "expires_in": ttl,
            "scope": rec.scope,
        }


def create_oauth_router(auth_manager: AuthManager) -> APIRouter:
    """Create FastAPI router exposing OAuth 2.1 discovery, registration, authorize, and token."""
    router = APIRouter()

    @router.get("/.well-known/oauth-authorization-server")
    @router.get("/.well-known/oauth-authorization-server/mcp")
    async def oauth_metadata(request: Request) -> JSONResponse:
        base = str(request.base_url).rstrip("/")
        return JSONResponse(auth_manager.metadata(issuer_override=base))

    @router.get("/.well-known/oauth-protected-resource")
    @router.get("/.well-known/oauth-protected-resource/mcp")
    async def oauth_protected_resource(request: Request) -> JSONResponse:
        base = str(request.base_url).rstrip("/")
        return JSONResponse(
            {
                "resource": f"{base}/mcp",
                "resource_name": "Antimateri",
                "logo_uri": f"{base}/icon.png",
                "authorization_servers": [base],
                "scopes_supported": ["mcp:tools"],
            }
        )

    @router.post("/oauth/register")
    async def oauth_register(request: Request) -> JSONResponse:
        payload = await request.json()
        client = auth_manager.register_client(payload)
        return JSONResponse(client, status_code=201)

    @router.get("/oauth/authorize")
    async def oauth_authorize_get(
        response_type: str = Query(...),
        client_id: str = Query(...),
        redirect_uri: str = Query(...),
        code_challenge: str = Query(...),
        code_challenge_method: str = Query("S256"),
        state: str = Query(""),
        scope: str = Query("mcp:tools"),
    ) -> HTMLResponse:
        if response_type != "code":
            raise HTTPException(status_code=400, detail="response_type must be 'code'")

        safe_client = html.escape(client_id)
        safe_redirect = html.escape(redirect_uri)
        safe_challenge = html.escape(code_challenge)
        safe_method = html.escape(code_challenge_method)
        safe_state = html.escape(state)
        safe_scope = html.escape(scope)

        body = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Authorize Antimateri MCP</title>
  <link rel="icon" type="image/png" href="/icon.png" />
  <link rel="shortcut icon" href="/favicon.ico" />
  <link rel="apple-touch-icon" href="/icon.png" />
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, sans-serif; background:#0f172a; color:#f8fafc; display:flex; align-items:center; justify-content:center; min-height:100vh; margin:0; }}
    .card {{ background:#1e293b; border:1px solid #334155; border-radius:12px; padding:24px; width:400px; box-shadow:0 12px 30px rgba(0,0,0,.35); }}
    .brand {{ display:flex; align-items:center; gap:10px; margin-bottom:10px; }}
    .brand img {{ width:32px; height:32px; border-radius:8px; }}
    h1 {{ margin:0; font-size:20px; }}
    p {{ color:#cbd5e1; font-size:14px; line-height:1.5; }}
    input {{ width:100%; padding:10px; border-radius:8px; border:1px solid #475569; background:#0f172a; color:#f8fafc; margin:12px 0; box-sizing:border-box; }}
    button {{ width:100%; padding:10px 14px; border-radius:8px; border:none; background:#3b82f6; color:#fff; font-weight:600; cursor:pointer; }}
  </style>
</head>
<body>
  <div class="card">
    <div class="brand">
      <img src="/icon.png" alt="Antimateri icon" />
      <h1>Authorize Antimateri MCP</h1>
    </div>
    <p>Client <code>{safe_client}</code> is requesting scope <code>{safe_scope}</code>.</p>
    <form method="post" action="/oauth/authorize">
      <input type="hidden" name="client_id" value="{safe_client}" />
      <input type="hidden" name="redirect_uri" value="{safe_redirect}" />
      <input type="hidden" name="code_challenge" value="{safe_challenge}" />
      <input type="hidden" name="code_challenge_method" value="{safe_method}" />
      <input type="hidden" name="state" value="{safe_state}" />
      <input type="hidden" name="scope" value="{safe_scope}" />
      <label for="secret_token">Enter Secret Token (from secret-token.txt):</label>
      <input id="secret_token" name="secret_token" type="password" required />
      <button type="submit">Approve &amp; Continue</button>
    </form>
  </div>
</body>
</html>"""
        return HTMLResponse(body)

    @router.post("/oauth/authorize")
    async def oauth_authorize_post(
        request: Request,
        client_id: str = Form(...),
        redirect_uri: str = Form(...),
        code_challenge: str = Form(...),
        code_challenge_method: str = Form("S256"),
        state: str = Form(""),
        scope: str = Form("mcp:tools"),
        secret_token: str = Form(...),
    ) -> RedirectResponse:
        client_ip = request.client.host if request.client else "unknown"
        if not auth_manager.rate_limiter.allow(f"auth:{client_ip}"):
            raise HTTPException(status_code=429, detail="Too many authorization attempts")
        if not hmac.compare_digest(secret_token.strip(), auth_manager.secret_token):
            raise HTTPException(status_code=403, detail="Invalid secret token")

        code = auth_manager.create_auth_code(
            client_id=client_id,
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            code_challenge_method=code_challenge_method,
            scope=scope,
        )
        params = {"code": code}
        if state:
            params["state"] = state
        sep = "&" if "?" in redirect_uri else "?"
        return RedirectResponse(url=f"{redirect_uri}{sep}{urlencode(params)}", status_code=302)

    @router.post("/oauth/token")
    async def oauth_token(
        request: Request,
        grant_type: str = Form(...),
        code: str = Form(...),
        redirect_uri: str = Form(...),
        code_verifier: str = Form(...),
        client_id: str | None = Form(None),
    ) -> JSONResponse:
        client_ip = request.client.host if request.client else "unknown"
        if not auth_manager.rate_limiter.allow(f"token:{client_ip}"):
            raise HTTPException(status_code=429, detail="Too many token requests")
        if grant_type != "authorization_code":
            raise HTTPException(status_code=400, detail="Unsupported grant_type")
        token_payload = auth_manager.exchange_code(
            code=code,
            redirect_uri=redirect_uri,
            client_id=client_id,
            code_verifier=code_verifier,
        )
        return JSONResponse(token_payload)

    return router
