"""Long-running background task MCP tools with per-task log files."""

from __future__ import annotations

import subprocess
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from antimateri import platform_mac
from antimateri.security import CommandGuard, SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails


@dataclass
class BackgroundTaskRecord:
    id: str
    command: str
    cwd: str
    log_path: Path
    started_at: str
    proc: subprocess.Popen[str]
    log_handle: Any

    def status(self) -> str:
        code = self.proc.poll()
        if code is None:
            return "running"
        return f"exited ({code})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "command": self.command,
            "cwd": self.cwd,
            "log_path": str(self.log_path),
            "started_at": self.started_at,
            "status": self.status(),
            "pid": self.proc.pid,
        }


class BackgroundTaskManager:
    """Manages detached/long-running shell processes inside allowed paths."""

    def __init__(self, ctx: RuntimeContext) -> None:
        self.ctx = ctx
        self._tasks: dict[str, BackgroundTaskRecord] = {}

    def start_task(self, command: str, cwd: str | None = None) -> dict[str, Any]:
        if self.ctx.config.access_scope == "read_only":
            raise SecurityError("start_task blocked when access_scope is 'read_only'.")
        CommandGuard.check(command)

        if cwd:
            work_dir = self.ctx.path_guard().resolve(cwd, write=False)
        else:
            work_dir = None
            for raw in self.ctx.config.allowed_paths:
                if Path(raw).expanduser().is_dir():
                    work_dir = self.ctx.path_guard().resolve(raw, write=False)
                    break
            if work_dir is None:
                if self.ctx.config.access_scope == "full":
                    work_dir = self.ctx.path_guard().resolve(str(self.ctx.base_dir), write=False)
                elif Path("~").expanduser().is_dir():
                    try:
                        work_dir = self.ctx.path_guard().resolve("~", write=False)
                    except SecurityError:
                        work_dir = None
            if work_dir is None:
                fallback = (
                    self.ctx.config.allowed_paths[0]
                    if self.ctx.config.allowed_paths
                    else str(self.ctx.base_dir)
                )
                work_dir = self.ctx.path_guard().resolve(fallback, write=False)

        task_id = f"bg_{uuid.uuid4().hex[:8]}"
        log_dir = self.ctx.base_dir / "logs" / "tasks"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"{task_id}.log"
        fh = log_path.open("a", encoding="utf-8")

        proc = subprocess.Popen(
            platform_mac.get_shell_command(command),
            cwd=str(work_dir),
            stdout=fh,
            stderr=subprocess.STDOUT,
            text=True,
            **platform_mac.subprocess_kwargs(),
        )
        rec = BackgroundTaskRecord(
            id=task_id,
            command=command,
            cwd=str(work_dir),
            log_path=log_path,
            started_at=datetime.now(timezone.utc).isoformat(),
            proc=proc,
            log_handle=fh,
        )
        self._tasks[task_id] = rec
        return rec.to_dict()

    def list_tasks(self) -> list[dict[str, Any]]:
        return [rec.to_dict() for rec in self._tasks.values()]

    def read_task_log(self, task_id: str, tail_lines: int = 80) -> dict[str, Any]:
        rec = self._tasks.get(task_id)
        if rec is None:
            raise KeyError(f"Unknown task_id: '{task_id}'")
        rec.log_handle.flush()
        lines = rec.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        limit = max(1, min(tail_lines, 500))
        return {
            "id": rec.id,
            "status": rec.status(),
            "output": "\n".join(lines[-limit:]),
        }

    def stop_task(self, task_id: str) -> dict[str, Any]:
        rec = self._tasks.get(task_id)
        if rec is None:
            raise KeyError(f"Unknown task_id: '{task_id}'")
        if rec.proc.poll() is None:
            rec.proc.terminate()
            try:
                rec.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                rec.proc.kill()
                rec.proc.wait(timeout=5)
        try:
            rec.log_handle.close()
        except Exception:
            pass
        return rec.to_dict()


def register_task_tools(mcp_server: Any, ctx: RuntimeContext) -> BackgroundTaskManager:
    manager = BackgroundTaskManager(ctx)

    @mcp_server.tool()
    async def start_task(command: str, cwd: str | None = None) -> dict[str, Any]:
        """Start a long-running background shell command and return its task_id."""
        return await execute_with_guardrails(
            ctx,
            "start_task",
            {"command": command, "cwd": cwd or ""},
            lambda: manager.start_task(command, cwd=cwd),
        )

    @mcp_server.tool()
    async def list_tasks() -> list[dict[str, Any]]:
        """List all background tasks started in this session and their status."""
        return await execute_with_guardrails(ctx, "list_tasks", {}, manager.list_tasks)

    @mcp_server.tool()
    async def read_task_log(task_id: str, tail_lines: int = 80) -> dict[str, Any]:
        """Read the latest output lines from a background task log."""
        return await execute_with_guardrails(
            ctx,
            "read_task_log",
            {"task_id": task_id, "tail_lines": tail_lines},
            lambda: manager.read_task_log(task_id, tail_lines=tail_lines),
        )

    @mcp_server.tool()
    async def stop_task(task_id: str) -> dict[str, Any]:
        """Terminate a running background task by task_id."""
        return await execute_with_guardrails(
            ctx,
            "stop_task",
            {"task_id": task_id},
            lambda: manager.stop_task(task_id),
        )

    return manager
