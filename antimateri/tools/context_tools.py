"""Persistent memory (memory.md) and agent rules (AGENT_RULES.md) tools."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails

DEFAULT_MEMORY = "# Antimateri Memory\n\nStore persistent project notes and user preferences here.\n"
DEFAULT_RULES = (
    "# Agent Rules\n\n"
    "- Always verify paths and explain destructive actions before running them.\n"
    "- Before starting a specialized task, call `list_skills` and `read_skill` to follow any matching SKILL.md instructions.\n"
)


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
