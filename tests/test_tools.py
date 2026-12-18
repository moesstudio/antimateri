"""Tests for file, shell, git, and macOS system tools."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from antimateri import platform_mac
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger, SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails
from antimateri.tools.files import (
    edit_file_impl,
    list_dir_impl,
    read_file_impl,
    search_files_impl,
    write_file_impl,
)
from antimateri.tools.git_tools import git_branch_impl, git_commit_impl, git_log_impl, git_status_impl
from antimateri.tools.shell import run_shell_impl


def make_ctx(root: Path, scope: str = "project_folders") -> RuntimeContext:
    cfg = AppConfig(
        access_scope=scope,  # type: ignore[arg-type]
        allowed_paths=[str(root)],
    )
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=2),
        audit_logger=AuditLogger(),
    )


def test_file_tools_lifecycle(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path)
    target = tmp_path / "notes" / "hello.txt"

    write_file_impl(ctx, str(target), "line 1\nline 2\n")
    assert "line 1" in read_file_impl(ctx, str(target))

    edit_file_impl(ctx, str(target), "line 2", "line two")
    assert "line two" in read_file_impl(ctx, str(target))

    entries = list_dir_impl(ctx, str(tmp_path / "notes"))
    assert len(entries) == 1 and entries[0]["name"] == "hello.txt"

    matches = search_files_impl(ctx, str(tmp_path), "*.txt")
    assert str(target.resolve()) in matches


@pytest.mark.asyncio
async def test_shell_tool_executes_and_respects_read_only(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path)
    res = await run_shell_impl(ctx, "echo hello_antimateri", cwd=str(tmp_path))
    assert res["exit_code"] == 0
    assert "hello_antimateri" in res["stdout"]

    ro_ctx = make_ctx(tmp_path, scope="read_only")
    with pytest.raises(SecurityError):
        await run_shell_impl(ro_ctx, "echo nope", cwd=str(tmp_path))


def test_git_tools_on_temp_repo(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)

    ctx = make_ctx(tmp_path)
    f = repo / "README.md"
    f.write_text("# Test\n", encoding="utf-8")

    assert "README.md" in git_status_impl(ctx, str(repo))
    git_commit_impl(ctx, str(repo), "Initial commit", add_all=True)
    assert "Initial commit" in git_log_impl(ctx, str(repo), limit=5)
    assert git_branch_impl(ctx, str(repo)).strip() != ""


@pytest.mark.asyncio
async def test_policy_deny_blocks_tool(tmp_path: Path) -> None:
    ctx = make_ctx(tmp_path)
    ctx.config.tool_policies["read_file"] = "deny"
    with pytest.raises(SecurityError):
        await execute_with_guardrails(
            ctx, "read_file", {"path": str(tmp_path / "x.txt")}, lambda: "never"
        )


def test_system_info_returns_host_metadata() -> None:
    info = platform_mac.get_system_info()
    assert "os" in info
    assert "hostname" in info
    assert "architecture" in info
