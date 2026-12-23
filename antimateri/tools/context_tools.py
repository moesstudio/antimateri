"""Persistent global & portable per-project memory and agent rules tools."""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from antimateri import platform_mac
from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails

PROJECT_MEMORY_REL = Path(".antimateri") / "MEMORY.md"
DEFAULT_MEMORY = "# Antimateri Memory\n\nStore persistent project notes and user preferences here.\n"
DEFAULT_RULES = (
    "# Agent Rules\n\n"
    "- Always verify paths and explain destructive actions before running them.\n"
    "- Before starting a specialized task, call `list_skills` and `read_skill` to follow any matching SKILL.md instructions.\n"
    "- When working inside a repository, call `read_project_memory(project_path)` FIRST before scanning files to save tokens.\n"
    "- After completing significant work or before moving a repository, call `save_project_memory(project_path, ...)` to store a portable checkpoint inside `.antimateri/MEMORY.md`.\n"
    "- For web dashboards requiring login, use `browser_open` (launches persistent Brave/Chrome/Edge keeping logins) or `browser_connect_cdp` (attaches to a local browser started with `--remote-debugging-port=9222`).\n"
)


def _estimate_tokens(text: str) -> int:
    return (len(text) + 3) // 4 if text else 0


def _git_snapshot(root: Path) -> dict[str, str]:
    """Return lightweight git branch and short commit if root is a git repository."""
    if not (root / ".git").exists() or not shutil.which("git"):
        return {}
    snap: dict[str, str] = {}
    for key, args in (
        ("branch", ["git", "-C", str(root), "rev-parse", "--abbrev-ref", "HEAD"]),
        ("commit", ["git", "-C", str(root), "rev-parse", "--short", "HEAD"]),
    ):
        try:
            res = subprocess.run(
                args,
                text=True,
                capture_output=True,
                timeout=3,
                check=False,
                **platform_mac.subprocess_kwargs(),
            )
            val = res.stdout.strip()
            if res.returncode == 0 and val:
                snap[key] = val
        except Exception:
            pass
    return snap


def read_project_memory_impl(ctx: RuntimeContext, project_path: str) -> dict[str, Any]:
    """Read portable project checkpoint from <project_path>/.antimateri/MEMORY.md."""
    root = ctx.path_guard().resolve(project_path, write=False)
    mem_file = root / PROJECT_MEMORY_REL
    git_info = _git_snapshot(root)
    if not mem_file.is_file():
        return {
            "project_path": str(root),
            "memory_file": str(mem_file),
            "exists": False,
            "git": git_info,
            "content": "",
            "estimated_tokens": 0,
        }
    content = mem_file.read_text(encoding="utf-8", errors="replace")
    return {
        "project_path": str(root),
        "memory_file": str(mem_file),
        "exists": True,
        "git": git_info,
        "content": content,
        "estimated_tokens": _estimate_tokens(content),
    }


