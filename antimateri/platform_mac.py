"""Cross-platform OS adapter (macOS, Windows, Linux) keeping module name for compatibility."""

from __future__ import annotations

import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

LAUNCH_AGENT_LABEL = "com.antimateri.agent"
LAUNCH_AGENT_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"
LINUX_AUTOSTART_PATH = Path.home() / ".config" / "autostart" / "antimateri.desktop"
LINUX_SYSTEMD_SYSTEM_PATH = Path("/etc/systemd/system/antimateri.service")
LINUX_SYSTEMD_USER_PATH = Path.home() / ".config" / "systemd" / "user" / "antimateri.service"


def is_headless_linux() -> bool:
    """Return True on Linux when neither X11 ($DISPLAY) nor Wayland ($WAYLAND_DISPLAY) is set."""
    return platform.system() == "Linux" and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    )


def _read_linux_distro(os_release_path: Path = Path("/etc/os-release")) -> str | None:
    """Parse PRETTY_NAME from /etc/os-release when available."""
    if not os_release_path.is_file():
        return None
    try:
        for line in os_release_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("PRETTY_NAME="):
                return line.split("=", 1)[1].strip().strip('"').strip("'") or None
    except OSError:
        return None
    return None


def _linux_autostart_mode() -> tuple[str, Path]:
    has_systemd = Path("/run/systemd/system").is_dir() and bool(shutil.which("systemctl"))
    if has_systemd and getattr(os, "geteuid", lambda: 1)() == 0:
        return "systemd_system", LINUX_SYSTEMD_SYSTEM_PATH
    if has_systemd and is_headless_linux():
        return "systemd_user", LINUX_SYSTEMD_USER_PATH
    return "xdg", LINUX_AUTOSTART_PATH


def _windows_autostart_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / "Startup"
        / "Antimateri.bat"
    )


def subprocess_kwargs() -> dict[str, Any]:
    """Return platform-specific subprocess options (hide console flash on Windows)."""
    if os.name == "nt" and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def _run_cmd(
    args: list[str], input_text: str | None = None, timeout: int = 10
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        input=input_text,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
        **subprocess_kwargs(),
    )


def get_shell_command(command: str) -> list[str]:
    """Return the native OS shell invocation list for executing a command string."""
    system = platform.system()
    if system == "Windows":
        ps = shutil.which("powershell") or "powershell"
        return [ps, "-NoProfile", "-Command", command]
    if system == "Darwin" and Path("/bin/zsh").exists():
        return ["/bin/zsh", "-c", command]
    if Path("/bin/bash").exists():
        return ["/bin/bash", "-c", command]
    return ["/bin/sh", "-c", command]


def _read_linux_cpu_model(cpuinfo_path: Path = Path("/proc/cpuinfo")) -> str | None:
    """Return the first CPU model name from /proc/cpuinfo."""
    if not cpuinfo_path.is_file():
        return None
    try:
        for line in cpuinfo_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ":" not in line:
                continue
            key, val = line.split(":", 1)
            if key.strip() in {"model name", "Model", "Hardware"}:
                cleaned = val.strip()
                if cleaned:
                    return cleaned
    except OSError:
        return None
    return None


def _parse_lsblk_disks(raw_json: str) -> list[dict[str, Any]]:
    """Parse `lsblk -J -d -o NAME,MODEL,SIZE,TYPE,TRAN,ROTA` JSON into physical disk summaries."""
    try:
        data = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return []
    devices = data.get("blockdevices") if isinstance(data, dict) else None
    if not isinstance(devices, list):
        return []
    disks: list[dict[str, Any]] = []
    for dev in devices:
        if not isinstance(dev, dict):
            continue
        name = str(dev.get("name") or "").strip()
        dev_type = str(dev.get("type") or "").strip().lower()
        if not name or dev_type in {"loop", "ram", "zram"} or name.startswith(("loop", "ram", "zram")):
            continue
        rota_raw = dev.get("rota")
        is_rotational = rota_raw in {True, 1, "1", "true", "True"}
        media = ""
        if dev_type == "disk":
            media = "HDD" if is_rotational else "SSD"
        disks.append(
            {
                "name": name,
                "model": str(dev.get("model") or "").strip(),
                "size": str(dev.get("size") or "").strip(),
                "type": dev_type,
                "transport": str(dev.get("tran") or "").strip(),
                "media": media,
            }
        )
    return disks


