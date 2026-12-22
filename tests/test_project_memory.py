"""Tests for portable per-project memory (.antimateri/MEMORY.md)."""

from __future__ import annotations

from pathlib import Path

import pytest

from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger, SecurityError
from antimateri.server import build_mcp_server
from antimateri.tools import RuntimeContext
from antimateri.tools.context_tools import read_project_memory_impl, save_project_memory_impl


def _make_ctx(allowed: Path, access_scope: str = "project_folders") -> RuntimeContext:
    cfg = AppConfig(allowed_paths=[str(allowed)], access_scope=access_scope)
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=allowed / "logs" / "audit.jsonl"),
        base_dir=allowed,
    )


def test_read_project_memory_missing(tmp_path: Path) -> None:
    repo = tmp_path / "my-repo"
    repo.mkdir()
    ctx = _make_ctx(tmp_path)
    res = read_project_memory_impl(ctx, str(repo))
    assert res["exists"] is False
    assert res["content"] == ""
    assert res["estimated_tokens"] == 0


def test_save_and_read_project_memory_and_append(tmp_path: Path) -> None:
    repo = tmp_path / "my-repo"
    repo.mkdir()
    ctx = _make_ctx(tmp_path)

    saved = save_project_memory_impl(
        ctx,
        project_path=str(repo),
        summary="Built auth and dashboard UI.",
        completed=["Added OAuth 2.1", "Added auto-updater"],
        next_steps=["Deploy v0.1.6"],
        key_files=["antimateri/updater.py"],
        notes="Keep secret tokens out of git.",
    )
    mem_file = repo / ".antimateri" / "MEMORY.md"
    assert mem_file.is_file()
    assert saved["estimated_tokens"] > 0

    read_res = read_project_memory_impl(ctx, str(repo))
    assert read_res["exists"] is True
    assert "Built auth and dashboard UI." in read_res["content"]
    assert "Added OAuth 2.1" in read_res["content"]
    assert "`antimateri/updater.py`" in read_res["content"]

    save_project_memory_impl(
        ctx,
        project_path=str(repo),
        summary="Moved repo to drive D:",
        append=True,
    )
    updated = read_project_memory_impl(ctx, str(repo))
    assert "Built auth and dashboard UI." in updated["content"]
    assert "Moved repo to drive D:" in updated["content"]
    assert "Checkpoint —" in updated["content"]


def test_save_project_memory_respects_guardrails(tmp_path: Path) -> None:
    repo = tmp_path / "allowed"
    repo.mkdir()
    ro_ctx = _make_ctx(repo, access_scope="read_only")
    with pytest.raises(SecurityError):
        save_project_memory_impl(ro_ctx, str(repo), summary="should block")

    outside = tmp_path / "outside"
    outside.mkdir()
    pf_ctx = _make_ctx(repo, access_scope="project_folders")
    with pytest.raises(SecurityError):
        save_project_memory_impl(pf_ctx, str(outside), summary="should block")


async def test_project_memory_tools_registered(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    server = build_mcp_server(ctx)
    names = {t.name for t in await server.list_tools()}
    assert "read_project_memory" in names
    assert "save_project_memory" in names
