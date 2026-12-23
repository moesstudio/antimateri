"""Phase 4 tests: MCP token usage monitor and permanent SKILL.md system."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from antimateri.admin import create_admin_app
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger, SecurityError, estimate_tokens
from antimateri.server import build_mcp_server
from antimateri.tools import RuntimeContext, execute_with_guardrails
from antimateri.tools.skills import SkillManager
from antimateri.tunnel import TunnelManager


def _make_ctx(root: Path, include_global: bool = False) -> RuntimeContext:
    cfg = AppConfig(
        access_scope="project_folders",
        allowed_paths=[str(root)],
        include_global_skills=include_global,
    )
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(),
        audit_logger=AuditLogger(log_file=root / "logs" / "audit.jsonl"),
        base_dir=root,
    )


@pytest.mark.asyncio
async def test_token_estimation_and_summary(tmp_path: Path) -> None:
    assert estimate_tokens(None) == 0
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcdefgh") == 2

    ctx = _make_ctx(tmp_path)
    await execute_with_guardrails(ctx, "read_file", {"path": "a.txt"}, lambda: "hello " * 20)
    summary = ctx.audit_logger.token_summary()
    assert summary["total_calls"] == 1
    assert summary["total_input_tokens"] > 0
    assert summary["total_output_tokens"] >= 20
    assert summary["total_tokens"] == (
        summary["total_input_tokens"] + summary["total_output_tokens"]
    )
    assert summary["by_tool"][0]["tool"] == "read_file"


def test_skill_manager_local_and_global(tmp_path: Path) -> None:
    global_dir = tmp_path / "global_skills"
    (global_dir / "global-one").mkdir(parents=True)
    (global_dir / "global-one" / "SKILL.md").write_text(
        "---\nname: global-one\ndescription: Global skill\n---\n\n# Global\n",
        encoding="utf-8",
    )

    mgr = SkillManager(base_dir=tmp_path, include_global=True, global_dir=global_dir)
    with pytest.raises(SecurityError):
        mgr.validate_slug("../escape")

    saved = mgr.save_skill(
        "my-skill",
        "---\nname: my-skill\ndescription: Local skill\n---\n\n# Steps\n1. Run check.\n",
    )
    assert saved["slug"] == "my-skill"
    assert saved["source"] == "local"

    listed = mgr.list_skills()
    slugs = {s["slug"]: s["source"] for s in listed}
    assert slugs == {"my-skill": "local", "global-one": "global"}

    read_back = mgr.read_skill("my-skill")
    assert "Run check." in read_back["content"]

    assert mgr.delete_skill("my-skill") is True
    assert mgr.delete_skill("global-one") is False


def test_admin_tokens_and_skills_endpoints(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path, include_global=False)
    ctx.audit_logger.record(
        "system_info", {}, "allow", 3.0, "ok", input_tokens=2, output_tokens=50
    )
    tunnel = TunnelManager(base_dir=tmp_path, mcp_port=ctx.config.mcp_port)
    app = create_admin_app(ctx, admin_token="adm", tunnel_manager=tunnel, base_dir=tmp_path)
    client = TestClient(app)
    headers = {"X-Admin-Token": "adm"}

    tok_res = client.get("/api/tokens", headers=headers)
    assert tok_res.status_code == 200
    assert tok_res.json()["total_tokens"] == 52

    save_res = client.post(
        "/api/skills",
        headers=headers,
        json={"name": "code-review", "content": "---\ndescription: Review\n---\nCheck diff.\n"},
    )
    assert save_res.status_code == 200

    list_res = client.get("/api/skills", headers=headers)
    assert list_res.status_code == 200
    assert [s["slug"] for s in list_res.json()["skills"]] == ["code-review"]

    get_res = client.get("/api/skills/code-review", headers=headers)
    assert get_res.status_code == 200
    assert "Check diff." in get_res.json()["content"]

    del_res = client.delete("/api/skills/code-review", headers=headers)
    assert del_res.status_code == 200


@pytest.mark.asyncio
async def test_mcp_server_registers_all_42_tools(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    server = build_mcp_server(ctx)
    tools = await server.list_tools()
    names = {t.name for t in tools}
    assert len(names) == 42
    for expected in {
        "list_skills",
        "read_skill",
        "save_skill",
        "delete_skill",
        "read_project_memory",
        "save_project_memory",
        "browser_connect_cdp",
        "browser_press_key",
        "browser_wait",
        "browser_tabs",
        "browser_scroll",
    }:
        assert expected in names
