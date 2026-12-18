"""Git MCP tools guarded by PathGuard."""

from __future__ import annotations

import subprocess
from typing import Any

from antimateri.tools import RuntimeContext, execute_with_guardrails


def _run_git(ctx: RuntimeContext, repo_path: str, args: list[str], write: bool = False) -> str:
    resolved = ctx.path_guard().resolve(repo_path, write=write)
    res = subprocess.run(
        ["git", "-C", str(resolved), *args],
        text=True,
        capture_output=True,
        timeout=20,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip() or f"git {args[0]} failed")
    return res.stdout


def git_status_impl(ctx: RuntimeContext, repo_path: str) -> str:
    return _run_git(ctx, repo_path, ["status", "--short", "--branch"], write=False)


def git_diff_impl(ctx: RuntimeContext, repo_path: str, staged: bool = False) -> str:
    args = ["diff", "--staged"] if staged else ["diff"]
    return _run_git(ctx, repo_path, args, write=False)


def git_log_impl(ctx: RuntimeContext, repo_path: str, limit: int = 10) -> str:
    return _run_git(
        ctx, repo_path, ["log", f"-n{max(1, min(limit, 50))}", "--oneline"], write=False
    )


def git_branch_impl(ctx: RuntimeContext, repo_path: str) -> str:
    return _run_git(ctx, repo_path, ["branch", "--list", "-vv"], write=False)


def git_commit_impl(
    ctx: RuntimeContext, repo_path: str, message: str, add_all: bool = False
) -> str:
    if not message.strip():
        raise ValueError("Commit message cannot be empty.")
    if add_all:
        _run_git(ctx, repo_path, ["add", "-A"], write=True)
    return _run_git(ctx, repo_path, ["commit", "-m", message], write=True)


def register_git_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def git_status(repo_path: str) -> str:
        """Show short git status and current branch."""
        return await execute_with_guardrails(
            ctx, "git_status", {"repo_path": repo_path}, lambda: git_status_impl(ctx, repo_path)
        )

    @mcp_server.tool()
    async def git_diff(repo_path: str, staged: bool = False) -> str:
        """Show git diff (working tree or staged)."""
        return await execute_with_guardrails(
            ctx,
            "git_diff",
            {"repo_path": repo_path, "staged": staged},
            lambda: git_diff_impl(ctx, repo_path, staged),
        )

    @mcp_server.tool()
    async def git_log(repo_path: str, limit: int = 10) -> str:
        """Show recent git commits."""
        return await execute_with_guardrails(
            ctx,
            "git_log",
            {"repo_path": repo_path, "limit": limit},
            lambda: git_log_impl(ctx, repo_path, limit),
        )

    @mcp_server.tool()
    async def git_branch(repo_path: str) -> str:
        """List local git branches."""
        return await execute_with_guardrails(
            ctx, "git_branch", {"repo_path": repo_path}, lambda: git_branch_impl(ctx, repo_path)
        )

    @mcp_server.tool()
    async def git_commit(repo_path: str, message: str, add_all: bool = False) -> str:
        """Create a git commit in repo_path."""
        return await execute_with_guardrails(
            ctx,
            "git_commit",
            {"repo_path": repo_path, "message": message, "add_all": add_all},
            lambda: git_commit_impl(ctx, repo_path, message, add_all),
        )
