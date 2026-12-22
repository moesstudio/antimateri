"""Cross-platform GUI & screen inspection tools (list_windows, focus_app, capture_screen)."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone
from typing import Any

from antimateri import platform_mac
from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails


def list_windows_impl() -> list[str]:
    """Return visible GUI application names on macOS, Windows, or Linux."""
    system = platform.system()
    if system == "Windows":
        ps = shutil.which("powershell") or "powershell"
        script = (
            "Get-Process | Where-Object { $_.MainWindowTitle -ne '' } | "
            "Select-Object -ExpandProperty ProcessName -Unique"
        )
        res = subprocess.run(
            [ps, "-NoProfile", "-Command", script],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
            **platform_mac.subprocess_kwargs(),
        )
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or "Failed to list visible GUI apps.")
        return [line.strip() for line in res.stdout.splitlines() if line.strip()]

    if system == "Darwin":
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

    # Linux
    if shutil.which("wmctrl"):
        res = subprocess.run(
            ["wmctrl", "-l"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            return [line.strip() for line in res.stdout.splitlines() if line.strip()]
    if shutil.which("xdotool"):
        res = subprocess.run(
            ["xdotool", "search", "--onlyvisible", "--name", ".*"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            names: list[str] = []
            for win_id in res.stdout.splitlines():
                win_id = win_id.strip()
                if not win_id:
                    continue
                nm = subprocess.run(
                    ["xdotool", "getwindowname", win_id],
                    text=True,
                    capture_output=True,
                    timeout=5,
                    check=False,
                )
                title = nm.stdout.strip()
                if title and title not in names:
                    names.append(title)
            return names
    raise RuntimeError("No window listing utility found on Linux (install wmctrl or xdotool).")


def focus_app_impl(ctx: RuntimeContext, app_name: str) -> str:
    """Bring an application window to the foreground on macOS, Windows, or Linux."""
    if ctx.config.access_scope == "read_only":
        raise SecurityError("focus_app blocked when access_scope is 'read_only'.")
    cleaned = app_name.strip().replace('"', "")
    if not cleaned:
        raise ValueError("app_name cannot be empty.")

    system = platform.system()
    if system == "Windows":
        ps = shutil.which("powershell") or "powershell"
        script = (
            "$target = $env:ANTIMATERI_TARGET_APP; "
            "$ws = New-Object -ComObject WScript.Shell; "
            "if ($ws.AppActivate($target)) { exit 0 }; "
            "$p = Get-Process | Where-Object { $_.MainWindowTitle -like \"*$target*\" -or $_.ProcessName -like \"*$target*\" } | Select-Object -First 1; "
            "if ($p -and $ws.AppActivate($p.Id)) { exit 0 }; "
            "Write-Error \"Window not found: $target\"; exit 1"
        )
        env = os.environ.copy()
        env["ANTIMATERI_TARGET_APP"] = cleaned
        res = subprocess.run(
            [ps, "-NoProfile", "-Command", script],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
            env=env,
            **platform_mac.subprocess_kwargs(),
        )
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or f"Failed to focus '{cleaned}'.")
        return f"Focused application: {cleaned}"

    if system == "Darwin":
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

    # Linux
    if shutil.which("wmctrl"):
        res = subprocess.run(
            ["wmctrl", "-a", cleaned],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            return f"Focused application: {cleaned}"
    if shutil.which("xdotool"):
        res = subprocess.run(
            ["xdotool", "search", "--name", cleaned, "windowactivate"],
            text=True,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if res.returncode == 0:
            return f"Focused application: {cleaned}"
    raise RuntimeError(f"Failed to focus '{cleaned}' on Linux (install wmctrl or xdotool).")


def capture_screen_impl(ctx: RuntimeContext) -> str:
    """Capture a silent screenshot into logs/screenshots/ and return the file path."""
    if ctx.config.access_scope == "read_only":
        raise SecurityError("capture_screen blocked when access_scope is 'read_only'.")
    out_dir = ctx.base_dir / "logs" / "screenshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = out_dir / f"screen_{stamp}.png"

    system = platform.system()
    if system == "Windows":
        ps = shutil.which("powershell") or "powershell"
        script = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
            "$bmp.Save($env:ANTIMATERI_SCREENSHOT_PATH, [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose()"
        )
        env = os.environ.copy()
        env["ANTIMATERI_SCREENSHOT_PATH"] = str(out_path)
        res = subprocess.run(
            [ps, "-NoProfile", "-Command", script],
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
            env=env,
            **platform_mac.subprocess_kwargs(),
        )
        if res.returncode != 0 or not out_path.exists():
            raise RuntimeError(res.stderr.strip() or "Windows screenshot capture failed.")
        return str(out_path)

    if system == "Darwin":
        if not shutil.which("screencapture"):
            raise RuntimeError("screencapture is not available on this system.")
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

    # Linux
    if shutil.which("grim"):
        cmd = ["grim", str(out_path)]
    elif shutil.which("gnome-screenshot"):
        cmd = ["gnome-screenshot", "-f", str(out_path)]
    elif shutil.which("scrot"):
        cmd = ["scrot", str(out_path)]
    else:
        raise RuntimeError(
            "No screenshot tool found on Linux (install grim, gnome-screenshot, or scrot)."
        )
    res = subprocess.run(cmd, text=True, capture_output=True, timeout=15, check=False)
    if res.returncode != 0 or not out_path.exists():
        raise RuntimeError(res.stderr.strip() or "Screenshot capture failed.")
    return str(out_path)


def register_gui_tools(mcp_server: Any, ctx: RuntimeContext) -> None:
    @mcp_server.tool()
    async def list_windows() -> list[str]:
        """List currently visible GUI applications (macOS, Windows, Linux)."""
        return await execute_with_guardrails(ctx, "list_windows", {}, list_windows_impl)

    @mcp_server.tool()
    async def focus_app(app_name: str) -> str:
        """Activate and bring an application window to the foreground (macOS, Windows, Linux)."""
        return await execute_with_guardrails(
            ctx, "focus_app", {"app_name": app_name}, lambda: focus_app_impl(ctx, app_name)
        )

    @mcp_server.tool()
    async def capture_screen() -> str:
        """Take a silent screenshot and return the saved PNG file path (macOS, Windows, Linux)."""
        return await execute_with_guardrails(
            ctx, "capture_screen", {}, lambda: capture_screen_impl(ctx)
        )
