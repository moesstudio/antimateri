"""Phase 3 tests: Playwright browser tools, background tasks, and macOS autostart."""

from __future__ import annotations

import os
import plistlib
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from antimateri import platform_mac
from antimateri.admin import create_admin_app
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger, SecurityError
from antimateri.server import build_mcp_server
from antimateri.tools import RuntimeContext
from antimateri.tools.browser import validate_browser_url
from antimateri.tools.tasks import BackgroundTaskManager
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


def test_browser_url_validation() -> None:
    assert validate_browser_url("https://example.com") == "https://example.com"
    for blocked in (
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://127.0.0.1:8768",
        "http://localhost:8768",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1",
    ):
        with pytest.raises(SecurityError):
            validate_browser_url(blocked)


def test_background_task_manager_lifecycle(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    mgr = BackgroundTaskManager(ctx)

    with pytest.raises(SecurityError):
        mgr.start_task("rm -rf /", cwd=str(tmp_path))

    cmd = (
        "echo bg_hello; Start-Sleep -Seconds 2"
        if os.name == "nt"
        else "echo bg_hello && sleep 2"
    )
    started = mgr.start_task(cmd, cwd=str(tmp_path))
    tid = started["id"]
    assert len(mgr.list_tasks()) == 1

    log_data = {"output": ""}
    for _ in range(25):
        log_data = mgr.read_task_log(tid, tail_lines=20)
        if "bg_hello" in log_data["output"]:
            break
        time.sleep(0.2)
    assert "bg_hello" in log_data["output"]

    stopped = mgr.stop_task(tid)
    assert stopped["status"].startswith("exited")


def test_autostart_plist_creation_and_removal(tmp_path: Path) -> None:
    plist_file = tmp_path / "LaunchAgents" / "com.antimateri.agent.plist"
    assert platform_mac.get_autostart_status(plist_path=plist_file)["enabled"] is False

    res_on = platform_mac.set_autostart(
        enabled=True, base_dir=tmp_path, mode="cloudflare", plist_path=plist_file
    )
    assert res_on["enabled"] is True
    assert plist_file.exists()

    with plist_file.open("rb") as fh:
        parsed = plistlib.load(fh)
    assert parsed["Label"] == "com.antimateri.agent"
    assert parsed["RunAtLoad"] is True
    assert "--mode" in parsed["ProgramArguments"]

    res_off = platform_mac.set_autostart(
        enabled=False, base_dir=tmp_path, plist_path=plist_file
    )
    assert res_off["enabled"] is False
    assert not plist_file.exists()


def test_admin_autostart_endpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plist_file = tmp_path / "LaunchAgents" / "com.antimateri.agent.plist"
    monkeypatch.setattr(platform_mac, "LAUNCH_AGENT_PATH", plist_file)

    ctx = _make_ctx(tmp_path)
    tunnel = TunnelManager(base_dir=tmp_path, mcp_port=ctx.config.mcp_port)
    app = create_admin_app(ctx, admin_token="adm", tunnel_manager=tunnel, base_dir=tmp_path)
    client = TestClient(app)
    headers = {"X-Admin-Token": "adm"}

    g = client.get("/api/autostart", headers=headers)
    assert g.status_code == 200
    assert g.json()["enabled"] is False

    p = client.post("/api/autostart", headers=headers, json={"enabled": True})
    assert p.status_code == 200
    assert p.json()["enabled"] is True

    p2 = client.post("/api/autostart", headers=headers, json={"enabled": False})
    assert p2.status_code == 200
    assert p2.json()["enabled"] is False


@pytest.mark.asyncio
async def test_mcp_server_registers_all_31_tools(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    server = build_mcp_server(ctx)
    tools = await server.list_tools()
    names = {t.name for t in tools}
    assert len(names) >= 31
    for expected in {
        "browser_open",
        "browser_read_page",
        "browser_click",
        "browser_type",
        "browser_screenshot",
        "start_task",
        "list_tasks",
        "read_task_log",
        "stop_task",
    }:
        assert expected in names