def _get_linux_disks_and_mounts() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Collect physical disks (lsblk) and mounted filesystems (df / disk_usage) on Linux."""
    disks: list[dict[str, Any]] = []
    if shutil.which("lsblk"):
        try:
            res = _run_cmd(
                ["lsblk", "-J", "-d", "-o", "NAME,MODEL,SIZE,TYPE,TRAN,ROTA"],
                timeout=5,
            )
            if res.returncode == 0 and res.stdout.strip():
                disks = _parse_lsblk_disks(res.stdout)
        except Exception:
            disks = []

    mounts: list[dict[str, Any]] = []
    if shutil.which("df"):
        try:
            res = _run_cmd(
                [
                    "df",
                    "-h",
                    "-x",
                    "tmpfs",
                    "-x",
                    "devtmpfs",
                    "-x",
                    "squashfs",
                    "-x",
                    "overlay",
                    "--output=source,fstype,size,used,avail,pcent,target",
                ],
                timeout=5,
            )
            if res.returncode == 0:
                lines = res.stdout.splitlines()
                for line in lines[1:]:
                    parts = line.split(None, 6)
                    if len(parts) < 7:
                        continue
                    mounts.append(
                        {
                            "source": parts[0],
                            "fstype": parts[1],
                            "size": parts[2],
                            "used": parts[3],
                            "avail": parts[4],
                            "use_percent": parts[5],
                            "mountpoint": parts[6].strip(),
                        }
                    )
        except Exception:
            mounts = []

    if not mounts:
        try:
            usage = shutil.disk_usage("/")
            mounts.append(
                {
                    "source": "/",
                    "fstype": "",
                    "size": f"{round(usage.total / (1024**3), 1)}G",
                    "used": f"{round(usage.used / (1024**3), 1)}G",
                    "avail": f"{round(usage.free / (1024**3), 1)}G",
                    "use_percent": f"{round((usage.used / usage.total) * 100) if usage.total else 0}%",
                    "mountpoint": "/",
                }
            )
        except Exception:
            pass

    return disks, mounts


def _get_basic_mounts() -> list[dict[str, Any]]:
    """Collect basic filesystem mount usage summaries on macOS and Windows."""
    system = platform.system()
    targets: list[str] = []
    if system == "Darwin":
        targets.append("/")
        volumes = Path("/Volumes")
        if volumes.is_dir():
            try:
                for entry in sorted(volumes.iterdir()):
                    if entry.is_dir() and not entry.is_symlink():
                        targets.append(str(entry))
            except OSError:
                pass
    elif system == "Windows":
        for code in range(ord("A"), ord("Z") + 1):
            drive = f"{chr(code)}:\\"
            if os.path.exists(drive):
                targets.append(drive)
    else:
        targets.append("/")

    mounts: list[dict[str, Any]] = []
    for target in targets:
        try:
            usage = shutil.disk_usage(target)
            mounts.append(
                {
                    "source": target,
                    "fstype": "",
                    "size": f"{round(usage.total / (1024**3), 1)}G",
                    "used": f"{round(usage.used / (1024**3), 1)}G",
                    "avail": f"{round(usage.free / (1024**3), 1)}G",
                    "use_percent": f"{round((usage.used / usage.total) * 100) if usage.total else 0}%",
                    "mountpoint": target,
                }
            )
        except OSError:
            continue
    return mounts


def get_system_info() -> dict[str, Any]:
    """Return host, OS version, architecture, CPU/memory summary, and uptime."""
    system = platform.system()
    info: dict[str, Any] = {
        "os": system,
        "hostname": platform.node(),
        "architecture": platform.machine(),
        "python_version": platform.python_version(),
        "cpu_count": os.cpu_count(),
    }

    if system == "Darwin":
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
            try:
                cpu = _run_cmd(["sysctl", "-n", "machdep.cpu.brand_string"])
                if cpu.returncode == 0 and cpu.stdout.strip():
                    info["cpu_model"] = cpu.stdout.strip()
            except Exception:
                pass
            mem = _run_cmd(["sysctl", "-n", "hw.memsize"])
            if mem.returncode == 0 and mem.stdout.strip().isdigit():
                info["memory_gb"] = round(int(mem.stdout.strip()) / (1024**3), 2)

        try:
            info["mounts"] = _get_basic_mounts()
        except Exception:
            pass

        if shutil.which("uptime"):
            up = _run_cmd(["uptime"])
            if up.returncode == 0:
                info["uptime"] = up.stdout.strip()
    elif system == "Linux":
        info["platform"] = platform.platform()
        info["headless"] = is_headless_linux()
        distro = _read_linux_distro()
        if distro:
            info["linux_distro"] = distro
        try:
            cpu_model = _read_linux_cpu_model()
            if cpu_model:
                info["cpu_model"] = cpu_model
        except Exception:
            pass
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        info["memory_gb"] = round(int(parts[1]) / (1024**2), 2)
                elif line.startswith("MemAvailable:"):
                    parts = line.split()
                    if len(parts) >= 2 and parts[1].isdigit():
                        info["memory_available_gb"] = round(int(parts[1]) / (1024**2), 2)
        try:
            physical_disks, mounts = _get_linux_disks_and_mounts()
            info["physical_disks"] = physical_disks
            info["disk_count"] = len(physical_disks)
            info["mounts"] = mounts
        except Exception:
            pass
        if shutil.which("uptime"):
            up = _run_cmd(["uptime"])
            if up.returncode == 0:
                info["uptime"] = up.stdout.strip()
    elif system == "Windows":
        info["platform"] = platform.platform()
        proc_name = platform.processor().strip()
        if proc_name:
            info["cpu_model"] = proc_name
        ver = platform.version()
        info["windows_version"] = ver
        release = platform.release()
        try:
            build = int(ver.split(".")[-1]) if "." in ver else 0
            info["windows_release"] = "Windows 11" if build >= 22000 else f"Windows {release}"
        except ValueError:
            info["windows_release"] = f"Windows {release}"
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                info["memory_gb"] = round(stat.ullTotalPhys / (1024**3), 2)
        except Exception:
            pass
        try:
            info["mounts"] = _get_basic_mounts()
        except Exception:
            pass

    return info


def clipboard_get() -> str:
    """Read current OS clipboard text."""
    system = platform.system()
    if system == "Darwin":
        if not shutil.which("pbpaste"):
            raise RuntimeError("pbpaste is not available on this system.")
        res = _run_cmd(["pbpaste"])
    elif system == "Windows":
        ps = shutil.which("powershell") or "powershell"
        res = _run_cmd([ps, "-NoProfile", "-Command", "Get-Clipboard"])
    else:
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
            res = _run_cmd(["wl-paste", "--no-newline"])
        elif os.environ.get("DISPLAY") and shutil.which("xclip"):
            res = _run_cmd(["xclip", "-selection", "clipboard", "-o"])
        elif os.environ.get("DISPLAY") and shutil.which("xsel"):
            res = _run_cmd(["xsel", "--clipboard", "--output"])
        elif not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise RuntimeError(
                "Clipboard unavailable on headless Linux (no $DISPLAY or $WAYLAND_DISPLAY)."
            )
        else:
            raise RuntimeError("No clipboard utility found (install wl-clipboard, xclip, or xsel).")
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Clipboard read failed.")
    return res.stdout


def clipboard_set(text: str) -> None:
    """Write text to OS clipboard."""
    system = platform.system()
    if system == "Darwin":
        if not shutil.which("pbcopy"):
            raise RuntimeError("pbcopy is not available on this system.")
        res = _run_cmd(["pbcopy"], input_text=text)
    elif system == "Windows":
        clip = shutil.which("clip") or "clip"
        res = _run_cmd([clip], input_text=text)
    else:
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            res = _run_cmd(["wl-copy"], input_text=text)
        elif os.environ.get("DISPLAY") and shutil.which("xclip"):
            res = _run_cmd(["xclip", "-selection", "clipboard"], input_text=text)
        elif os.environ.get("DISPLAY") and shutil.which("xsel"):
            res = _run_cmd(["xsel", "--clipboard", "--input"], input_text=text)
        elif not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            raise RuntimeError(
                "Clipboard unavailable on headless Linux (no $DISPLAY or $WAYLAND_DISPLAY)."
            )
        else:
            raise RuntimeError("No clipboard utility found (install wl-clipboard, xclip, or xsel).")
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Clipboard write failed.")


def open_app(target: str) -> str:
    """Open an application, file path, or URL using the native OS launcher."""
    if not target.strip():
        raise ValueError("Target application, path, or URL cannot be empty.")
    system = platform.system()
    expanded = os.path.expanduser(target)

    if system == "Darwin":
        if not shutil.which("open"):
            raise RuntimeError("macOS `open` command is not available on this system.")
        if target.startswith(("http://", "https://")) or os.path.exists(expanded):
            cmd = ["open", expanded]
        else:
            cmd = ["open", "-a", target]
        res = _run_cmd(cmd)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or f"Failed to open '{target}'.")
    elif system == "Windows":
        os.startfile(expanded)  # type: ignore[attr-defined]
    else:
        if is_headless_linux():
            raise RuntimeError(
                "No graphical display ($DISPLAY or $WAYLAND_DISPLAY) available on this headless Linux host."
            )
        if not shutil.which("xdg-open"):
            raise RuntimeError("xdg-open is not available on this system.")
        subprocess.Popen(
            ["xdg-open", expanded],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    return f"Opened: {target}"


def get_autostart_status(plist_path: Path | None = None) -> dict[str, Any]:
    """Return whether OS login autostart is enabled."""
    if plist_path is not None:
        return {
            "enabled": plist_path.exists(),
            "label": LAUNCH_AGENT_LABEL,
            "plist_path": str(plist_path),
        }

    system = platform.system()
    if system == "Darwin":
        target = LAUNCH_AGENT_PATH
    elif system == "Windows":
        target = _windows_autostart_path()
    else:
        _, target = _linux_autostart_mode()

    return {
        "enabled": target.exists(),
        "label": LAUNCH_AGENT_LABEL,
        "plist_path": str(target),
    }


def _backend_program_args(base_dir: Path, mode: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mode", mode]
    exe = base_dir / ".venv" / ("Scripts" if platform.system() == "Windows" else "bin") / (
        "python.exe" if platform.system() == "Windows" else "python"
    )
    if exe.is_file():
        return [str(exe), "-m", "antimateri.cli", "--mode", mode]
    return [sys.executable, "-m", "antimateri.cli", "--mode", mode]


def set_autostart(
    enabled: bool,
    base_dir: Path,
    mode: str = "cloudflare",
    plist_path: Path | None = None,
) -> dict[str, Any]:
    """Install or remove login autostart entry on macOS, Linux, or Windows."""
    system = platform.system()
    use_plist = plist_path is not None or system == "Darwin"

    if use_plist:
        target = plist_path or LAUNCH_AGENT_PATH
        is_real = plist_path is None or plist_path == LAUNCH_AGENT_PATH
        if enabled:
            target.parent.mkdir(parents=True, exist_ok=True)
            logs_dir = base_dir / "logs"
            logs_dir.mkdir(parents=True, exist_ok=True)
            plist_data = {
                "Label": LAUNCH_AGENT_LABEL,
                "ProgramArguments": _backend_program_args(base_dir, mode),
                "WorkingDirectory": str(base_dir),
                "EnvironmentVariables": {
                    "ANTIMATERI_HOME": str(base_dir),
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

    if system == "Windows":
        target = _windows_autostart_path()
        if enabled:
            target.parent.mkdir(parents=True, exist_ok=True)
            args_str = " ".join(f'"{a}"' for a in _backend_program_args(base_dir, mode))
            target.write_text(
                f'@echo off\r\nset ANTIMATERI_HOME={base_dir}\r\nstart "" /B {args_str}\r\n',
                encoding="utf-8",
            )
        elif target.exists():
            target.unlink()
        return get_autostart_status()

    # Linux systemd or XDG autostart
    linux_mode, target = _linux_autostart_mode()
    if linux_mode in {"systemd_system", "systemd_user"}:
        systemctl_prefix = ["systemctl"] if linux_mode == "systemd_system" else ["systemctl", "--user"]
        wanted_by = "multi-user.target" if linux_mode == "systemd_system" else "default.target"
        if enabled:
            target.parent.mkdir(parents=True, exist_ok=True)
            args_str = " ".join(f'"{a}"' for a in _backend_program_args(base_dir, mode))
            target.write_text(
                "[Unit]\n"
                "Description=Antimateri MCP Server & Admin Dashboard\n"
                "After=network-online.target\n"
                "Wants=network-online.target\n"
                "\n"
                "[Service]\n"
                "Type=simple\n"
                f"WorkingDirectory={base_dir}\n"
                f"Environment=ANTIMATERI_HOME={base_dir}\n"
                f"ExecStart={args_str}\n"
                "Restart=on-failure\n"
                "RestartSec=5\n"
                "\n"
                "[Install]\n"
                f"WantedBy={wanted_by}\n",
                encoding="utf-8",
            )
            if shutil.which("systemctl"):
                _run_cmd([*systemctl_prefix, "daemon-reload"])
                _run_cmd([*systemctl_prefix, "enable", "antimateri.service"])
        else:
            if target.exists() and shutil.which("systemctl"):
                _run_cmd([*systemctl_prefix, "disable", "antimateri.service"])
            if target.exists():
                target.unlink()
            if shutil.which("systemctl"):
                _run_cmd([*systemctl_prefix, "daemon-reload"])
        return get_autostart_status()

    if enabled:
        target.parent.mkdir(parents=True, exist_ok=True)
        args_str = " ".join(f'"{a}"' for a in _backend_program_args(base_dir, mode))
        target.write_text(
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Antimateri\n"
            f"Exec=env ANTIMATERI_HOME={base_dir} {args_str}\n"
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n",
            encoding="utf-8",
        )
    elif target.exists():
        target.unlink()
    return get_autostart_status()
