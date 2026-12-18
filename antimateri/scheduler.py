"""Local scheduled task runner persisted to schedules.json."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from antimateri.security import CommandGuard, SecurityError
from antimateri.tools import RuntimeContext
from antimateri.tools.shell import run_shell_impl


class ScheduledTask(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str
    command: str
    cwd: str | None = None
    interval_seconds: int = Field(default=300, ge=10)
    enabled: bool = True
    last_run: str | None = None
    last_status: str = "never"
    last_run_epoch: float = 0.0


class TaskScheduler:
    """Persists and periodically executes local scheduled tasks safely."""

    def __init__(self, ctx: RuntimeContext, base_dir: Path) -> None:
        self.ctx = ctx
        self.base_dir = base_dir
        self.file_path = base_dir / "schedules.json"
        self._tasks: dict[str, ScheduledTask] = {}
        self._stop_event = asyncio.Event()
        self._load()

    def _load(self) -> None:
        if not self.file_path.exists():
            return
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw:
                    task = ScheduledTask.model_validate(item)
                    self._tasks[task.id] = task
        except Exception:
            self._tasks = {}

    def _save(self) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.file_path.with_suffix(".json.tmp")
        payload = [t.model_dump() for t in self._tasks.values()]
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.file_path)

    def list_tasks(self) -> list[dict[str, Any]]:
        return [t.model_dump() for t in self._tasks.values()]

    def add_task(
        self, name: str, command: str, interval_seconds: int = 300, cwd: str | None = None
    ) -> ScheduledTask:
        CommandGuard.check(command)
        if cwd:
            self.ctx.path_guard().resolve(cwd, write=False)
        task = ScheduledTask(
            name=name.strip() or "Unnamed Task",
            command=command.strip(),
            cwd=cwd.strip() if cwd else None,
            interval_seconds=max(10, interval_seconds),
        )
        self._tasks[task.id] = task
        self._save()
        return task

    def toggle_task(self, task_id: str, enabled: bool) -> ScheduledTask | None:
        task = self._tasks.get(task_id)
        if task is None:
            return None
        task.enabled = enabled
        self._save()
        return task

    def delete_task(self, task_id: str) -> bool:
        removed = self._tasks.pop(task_id, None)
        if removed is None:
            return False
        self._save()
        return True

    async def execute_task(self, task: ScheduledTask) -> None:
        start = time.perf_counter()
        task.last_run = datetime.now(timezone.utc).isoformat()
        task.last_run_epoch = time.time()
        try:
            res = await run_shell_impl(self.ctx, task.command, cwd=task.cwd, timeout=30)
            task.last_status = f"exit {res['exit_code']}"
            self.ctx.audit_logger.record(
                tool=f"schedule:{task.name}",
                args={"command": task.command, "cwd": task.cwd or ""},
                decision="allow",
                duration_ms=(time.perf_counter() - start) * 1000,
                status="ok" if res["exit_code"] == 0 else "nonzero_exit",
            )
        except SecurityError as exc:
            task.last_status = f"blocked: {exc}"
            self.ctx.audit_logger.record(
                tool=f"schedule:{task.name}",
                args={"command": task.command},
                decision="blocked",
                duration_ms=(time.perf_counter() - start) * 1000,
                status="security_error",
                error=str(exc),
            )
        except Exception as exc:
            task.last_status = f"error: {exc}"
            self.ctx.audit_logger.record(
                tool=f"schedule:{task.name}",
                args={"command": task.command},
                decision="allow",
                duration_ms=(time.perf_counter() - start) * 1000,
                status="error",
                error=str(exc),
            )
        finally:
            self._save()

    def stop(self) -> None:
        self._stop_event.set()

    async def run_loop(self) -> None:
        while not self._stop_event.is_set():
            now = time.time()
            due = [
                t
                for t in list(self._tasks.values())
                if t.enabled and (now - t.last_run_epoch) >= t.interval_seconds
            ]
            for task in due:
                if self._stop_event.is_set():
                    break
                await self.execute_task(task)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                pass
