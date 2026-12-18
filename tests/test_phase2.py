"""Phase 2 tests: context tools, GUI tools, scheduler, bridges, and tunnel API."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from antimateri.admin import create_admin_app
from antimateri.bridge import BridgeConfig, BridgeManager
from antimateri.config import AppConfig
from antimateri.scheduler import TaskScheduler
from antimateri.security import ApprovalQueue, AuditLogger, SecurityError
from antimateri.server import build_mcp_server
from antimateri.tools import RuntimeContext
from antimateri.tools.context_tools import (
    read_memory_impl,
    read_rules_impl,
    update_memory_impl,
    update_rules_impl,
)
from antimateri.tunnel import TunnelManager


def _make_ctx(root: Path, scope: str = "project_folders") -> RuntimeContext:
    cfg = AppConfig(
        access_scope=scope,  # type: ignore[arg-type]
        allowed_paths=[str(root)],
    )
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(),
        audit_logger=AuditLogger(log_file=root / "logs" / "audit.jsonl"),
        base_dir=root,
    )


def test_context_tools_and_read_only(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    assert "Antimateri Memory" in read_memory_impl(ctx)
    assert "Agent Rules" in read_rules_impl(ctx)

    update_memory_impl(ctx, "Note A", append=True)
    assert "Note A" in read_memory_impl(ctx)

    update_rules_impl(ctx, "# Custom Rules\n- Be concise\n")
    assert "Custom Rules" in read_rules_impl(ctx)

    ro_ctx = _make_ctx(tmp_path, scope="read_only")
    with pytest.raises(SecurityError):
        update_memory_impl(ro_ctx, "nope")


def test_scheduler_and_bridge_managers(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    scheduler = TaskScheduler(ctx, tmp_path)

    with pytest.raises(SecurityError):
        scheduler.add_task("bad", "rm -rf /", interval_seconds=60)

    task = scheduler.add_task("check", "echo ok", interval_seconds=60, cwd=str(tmp_path))
    assert len(scheduler.list_tasks()) == 1
    toggled = scheduler.toggle_task(task.id, False)
    assert toggled is not None and toggled.enabled is False
    assert scheduler.delete_task(task.id) is True

    bm = BridgeManager(tmp_path)
    bm.upsert_bridge(BridgeConfig(name="fs", transport="stdio", command="npx", args=["-y", "srv"]))
    assert len(bm.list_bridges()) == 1
    assert bm.delete_bridge("fs") is True


def test_admin_phase2_endpoints(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    tunnel = TunnelManager(base_dir=tmp_path, mcp_port=ctx.config.mcp_port)
    app = create_admin_app(
        ctx,
        admin_token="adm-tok",
        tunnel_manager=tunnel,
        base_dir=tmp_path,
        secret_token="sec-tok-123",
    )
    client = TestClient(app)
    headers = {"X-Admin-Token": "adm-tok"}

    sec_resp = client.get("/api/secret-token", headers=headers)
    assert sec_resp.status_code == 200
    assert sec_resp.json()["secret_token"] == "sec-tok-123"

    # Context endpoints
    c_get = client.get("/api/context", headers=headers)
    assert c_get.status_code == 200
    c_put = client.put(
        "/api/context",
        headers=headers,
        json={"memory": "Updated mem", "rules": "Updated rules"},
    )
    assert c_put.status_code == 200
    assert c_put.json()["memory"] == "Updated mem"

    # Schedules endpoints
    s_post = client.post(
        "/api/schedules",
        headers=headers,
        json={"name": "hello", "command": "echo hi", "interval_seconds": 30},
    )
    assert s_post.status_code == 200
    tid = s_post.json()["id"]
    assert len(client.get("/api/schedules", headers=headers).json()["tasks"]) == 1
    assert client.patch(f"/api/schedules/{tid}", headers=headers, json={"enabled": False}).status_code == 200
    assert client.delete(f"/api/schedules/{tid}", headers=headers).status_code == 200

    # Bridges endpoints
    b_post = client.post(
        "/api/bridges",
        headers=headers,
        json={"name": "remote", "transport": "http", "url": "https://example.com/mcp"},
    )
    assert b_post.status_code == 200
    assert len(client.get("/api/bridges", headers=headers).json()["bridges"]) == 1
    assert client.delete("/api/bridges/remote", headers=headers).status_code == 200

    # Tunnel switch endpoint
    t_post = client.post("/api/tunnel/start", headers=headers, json={"mode": "none"})
    assert t_post.status_code == 200
    assert t_post.json()["tunnel"]["mode"] == "none"


@pytest.mark.asyncio
async def test_mcp_server_registers_phase2_tools(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    server = build_mcp_server(ctx)
    tools = await server.list_tools()
    names = {t.name for t in tools}
    for expected in {
        "read_memory",
        "update_memory",
        "read_rules",
        "update_rules",
        "list_windows",
        "focus_app",
        "capture_screen",
    }:
        assert expected in names
