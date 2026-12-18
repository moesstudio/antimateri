"""Admin Dashboard API and MCP auth middleware tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from antimateri.admin import create_admin_app
from antimateri.auth import AuthManager
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger
from antimateri.server import create_mcp_app
from antimateri.tools import RuntimeContext
from antimateri.tunnel import TunnelManager


def test_admin_api_auth_config_and_logs(tmp_path: Path) -> None:
    cfg = AppConfig(allowed_paths=[str(tmp_path)])
    ctx = RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(),
        audit_logger=AuditLogger(log_file=tmp_path / "logs" / "audit.jsonl"),
    )
    ctx.audit_logger.record("list_dir", {"path": str(tmp_path)}, "allow", 2.1, "ok")

    tunnel = TunnelManager(base_dir=tmp_path, mcp_port=cfg.mcp_port)
    app = create_admin_app(ctx, admin_token="adm-secret", tunnel_manager=tunnel, base_dir=tmp_path)
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/status").status_code == 401

    headers = {"X-Admin-Token": "adm-secret"}
    st = client.get("/api/status", headers=headers)
    assert st.status_code == 200
    assert st.json()["access_scope"] == "project_folders"

    upd = client.put(
        "/api/config",
        headers=headers,
        json={"access_scope": "read_only", "tool_policies": {"run_shell": "deny"}},
    )
    assert upd.status_code == 200
    assert upd.json()["access_scope"] == "read_only"
    assert upd.json()["tool_policies"]["run_shell"] == "deny"

    logs = client.get("/api/logs", headers=headers)
    assert logs.status_code == 200
    assert len(logs.json()["logs"]) == 1

    assert client.post("/api/approvals/nonexistent/approve", headers=headers).status_code == 404


def test_mcp_app_requires_auth_and_exposes_oauth_discovery(tmp_path: Path) -> None:
    cfg = AppConfig(allowed_paths=[str(tmp_path)])
    ctx = RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(),
        audit_logger=AuditLogger(),
    )
    auth_mgr = AuthManager(secret_token="mcp-secret")
    app = create_mcp_app(ctx, auth_mgr)

    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/.well-known/oauth-authorization-server").status_code == 200
        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        assert unauth.status_code == 401
