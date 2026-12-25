"""Tests for MCP connector icons, OAuth branding, and IDE backend APIs (v0.2.0)."""

from __future__ import annotations

from pathlib import Path

from httpx import ASGITransport, AsyncClient

from antimateri.admin import create_admin_app
from antimateri.auth import AuthManager
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger
from antimateri.server import build_mcp_server, create_mcp_app
from antimateri.tools import RuntimeContext
from antimateri.tunnel import TunnelManager


def _make_ctx(allowed: Path, access_scope: str = "project_folders") -> RuntimeContext:
    cfg = AppConfig(allowed_paths=[str(allowed)], access_scope=access_scope)
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=allowed / "logs" / "audit.jsonl"),
        base_dir=allowed,
    )


def test_mcp_server_has_title_and_icons(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    server = build_mcp_server(ctx, issuer="https://mac.moestech.my.id")
    assert server.title == "Antimateri"
    srcs = [ic.src for ic in (server.icons or [])]
    assert "https://mac.moestech.my.id/icon.png" in srcs
    assert "https://moestech.my.id/assets/antimateri-icon.png" in srcs


async def test_mcp_app_serves_icons_and_oauth_logo(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    auth = AuthManager(secret_token="sec", issuer="https://mac.moestech.my.id")
    app = create_mcp_app(ctx, auth)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://mac.moestech.my.id") as client:
        r_png = await client.get("/icon.png")
        assert r_png.status_code == 200
        assert r_png.headers["content-type"].startswith("image/png")

        r_ico = await client.get("/favicon.ico")
        assert r_ico.status_code == 200

        r_root = await client.get("/")
        assert r_root.status_code == 200
        assert "/icon.png" in r_root.text
        assert "Antimateri" in r_root.text

        r_as = await client.get("/.well-known/oauth-authorization-server")
        assert r_as.status_code == 200
        assert r_as.json()["logo_uri"] == "https://mac.moestech.my.id/icon.png"

        r_pr = await client.get("/.well-known/oauth-protected-resource")
        assert r_pr.status_code == 200
        assert r_pr.json()["resource_name"] == "Antimateri"
        assert r_pr.json()["logo_uri"] == "https://mac.moestech.my.id/icon.png"


async def test_ide_endpoints_crud_and_guardrails(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "hello.py").write_text("print('hi')\n", encoding="utf-8")
    (repo / "node_modules").mkdir()
    mem_dir = repo / ".antimateri"
    mem_dir.mkdir()
    (mem_dir / "MEMORY.md").write_text("# Memory\nHello\n", encoding="utf-8")

    ctx = _make_ctx(repo)
    tm = TunnelManager(base_dir=tmp_path)
    app = create_admin_app(ctx, "secret-admin", tm, tmp_path)
    headers = {"X-Admin-Token": "secret-admin"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        # Public HTML shell
        r_html = await client.get("/ide")
        assert r_html.status_code == 200
        assert "Antimateri IDE" in r_html.text

        # Auth required
        assert (await client.get("/api/ide/roots")).status_code == 401

        r_roots = await client.get("/api/ide/roots", headers=headers)
        assert r_roots.status_code == 200
        assert r_roots.json()["roots"][0]["path"] == str(repo.resolve())

        r_tree = await client.get("/api/ide/tree", params={"path": str(repo)}, headers=headers)
        assert r_tree.status_code == 200
        names = {e["name"] for e in r_tree.json()["entries"]}
        assert "hello.py" in names
        assert "node_modules" not in names

        r_read = await client.get("/api/ide/file", params={"path": str(repo / "hello.py")}, headers=headers)
        assert r_read.status_code == 200
        assert r_read.json()["language"] == "python"
        assert "print('hi')" in r_read.json()["content"]

        r_write = await client.put(
            "/api/ide/file",
            headers=headers,
            json={"path": str(repo / "hello.py"), "content": "print('updated')\n"},
        )
        assert r_write.status_code == 200
        assert (repo / "hello.py").read_text(encoding="utf-8") == "print('updated')\n"

        r_create = await client.post(
            "/api/ide/file",
            headers=headers,
            json={"path": str(repo / "notes.md"), "is_dir": False},
        )
        assert r_create.status_code == 200
        assert (repo / "notes.md").is_file()

        r_mem = await client.get("/api/ide/memory", params={"path": str(repo)}, headers=headers)
        assert r_mem.status_code == 200
        assert r_mem.json()["exists"] is True

        r_git = await client.get("/api/ide/git", params={"path": str(repo)}, headers=headers)
        assert r_git.status_code == 200
        assert r_git.json()["is_repo"] is False

        # Outside allowed_paths must be blocked
        outside = tmp_path / "outside.txt"
        outside.write_text("secret", encoding="utf-8")
        r_block = await client.get("/api/ide/file", params={"path": str(outside)}, headers=headers)
        assert r_block.status_code == 403
