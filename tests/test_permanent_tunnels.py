"""Tests for permanent tunnel modes (Cloudflare Named, ngrok), Tailscale health-check, RFC 9728 & CORS."""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

from httpx import ASGITransport, AsyncClient

from antimateri.admin import create_admin_app
from antimateri.auth import AuthManager
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger
from antimateri.server import _is_allowed_host, create_mcp_app
from antimateri.tools import RuntimeContext
from antimateri.tunnel import TunnelManager


def _make_ctx(tmp_path: Path) -> RuntimeContext:
    cfg = AppConfig(allowed_paths=[str(tmp_path)], access_scope="project_folders")
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=tmp_path / "logs" / "audit.jsonl"),
        base_dir=tmp_path,
    )


def test_allowed_host_supports_custom_and_ngrok() -> None:
    assert _is_allowed_host("abc.trycloudflare.com") is True
    assert _is_allowed_host("pc.tail1234.ts.net") is True
    assert _is_allowed_host("demo.ngrok-free.app") is True
    assert _is_allowed_host("demo.ngrok-free.dev") is True
    assert _is_allowed_host("demo.ngrok.app") is True
    assert _is_allowed_host("demo.ngrok.io") is True
    assert _is_allowed_host("mcp.example.com", extra_hosts={"mcp.example.com"}) is True
    assert _is_allowed_host("evil.example.com", extra_hosts={"mcp.example.com"}) is False


async def test_rfc9728_mcp_suffix_and_cors_preflight(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    ctx.config.tunnel.cloudflare_hostname = "https://mcp.example.com/mcp"
    auth = AuthManager(secret_token="sec", issuer="https://mcp.example.com")
    app = create_mcp_app(ctx, auth)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://mcp.example.com") as client:
        r_pr = await client.get("/.well-known/oauth-protected-resource/mcp")
        assert r_pr.status_code == 200
        assert r_pr.json()["resource"] == "https://mcp.example.com/mcp"

        r_as = await client.get("/.well-known/oauth-authorization-server/mcp")
        assert r_as.status_code == 200
        assert "authorization_endpoint" in r_as.json()

        r_opt = await client.options(
            "/mcp",
            headers={
                "Origin": "https://gemini.google.com",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization, Content-Type",
            },
        )
        assert r_opt.status_code == 200
        assert r_opt.headers.get("access-control-allow-origin") == "*"


def test_cloudflare_named_missing_config(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    st = tm.start(mode="cloudflare_named", cloudflare_token="", cloudflare_hostname="")
    assert st.active is False
    assert "Cloudflare Tunnel Token" in st.message


def test_cloudflare_named_mocked_start(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.stdout = io.StringIO("INF Registered tunnel connection connIndex=0\n")

    with (
        patch.object(tm, "_resolve_cloudflared", return_value="cloudflared"),
        patch("antimateri.tunnel.subprocess.Popen", return_value=fake_proc) as mock_popen,
    ):
        st = tm.start(
            mode="cloudflare_named",
            cloudflare_token="tok_secret_123",
            cloudflare_hostname="https://win.example.com/mcp",
        )

    assert st.active is True
    assert st.mode == "cloudflare_named"
    assert st.url == "https://win.example.com"
    assert (tmp_path / "public-url.txt").read_text(encoding="utf-8").strip() == "https://win.example.com/mcp"
    cmd = mock_popen.call_args.args[0]
    assert "--token" in cmd and "tok_secret_123" in cmd


def test_ngrok_missing_binary(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    with patch("antimateri.tunnel.TunnelManager._find_ngrok", return_value=None):
        st = tm.start(mode="ngrok", ngrok_domain="demo.ngrok-free.app")
    assert st.active is False
    assert st.action_url == "https://ngrok.com/download"
    assert st.action_label == "Download ngrok"


def test_ngrok_mocked_start_uses_env_for_authtoken(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.stdout = io.StringIO("msg=\"started tunnel\" url=https://demo.ngrok-free.app\n")

    with (
        patch("antimateri.tunnel.TunnelManager._find_ngrok", return_value="ngrok"),
        patch("antimateri.tunnel.subprocess.Popen", return_value=fake_proc) as mock_popen,
    ):
        st = tm.start(
            mode="ngrok",
            ngrok_authtoken="ng_secret_tok",
            ngrok_domain="https://demo.ngrok-free.app/mcp",
        )

    assert st.active is True
    assert st.mode == "ngrok"
    assert st.url == "https://demo.ngrok-free.app"
    assert (tmp_path / "public-url.txt").read_text(encoding="utf-8").strip() == "https://demo.ngrok-free.app/mcp"
    cmd = mock_popen.call_args.args[0]
    env = mock_popen.call_args.kwargs["env"]
    assert "ng_secret_tok" not in " ".join(cmd)
    assert env["NGROK_AUTHTOKEN"] == "ng_secret_tok"


def test_tailscale_verify_public_health(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    ok_res = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")
    with (
        patch("antimateri.tunnel.TunnelManager._find_tailscale", return_value="tailscale"),
        patch("antimateri.tunnel.subprocess.run", return_value=ok_res),
        patch.object(tm, "_get_tailscale_dns_name", return_value="pc.tail123.ts.net"),
        patch("antimateri.tunnel._check_public_health", return_value=(True, "HTTP 200")),
    ):
        st_ok = tm.start(mode="tailscale", verify_public=True)
    assert st_ok.active is True
    assert "verified" in st_ok.message

    with (
        patch("antimateri.tunnel.TunnelManager._find_tailscale", return_value="tailscale"),
        patch("antimateri.tunnel.subprocess.run", return_value=ok_res),
        patch.object(tm, "_get_tailscale_dns_name", return_value="pc.tail123.ts.net"),
        patch("antimateri.tunnel._check_public_health", return_value=(False, "timed out")),
    ):
        st_warn = tm.start(mode="tailscale", verify_public=True)
    assert st_warn.active is True
    assert "timed out" in st_warn.message.lower()


async def test_admin_tunnel_start_persists_hostnames_and_masks_tokens(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    tm = TunnelManager(base_dir=tmp_path)
    app = create_admin_app(ctx, "secret-admin", tm, tmp_path)
    headers = {"X-Admin-Token": "secret-admin"}

    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_proc.stdout = io.StringIO("INF Registered tunnel connection\n")

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            patch.object(tm, "_resolve_cloudflared", return_value="cloudflared"),
            patch("antimateri.tunnel.subprocess.Popen", return_value=fake_proc),
        ):
            r = await client.post(
                "/api/tunnel/start",
                headers=headers,
                json={
                    "mode": "cloudflare_named",
                    "cloudflare_hostname": "win.example.com",
                    "cloudflare_token": "cf_tok_secret",
                },
            )
        assert r.status_code == 200
        assert r.json()["mcp_url"] == "https://win.example.com/mcp"

        r_cfg = await client.get("/api/config", headers=headers)
        assert r_cfg.status_code == 200
        tunnel_cfg = r_cfg.json()["tunnel"]
        assert tunnel_cfg["cloudflare_hostname"] == "win.example.com"
        assert tunnel_cfg["cloudflare_token"] == ""
        assert tunnel_cfg["has_cloudflare_token"] is True
