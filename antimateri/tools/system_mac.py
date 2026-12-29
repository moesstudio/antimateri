"""Cross-platform system, clipboard, and app launcher MCP tools (macOS, Windows, Linux)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from antimateri import platform_mac
from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails


def register_system_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def system_info() -> dict[str, Any]:
        """Return hardware (CPU model, RAM, physical disks, storage mounts), OS version, uptime, and access_scope/allowed_paths (macOS, Windows, Linux)."""
        def _info() -> dict[str, Any]:
            data = platform_mac.get_system_info()
            data["access_scope"] = ctx.config.access_scope
            data["allowed_paths"] = [str(Path(p).expanduser()) for p in ctx.config.allowed_paths]
            return data

        return await execute_with_guardrails(ctx, "system_info", {}, _info)

    @mcp_server.tool()
    async def clipboard_get() -> str:
        """Read the current OS clipboard contents (macOS, Windows, Linux)."""
        return await execute_with_guardrails(
            ctx, "clipboard_get", {}, platform_mac.clipboard_get
        )

    @mcp_server.tool()
    async def clipboard_set(text: str) -> str:
        """Write text to the OS clipboard (macOS, Windows, Linux)."""
        def _set() -> str:
            if ctx.config.access_scope == "read_only":
                raise SecurityError("clipboard_set blocked when access_scope is 'read_only'.")
            platform_mac.clipboard_set(text)
            return f"Copied {len(text)} chars to clipboard."

        return await execute_with_guardrails(
            ctx, "clipboard_set", {"chars": len(text)}, _set
        )

    @mcp_server.tool()
    async def open_app(target: str) -> str:
        """Open an application name, file path, or URL (macOS, Windows, Linux)."""
        def _open() -> str:
            if ctx.config.access_scope == "read_only":
                raise SecurityError("open_app blocked when access_scope is 'read_only'.")
            return platform_mac.open_app(target)

        return await execute_with_guardrails(
            ctx, "open_app", {"target": target}, _open
        )