def _format_project_memory(
    root: Path,
    summary: str,
    completed: list[str] | None,
    next_steps: list[str] | None,
    key_files: list[str] | None,
    notes: str,
    git_info: dict[str, str],
    append: bool,
) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    heading = f"## Checkpoint — {stamp}" if append else f"# Project Memory — {root.name}"
    lines = [heading, ""]
    meta_parts = [f"Updated: {stamp}"]
    if git_info.get("branch"):
        meta_parts.append(f"Branch: `{git_info['branch']}`")
    if git_info.get("commit"):
        meta_parts.append(f"Commit: `{git_info['commit']}`")
    lines.append(" | ".join(meta_parts))
    lines.append("")

    if summary.strip():
        lines.extend(["### Summary", summary.strip(), ""])
    if completed:
        lines.append("### Completed")
        lines.extend(f"- {item.strip()}" for item in completed if item.strip())
        lines.append("")
    if next_steps:
        lines.append("### Next Steps")
        lines.extend(f"- {item.strip()}" for item in next_steps if item.strip())
        lines.append("")
    if key_files:
        lines.append("### Key Files")
        lines.extend(f"- `{item.strip()}`" for item in key_files if item.strip())
        lines.append("")
    if notes.strip():
        lines.extend(["### Notes & Decisions", notes.strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def save_project_memory_impl(
    ctx: RuntimeContext,
    project_path: str,
    summary: str,
    completed: list[str] | None = None,
    next_steps: list[str] | None = None,
    key_files: list[str] | None = None,
    notes: str = "",
    append: bool = False,
) -> dict[str, Any]:
    """Save a compact portable checkpoint to <project_path>/.antimateri/MEMORY.md."""
    if ctx.config.access_scope == "read_only":
        raise SecurityError("save_project_memory blocked when access_scope is 'read_only'.")
    root = ctx.path_guard().resolve(project_path, write=True)
    mem_file = root / PROJECT_MEMORY_REL
    mem_file.parent.mkdir(parents=True, exist_ok=True)
    git_info = _git_snapshot(root)
    block = _format_project_memory(
        root=root,
        summary=summary,
        completed=completed,
        next_steps=next_steps,
        key_files=key_files,
        notes=notes,
        git_info=git_info,
        append=append and mem_file.exists(),
    )
    if append and mem_file.exists():
        existing = mem_file.read_text(encoding="utf-8", errors="replace").rstrip()
        final_text = f"{existing}\n\n---\n\n{block}"
    else:
        final_text = block
    mem_file.write_text(final_text, encoding="utf-8")
    return {
        "project_path": str(root),
        "memory_file": str(mem_file),
        "chars": len(final_text),
        "estimated_tokens": _estimate_tokens(final_text),
    }


def ensure_context_files(base_dir: Path) -> tuple[Path, Path]:
    """Ensure starter memory.md and AGENT_RULES.md exist in base_dir."""
    base_dir.mkdir(parents=True, exist_ok=True)
    mem_path = base_dir / "memory.md"
    rules_path = base_dir / "AGENT_RULES.md"
    if not mem_path.exists():
        mem_path.write_text(DEFAULT_MEMORY, encoding="utf-8")
    if not rules_path.exists():
        rules_path.write_text(DEFAULT_RULES, encoding="utf-8")
    return mem_path, rules_path


def read_memory_impl(ctx: RuntimeContext) -> str:
    mem_path, _ = ensure_context_files(ctx.base_dir)
    return mem_path.read_text(encoding="utf-8")


def update_memory_impl(ctx: RuntimeContext, content: str, append: bool = False) -> str:
    if ctx.config.access_scope == "read_only":
        raise SecurityError("update_memory blocked when access_scope is 'read_only'.")
    mem_path, _ = ensure_context_files(ctx.base_dir)
    if append:
        existing = mem_path.read_text(encoding="utf-8")
        sep = "\n" if existing and not existing.endswith("\n") else ""
        new_text = f"{existing}{sep}{content}"
    else:
        new_text = content
    mem_path.write_text(new_text, encoding="utf-8")
    return f"Updated {mem_path.name} ({len(new_text)} chars)."


def read_rules_impl(ctx: RuntimeContext) -> str:
    _, rules_path = ensure_context_files(ctx.base_dir)
    return rules_path.read_text(encoding="utf-8")


def update_rules_impl(ctx: RuntimeContext, content: str) -> str:
    if ctx.config.access_scope == "read_only":
        raise SecurityError("update_rules blocked when access_scope is 'read_only'.")
    _, rules_path = ensure_context_files(ctx.base_dir)
    rules_path.write_text(content, encoding="utf-8")
    return f"Updated {rules_path.name} ({len(content)} chars)."


def register_context_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def read_memory() -> str:
        """Read persistent agent memory from memory.md."""
        return await execute_with_guardrails(
            ctx, "read_memory", {}, lambda: read_memory_impl(ctx)
        )

    @mcp_server.tool()
    async def update_memory(content: str, append: bool = False) -> str:
        """Update or append to persistent memory.md."""
        return await execute_with_guardrails(
            ctx,
            "update_memory",
            {"append": append, "chars": len(content)},
            lambda: update_memory_impl(ctx, content, append),
        )

    @mcp_server.tool()
    async def read_rules() -> str:
        """Read agent behavioral rules from AGENT_RULES.md."""
        return await execute_with_guardrails(
            ctx, "read_rules", {}, lambda: read_rules_impl(ctx)
        )

    @mcp_server.tool()
    async def update_rules(content: str) -> str:
        """Overwrite AGENT_RULES.md with updated rules."""
        return await execute_with_guardrails(
            ctx,
            "update_rules",
            {"chars": len(content)},
            lambda: update_rules_impl(ctx, content),
        )

    @mcp_server.tool()
    async def read_project_memory(project_path: str) -> dict[str, Any]:
        """Read portable checkpoint from <project_path>/.antimateri/MEMORY.md to resume without rescanning the repo."""
        return await execute_with_guardrails(
            ctx,
            "read_project_memory",
            {"project_path": project_path},
            lambda: read_project_memory_impl(ctx, project_path),
        )

    @mcp_server.tool()
    async def save_project_memory(
        project_path: str,
        summary: str,
        completed: list[str] | None = None,
        next_steps: list[str] | None = None,
        key_files: list[str] | None = None,
        notes: str = "",
        append: bool = False,
    ) -> dict[str, Any]:
        """Save a compact portable handoff checkpoint to <project_path>/.antimateri/MEMORY.md."""
        return await execute_with_guardrails(
            ctx,
            "save_project_memory",
            {
                "project_path": project_path,
                "append": append,
                "chars": len(summary) + len(notes),
            },
            lambda: save_project_memory_impl(
                ctx,
                project_path=project_path,
                summary=summary,
                completed=completed,
                next_steps=next_steps,
                key_files=key_files,
                notes=notes,
                append=append,
            ),
        )
