"""Security guardrails: PathGuard, CommandGuard, ApprovalQueue, and AuditLogger."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from antimateri.config import AppConfig


class SecurityError(PermissionError):
    """Raised when a security guardrail blocks an operation."""


class PathGuard:
    """Validates filesystem paths against access_scope and allowed_paths."""

    def __init__(self, access_scope: str, allowed_paths: list[str]) -> None:
        self.access_scope = access_scope
        self.allowed_roots = [
            os.path.realpath(os.path.expanduser(p)) for p in allowed_paths if p.strip()
        ]

    @classmethod
    def from_config(cls, cfg: AppConfig) -> PathGuard:
        return cls(cfg.access_scope, cfg.allowed_paths)

    def resolve(self, raw_path: str, write: bool = False) -> Path:
        """Resolve a path with symlink protection and verify access rules."""
        if write and self.access_scope == "read_only":
            raise SecurityError("Operation blocked: access_scope is set to 'read_only'.")

        expanded = os.path.expanduser(raw_path)
        resolved = os.path.realpath(expanded)

        if self.access_scope == "full":
            return Path(resolved)

        if not self.allowed_roots:
            raise SecurityError("No allowed_paths configured for restricted access_scope.")

        for root in self.allowed_roots:
            try:
                if os.path.commonpath([resolved, root]) == root:
                    return Path(resolved)
            except ValueError:
                continue

        raise SecurityError(
            f"Path '{raw_path}' (resolved: '{resolved}') is outside allowed_paths. Allowed roots: {self.allowed_roots}"
        )


class CommandGuard:
    """Blocks obviously destructive or dangerous shell command patterns."""

    BLOCKED_PATTERNS: list[tuple[re.Pattern[str], str]] = [
        (re.compile(r"(?:^|\s)rm\s+-[a-zA-Z]*[rR][a-zA-Z]*[fF][a-zA-Z]*\s+/(?:\s|$|\*)"), "rm -rf /"),
        (re.compile(r"(?:^|\s)rm\s+-[a-zA-Z]*[fF][a-zA-Z]*[rR][a-zA-Z]*\s+/(?:\s|$|\*)"), "rm -fr /"),
        (re.compile(r"(?:^|\s)sudo\s+rm\s+-[a-zA-Z]*[rR]"), "sudo rm -r"),
        (re.compile(r"(?:^|\s)mkfs(?:\.[a-z0-9]+)?\b"), "mkfs filesystem format"),
        (re.compile(r"(?:^|\s)dd\s+if="), "raw disk dd write"),
        (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"), "fork bomb"),
        (re.compile(r"(?:^|\s)(?:sudo\s+)?(?:shutdown|reboot|halt|poweroff)\b"), "system power control"),
        (re.compile(r"(?:^|\s)diskutil\s+erase(?:Disk|Volume)\b", re.IGNORECASE), "diskutil erase"),
        (re.compile(r">\s*/dev/sd[a-z]\b|>\s*/dev/disk[0-9]+"), "raw block device overwrite"),
    ]

    @classmethod
    def check(cls, command: str) -> None:
        normalized = command.strip()
        if not normalized:
            raise SecurityError("Empty command is not allowed.")
        for pattern, label in cls.BLOCKED_PATTERNS:
            if pattern.search(normalized):
                raise SecurityError(f"Command blocked by CommandGuard ({label}).")


@dataclass
class PendingApproval:
    id: str
    tool: str
    args: dict[str, Any]
    created_at: str
    future: asyncio.Future[bool] = field(repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "tool": self.tool,
            "args": self.args,
            "created_at": self.created_at,
        }


class ApprovalQueue:
    """Human-in-the-loop approval queue for tools with 'ask' policy."""

    def __init__(self, timeout_seconds: int = 120) -> None:
        self.timeout_seconds = timeout_seconds
        self._pending: dict[str, PendingApproval] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _sanitize_args(args: dict[str, Any]) -> dict[str, Any]:
        sanitized: dict[str, Any] = {}
        for k, v in args.items():
            s = str(v)
            sanitized[k] = s if len(s) <= 300 else s[:297] + "..."
        return sanitized

    async def request_approval(self, tool: str, args: dict[str, Any]) -> bool:
        """Create a pending approval request and await user decision or timeout."""
        loop = asyncio.get_running_loop()
        future: asyncio.Future[bool] = loop.create_future()
        req_id = uuid.uuid4().hex[:12]
        item = PendingApproval(
            id=req_id,
            tool=tool,
            args=self._sanitize_args(args),
            created_at=datetime.now(timezone.utc).isoformat(),
            future=future,
        )
        with self._lock:
            self._pending[req_id] = item

        try:
            return await asyncio.wait_for(future, timeout=self.timeout_seconds)
        except asyncio.TimeoutError:
            return False
        finally:
            with self._lock:
                self._pending.pop(req_id, None)

    def list_pending(self) -> list[dict[str, Any]]:
        with self._lock:
            return [item.to_dict() for item in self._pending.values()]

    def resolve(self, request_id: str, approved: bool) -> bool:
        """Resolve a pending approval request. Returns True if found and resolved."""
        with self._lock:
            item = self._pending.get(request_id)
        if item is None:
            return False
        if not item.future.done():
            loop = item.future.get_loop()
            loop.call_soon_threadsafe(item.future.set_result, approved)
        return True


AuditDecision = Literal["allow", "approved", "denied", "blocked"]


def estimate_tokens(value: Any) -> int:
    """Estimate token count (~4 chars/token) for JSON-serializable tool inputs/outputs."""
    if value is None:
        return 0
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, default=str)
        except Exception:
            text = str(value)
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


class AuditLogger:
    """Thread-safe in-memory ring buffer + append-only JSONL audit logger."""

    def __init__(self, log_file: Path | None = None, max_entries: int = 500) -> None:
        self.log_file = log_file
        self._entries: deque[dict[str, Any]] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self._total_calls = 0
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._by_tool: dict[str, dict[str, int]] = {}
        if self.log_file is not None:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)

    def record(
        self,
        tool: str,
        args: dict[str, Any],
        decision: AuditDecision,
        duration_ms: float,
        status: str,
        error: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> dict[str, Any]:
        in_tok = max(0, int(input_tokens))
        out_tok = max(0, int(output_tokens))
        entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool,
            "args": ApprovalQueue._sanitize_args(args),
            "decision": decision,
            "duration_ms": round(duration_ms, 2),
            "status": status,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
        }
        if error:
            entry["error"] = error[:300]

        with self._lock:
            self._entries.append(entry)
            self._total_calls += 1
            self._total_input_tokens += in_tok
            self._total_output_tokens += out_tok
            bucket = self._by_tool.setdefault(
                tool, {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
            )
            bucket["calls"] += 1
            bucket["input_tokens"] += in_tok
            bucket["output_tokens"] += out_tok
            bucket["total_tokens"] += in_tok + out_tok
            if self.log_file is not None:
                with self.log_file.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry) + "\n")
        return entry

    def token_summary(self) -> dict[str, Any]:
        with self._lock:
            by_tool = [
                {"tool": name, **stats}
                for name, stats in sorted(
                    self._by_tool.items(),
                    key=lambda kv: kv[1]["total_tokens"],
                    reverse=True,
                )
            ]
            return {
                "total_calls": self._total_calls,
                "total_input_tokens": self._total_input_tokens,
                "total_output_tokens": self._total_output_tokens,
                "total_tokens": self._total_input_tokens + self._total_output_tokens,
                "by_tool": by_tool,
            }

    def recent(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._entries)
        if limit <= 0:
            return []
        return list(reversed(items[-limit:]))
