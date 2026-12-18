"""Filesystem MCP tools guarded by PathGuard."""

from __future__ import annotations

import fnmatch
import os
from typing import Any

from antimateri.tools import RuntimeContext, execute_with_guardrails


def list_dir_impl(ctx: RuntimeContext, path: str) -> list[dict[str, Any]]:
    target = ctx.path_guard().resolve(path, write=False)
    if not target.is_dir():
        raise NotADirectoryError(f"Not a directory: {target}")
    entries: list[dict[str, Any]] = []
    for child in sorted(target.iterdir(), key=lambda p: p.name.lower()):
        stat = child.stat() if child.exists() else None
        entries.append(
            {
                "name": child.name,
                "path": str(child),
                "is_dir": child.is_dir(),
                "size": stat.st_size if stat and not child.is_dir() else 0,
            }
        )
    return entries


def read_file_impl(
    ctx: RuntimeContext, path: str, start_line: int = 1, max_lines: int = 400
) -> str:
    target = ctx.path_guard().resolve(path, write=False)
    if not target.is_file():
        raise FileNotFoundError(f"Not a file: {target}")
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    start_idx = max(0, start_line - 1)
    end_idx = start_idx + max(1, max_lines)
    slice_lines = lines[start_idx:end_idx]
    return "\n".join(slice_lines)


def write_file_impl(ctx: RuntimeContext, path: str, content: str) -> str:
    target = ctx.path_guard().resolve(path, write=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} chars to {target}"


def edit_file_impl(
    ctx: RuntimeContext, path: str, old_text: str, new_text: str
) -> str:
    target = ctx.path_guard().resolve(path, write=True)
    if not target.is_file():
        raise FileNotFoundError(f"Not a file: {target}")
    content = target.read_text(encoding="utf-8")
    count = content.count(old_text)
    if count == 0:
        raise ValueError("old_text not found in file.")
    if count > 1:
        raise ValueError(f"old_text matched {count} times; provide a more specific target.")
    updated = content.replace(old_text, new_text, 1)
    target.write_text(updated, encoding="utf-8")
    return f"Edited {target}"


def search_files_impl(
    ctx: RuntimeContext, path: str, pattern: str = "*", max_results: int = 100
) -> list[str]:
    root = ctx.path_guard().resolve(path, write=False)
    if not root.is_dir():
        raise NotADirectoryError(f"Not a directory: {root}")
    matches: list[str] = []
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            if fnmatch.fnmatch(name, pattern):
                matches.append(os.path.join(dirpath, name))
                if len(matches) >= max_results:
                    return matches
    return matches


def register_file_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def list_dir(path: str) -> list[dict[str, Any]]:
        """List files and subdirectories inside a directory."""
        return await execute_with_guardrails(
            ctx, "list_dir", {"path": path}, lambda: list_dir_impl(ctx, path)
        )

    @mcp_server.tool()
    async def read_file(path: str, start_line: int = 1, max_lines: int = 400) -> str:
        """Read UTF-8 text from a file starting at start_line."""
        return await execute_with_guardrails(
            ctx,
            "read_file",
            {"path": path, "start_line": start_line, "max_lines": max_lines},
            lambda: read_file_impl(ctx, path, start_line, max_lines),
        )

    @mcp_server.tool()
    async def write_file(path: str, content: str) -> str:
        """Create or overwrite a file with UTF-8 content."""
        return await execute_with_guardrails(
            ctx,
            "write_file",
            {"path": path, "chars": len(content)},
            lambda: write_file_impl(ctx, path, content),
        )

    @mcp_server.tool()
    async def edit_file(path: str, old_text: str, new_text: str) -> str:
        """Replace a unique occurrence of old_text with new_text in a file."""
        return await execute_with_guardrails(
            ctx,
            "edit_file",
            {"path": path},
            lambda: edit_file_impl(ctx, path, old_text, new_text),
        )

    @mcp_server.tool()
    async def search_files(
        path: str, pattern: str = "*", max_results: int = 100
    ) -> list[str]:
        """Recursively search for filenames matching a glob pattern."""
        return await execute_with_guardrails(
            ctx,
            "search_files",
            {"path": path, "pattern": pattern},
            lambda: search_files_impl(ctx, path, pattern, max_results),
        )
