"""Shell execution MCP tool guarded by PathGuard and CommandGuard."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from antimateri import platform_mac
from antimateri.security import CommandGuard, SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails


def _resolve_default_cwd(ctx: RuntimeContext) -> Path:
    for raw in ctx.config.allowed_paths:
        if Path(raw).expanduser().is_dir():
            return ctx.path_guard().resolve(raw, write=False)
    if ctx.config.access_scope == "full":
        return ctx.path_guard().resolve(str(ctx.base_dir), write=False)
    if Path("~").expanduser().is_dir():
        try:
            return ctx.path_guard().resolve("~", write=False)
        except SecurityError:
            pass
    fallback = ctx.config.allowed_paths[0] if ctx.config.allowed_paths else str(ctx.base_dir)
    return ctx.path_guard().resolve(fallback, write=False)

MAX_OUTPUT_BYTES = 32 * 1024


def _truncate(data: bytes) -> str:
    if len(data) <= MAX_OUTPUT_BYTES:
        return data.decode("utf-8", errors="replace")
    prefix = data[:MAX_OUTPUT_BYTES].decode("utf-8", errors="replace")
    return prefix + f"\n...[truncated {len(data) - MAX_OUTPUT_BYTES} bytes]"


async def run_shell_impl(
    ctx: RuntimeContext, command: str, cwd: str | None = None, timeout: int = 30
) -> dict[str, Any]:
    if ctx.config.access_scope == "read_only":
        raise SecurityError("Shell execution blocked when access_scope is 'read_only'.")

    CommandGuard.check(command)

    if cwd:
        work_dir = ctx.path_guard().resolve(cwd, write=False)
    else:
        work_dir = _resolve_default_cwd(ctx)

    shell_cmd = platform_mac.get_shell_command(command)
    proc = await asyncio.create_subprocess_exec(
        *shell_cmd,
        cwd=str(work_dir),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        **platform_mac.subprocess_kwargs(),
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=max(1, timeout))
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f"Command timed out after {timeout}s.")

    return {
        "exit_code": proc.returncode,
        "cwd": str(work_dir),
        "stdout": _truncate(stdout_b),
        "stderr": _truncate(stderr_b),
    }


def register_shell_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def run_shell(
        command: str, cwd: str | None = None, timeout: int = 30
    ) -> dict[str, Any]:
        """Run a native shell command (PowerShell/zsh/bash) inside an allowed directory (omit cwd to use the default allowed workspace)."""
        return await execute_with_guardrails(
            ctx,
            "run_shell",
            {"command": command, "cwd": cwd or "", "timeout": timeout},
            lambda: run_shell_impl(ctx, command, cwd, timeout),
        )
