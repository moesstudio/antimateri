"""macOS-native platform adapter with clean interface for future OS adapters."""

from __future__ import annotations

import os
import platform
import plistlib
import shutil
import subprocess
from pathlib import Path
from typing import Any

LAUNCH_AGENT_LABEL = "com.antimateri.agent"
LAUNCH_AGENT_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"


def _run_cmd(args: list[str], input_text: str | None = None, timeout: int = 10) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )


def get_system_info() -> dict[str, Any]:
    """Return macOS host, OS version, architecture, CPU/memory summary, and uptime."""
    info: dict[str, Any] = {
        "os": platform.system(),
        "hostname": platform.node(),
        "architecture": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }

    if platform.system() == "Darwin":
        if shutil.which("sw_vers"):
            res = _run_cmd(["sw_vers"])
            if res.returncode == 0:
                sw: dict[str, str] = {}
                for line in res.stdout.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        sw[k.strip()] = v.strip()
                info["macos"] = sw

        if shutil.which("sysctl"):
            mem = _run_cmd(["sysctl", "-n", "hw.memsize"])
            if mem.returncode == 0 and mem.stdout.strip().isdigit():
                bytes_val = int(mem.stdout.strip())
                info["memory_gb"] = round(bytes_val / (1024**3), 2)

        if shutil.which("uptime"):
            up = _run_cmd(["uptime"])
            if up.returncode == 0:
                info["uptime"] = up.stdout.strip()

    return info


def clipboard_get() -> str:
    """Read current macOS clipboard text using pbpaste."""
    if not shutil.which("pbpaste"):
        raise RuntimeError("pbpaste is not available on this system.")
    res = _run_cmd(["pbpaste"])
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "pbpaste failed.")
    return res.stdout


def clipboard_set(text: str) -> None:
    """Write text to macOS clipboard using pbcopy."""
    if not shutil.which("pbcopy"):
        raise RuntimeError("pbcopy is not available on this system.")
    res = _run_cmd(["pbcopy"], input_text=text)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "pbcopy failed.")


def open_app(target: str) -> str:
    """Open an application by name, file path, or URL using macOS `open`."""
    if not target.strip():
        raise ValueError("Target application, path, or URL cannot be empty.")
    if not shutil.which("open"):
        raise RuntimeError("macOS `open` command is not available on this system.")

    if target.startswith(("http://", "https://")) or os.path.exists(os.path.expanduser(target)):
        cmd = ["open", os.path.expanduser(target)]
    else:
        cmd = ["open", "-a", target]

    res = _run_cmd(cmd)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or f"Failed to open '{target}'.")
    return f"Opened: {target}"


def get_autostart_status(plist_path: Path | None = None) -> dict[str, Any]:
    """Return whether the macOS LaunchAgent plist is installed."""
    target = plist_path or LAUNCH_AGENT_PATH
    return {
        "enabled": target.exists(),
        "label": LAUNCH_AGENT_LABEL,
        "plist_path": str(target),
    }


def set_autostart(
    enabled: bool,
    base_dir: Path,
    mode: str = "cloudflare",
    plist_path: Path | None = None,
) -> dict[str, Any]:
    """Install or remove the macOS LaunchAgent plist for login autostart."""
    target = plist_path or LAUNCH_AGENT_PATH
    is_real = plist_path is None or plist_path == LAUNCH_AGENT_PATH

    if enabled:
        target.parent.mkdir(parents=True, exist_ok=True)
        logs_dir = base_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        python_bin = base_dir / ".venv" / "bin" / "python"
        plist_data = {
            "Label": LAUNCH_AGENT_LABEL,
            "ProgramArguments": [str(python_bin), "-m", "antimateri.cli", "--mode", mode],
            "WorkingDirectory": str(base_dir),
            "EnvironmentVariables": {
                "PATH": f"{base_dir / '.venv' / 'bin'}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
            },
            "RunAtLoad": True,
            "KeepAlive": False,
            "StandardOutPath": str(logs_dir / "launchd.out.log"),
            "StandardErrorPath": str(logs_dir / "launchd.err.log"),
        }
        with target.open("wb") as fh:
            plistlib.dump(plist_data, fh)
        if is_real and shutil.which("launchctl"):
            _run_cmd(["launchctl", "unload", str(target)])
            _run_cmd(["launchctl", "load", str(target)])
    else:
        if is_real and target.exists() and shutil.which("launchctl"):
            _run_cmd(["launchctl", "unload", str(target)])
        if target.exists():
            target.unlink()

    return get_autostart_status(plist_path=target)
