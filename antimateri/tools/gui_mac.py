"""macOS GUI & screen inspection tools (list_windows, focus_app, capture_screen)."""

from __future__ import annotations

import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any

from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails


def list_windows_impl() -> list[str]:
    """Return visible macOS GUI application names via osascript."""
    if not shutil.which("osascript"):
        raise RuntimeError("osascript is not available on this system.")
    script = 'tell application "System Events" to get name of (processes where visible is true)'
    res = subprocess.run(
        ["osascript", "-e", script],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Failed to list visible GUI apps.")
    raw = res.stdout.strip()
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def focus_app_impl(ctx: RuntimeContext, app_name: str) -> str:
    """Bring a macOS application to the foreground via osascript."""
    if ctx.config.access_scope == "read_only":
        raise SecurityError("focus_app blocked when access_scope is 'read_only'.")
    cleaned = app_name.strip().replace('"', "")
    if not cleaned:
        raise ValueError("app_name cannot be empty.")
    if not shutil.which("osascript"):
        raise RuntimeError("osascript is not available on this system.")
    res = subprocess.run(
        ["osascript", "-e", f'tell application "{cleaned}" to activate'],
        text=True,
        capture_output=True,
        timeout=10,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"Failed to focus '{cleaned}'.")
    return f"Focused application: {cleaned}"


def capture_screen_impl(ctx: RuntimeContext) -> str:
    """Capture a silent macOS screenshot into logs/screenshots/ and return the file path."""
    if ctx.config.access_scope == "read_only":
        raise SecurityError("capture_screen blocked when access_scope is 'read_only'.")
    if not shutil.which("screencapture"):
        raise RuntimeError("screencapture is not available on this system.")
    out_dir = ctx.base_dir / "logs" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = out_dir / f"screen_{stamp}.png"
    res = subprocess.run(
        ["screencapture", "-x", str(out_path)],
        text=True,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if res.returncode != 0 or not out_path.exists():
        raise RuntimeError(res.stderr.strip() or "screencapture failed.")
    return str(out_path)


def register_gui_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def list_windows() -> list[str]:
        """List currently visible macOS GUI applications."""
        return await execute_with_guardrails(ctx, "list_windows", {}, list_windows_impl)

    @mcp_server.tool()
    async def focus_app(app_name: str) -> str:
        """Activate and bring a macOS application window to the foreground."""
        return await execute_with_guardrails(
            ctx, "focus_app", {"app_name": app_name}, lambda: focus_app_impl(ctx, app_name)
        )

    @mcp_server.tool()
    async def capture_screen() -> str:
        """Take a silent macOS screenshot and return the saved PNG file path."""
        return await execute_with_guardrails(
            ctx, "capture_screen", {}, lambda: capture_screen_impl(ctx)
        )
