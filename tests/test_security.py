"""Security guardrail tests: PathGuard, CommandGuard, ApprovalQueue, AuditLogger."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from antimateri.security import ApprovalQueue, AuditLogger, CommandGuard, PathGuard, SecurityError


def test_path_guard_allows_inside_root(tmp_path: Path) -> None:
    allowed = tmp_path / "workspace"
    allowed.mkdir()
    target = allowed / "hello.txt"
    target.write_text("hi", encoding="utf-8")

    guard = PathGuard("project_folders", [str(allowed)])
    assert guard.resolve(str(target), write=True) == target.resolve()


def test_path_guard_blocks_traversal_and_symlink_escape(tmp_path: Path) -> None:
    allowed = tmp_path / "workspace"
    outside = tmp_path / "secret"
    allowed.mkdir()
    outside.mkdir()
    secret_file = outside / "key.txt"
    secret_file.write_text("secret", encoding="utf-8")

    guard = PathGuard("project_folders", [str(allowed)])

    with pytest.raises(SecurityError):
        guard.resolve(str(allowed / ".." / "secret" / "key.txt"))

    escape_link = allowed / "escape"
    escape_link.symlink_to(outside)
    with pytest.raises(SecurityError):
        guard.resolve(str(escape_link / "key.txt"))


def test_path_guard_read_only_blocks_writes(tmp_path: Path) -> None:
    allowed = tmp_path / "workspace"
    allowed.mkdir()
    guard = PathGuard("read_only", [str(allowed)])
    assert guard.resolve(str(allowed), write=False) == allowed.resolve()
    with pytest.raises(SecurityError):
        guard.resolve(str(allowed / "out.txt"), write=True)


@pytest.mark.parametrize(
    "cmd",
    [
        "rm -rf /",
        "sudo rm -rf /Users",
        "mkfs.ext4 /dev/disk2",
        "dd if=/dev/zero of=/dev/disk1",
        ":(){ :|:& };:",
        "sudo shutdown -h now",
        "diskutil eraseDisk JHFS+ Test /dev/disk2",
        "",
    ],
)
def test_command_guard_blocks_dangerous_commands(cmd: str) -> None:
    with pytest.raises(SecurityError):
        CommandGuard.check(cmd)


def test_command_guard_allows_safe_commands() -> None:
    CommandGuard.check("ls -la && git status")


@pytest.mark.asyncio
async def test_approval_queue_approve_deny_timeout() -> None:
    queue = ApprovalQueue(timeout_seconds=1)

    # Approve path
    task = asyncio.create_task(queue.request_approval("run_shell", {"command": "echo hi"}))
    await asyncio.sleep(0.05)
    pending = queue.list_pending()
    assert len(pending) == 1
    assert queue.resolve(pending[0]["id"], True) is True
    assert await task is True

    # Deny path
    task2 = asyncio.create_task(queue.request_approval("write_file", {"path": "a.txt"}))
    await asyncio.sleep(0.05)
    pending2 = queue.list_pending()
    assert queue.resolve(pending2[0]["id"], False) is True
    assert await task2 is False

    # Timeout path
    short_queue = ApprovalQueue(timeout_seconds=0.1)
    assert await short_queue.request_approval("run_shell", {"command": "pwd"}) is False


def test_audit_logger_records_and_writes_jsonl(tmp_path: Path) -> None:
    log_path = tmp_path / "logs" / "audit.jsonl"
    logger = AuditLogger(log_file=log_path)
    logger.record("read_file", {"path": "a.txt"}, "allow", 1.5, "ok")
    recent = logger.recent(10)
    assert len(recent) == 1
    assert recent[0]["tool"] == "read_file"
    assert log_path.exists()
