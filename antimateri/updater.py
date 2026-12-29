"""Cross-platform auto-update manager backed by GitHub Releases + SHA-256 verification."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import ssl
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from antimateri import __version__, platform_mac

GITHUB_REPO = "moesstudio/antimateri"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CHECK_CACHE_SECONDS = 15 * 60


def build_ssl_context() -> ssl.SSLContext:
    """Create an SSLContext using bundled certifi CA certs with OS CA-bundle fallbacks."""
    try:
        import certifi

        ca_file = certifi.where()
        if ca_file and Path(ca_file).is_file():
            return ssl.create_default_context(cafile=ca_file)
    except Exception:
        pass
    for candidate in (
        "/etc/ssl/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/pki/tls/certs/ca-bundle.crt",
    ):
        if Path(candidate).is_file():
            try:
                return ssl.create_default_context(cafile=candidate)
            except Exception:
                continue
    return ssl.create_default_context()


def parse_version(version: str) -> tuple[int, ...]:
    """Parse a semantic version tag like 'v0.1.2' into an integer tuple."""
    cleaned = version.strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums[:4])


def is_newer_version(latest: str, current: str) -> bool:
    """Return True when latest is strictly greater than current."""
    a = list(parse_version(latest))
    b = list(parse_version(current))
    width = max(len(a), len(b))
    a.extend([0] * (width - len(a)))
    b.extend([0] * (width - len(b)))
    return tuple(a) > tuple(b)


def _normalize_arch(machine: str) -> str:
    m = machine.strip().lower()
    if m in {"arm64", "aarch64"}:
        return "arm64"
    if m in {"x86_64", "amd64", "x64", "i386", "i686"}:
        return "x64"
    return m


def select_release_asset(
    assets: list[dict[str, Any]],
    system: str | None = None,
    machine: str | None = None,
    prefer_deb: bool | None = None,
) -> dict[str, Any] | None:
    """Pick the best installer asset matching the target OS and CPU architecture."""
    os_name = (system or platform.system()).strip()
    arch = _normalize_arch(machine or platform.machine())

    if os_name == "Windows":
        if arch == "arm64":
            preferred = ("arm64-setup.exe", "arm64_en-US.msi")
        else:
            preferred = ("x64-setup.exe", "x64_en-US.msi")
    elif os_name == "Darwin":
        if arch == "arm64":
            preferred = ("aarch64.dmg",)
        else:
            preferred = ("x64.dmg",)
    else:
        # Linux
        if prefer_deb is None and system is None and platform.system() == "Linux" and not os.environ.get("APPIMAGE"):
            prefer_deb = (
                Path("/usr/bin/antimateri-backend").is_file()
                or Path("/usr/bin/antimateri-desktop").is_file()
                or Path("/etc/debian_version").is_file()
            )
        if prefer_deb:
            preferred = ("arm64.deb", "aarch64.AppImage") if arch == "arm64" else ("amd64.deb", "amd64.AppImage")
        elif arch == "arm64":
            preferred = ("aarch64.AppImage", "arm64.deb")
        else:
            preferred = ("amd64.AppImage", "amd64.deb")

    for suffix in preferred:
        for asset in assets:
            name = str(asset.get("name") or "")
            if name.endswith(suffix):
                return asset
    return None


def verify_sha256(file_path: Path, expected_digest: str | None) -> bool:
    """Verify file SHA-256 against GitHub's 'sha256:<hex>' digest when provided."""
    if not expected_digest:
        return True
    cleaned = expected_digest.strip().lower()
    if cleaned.startswith("sha256:"):
        cleaned = cleaned[7:].strip()
    if not cleaned:
        return True
    digest = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == cleaned


def _finalize_download(
    part_path: Path, dest_path: Path, retries: int = 10, base_delay: float = 0.25
) -> Path:
    """Move temp download into final path, retrying past Windows Defender scan locks."""
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            part_path.replace(dest_path)
            return dest_path
        except (PermissionError, OSError) as exc:
            last_exc = exc
            time.sleep(min(base_delay * (attempt + 1), 1.5))

    fallback = dest_path.with_name(f"{dest_path.stem}-{int(time.time())}{dest_path.suffix}")
    try:
        part_path.replace(fallback)
        return fallback
    except (PermissionError, OSError):
        try:
            shutil.copy2(part_path, fallback)
        except Exception as exc:
            raise last_exc or exc
        try:
            part_path.unlink()
        except OSError:
            pass
        return fallback


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _build_windows_silent_update_script(
    installer_path: Path, install_dir: Path, app_exe: Path
) -> str:
    """Build a detached PowerShell script that closes, silently updates, and reopens Antimateri."""
    inst_lit = _ps_quote(str(installer_path))
    dir_lit = _ps_quote(str(install_dir))
    exe_lit = _ps_quote(str(app_exe))
    is_msi = installer_path.suffix.lower() == ".msi"
    if is_msi:
        run_block = (
            "$p = Start-Process -FilePath 'msiexec.exe' "
            "-ArgumentList @('/i', $installer, '/qn', '/norestart') "
            "-Wait -PassThru -WindowStyle Hidden"
        )
    else:
        run_block = (
            "$p = Start-Process -FilePath $installer "
            "-ArgumentList '/S' "
            "-Wait -PassThru -WindowStyle Hidden"
        )
    return (
        "$ErrorActionPreference = 'SilentlyContinue'\n"
        f"$installer = {inst_lit}\n"
        f"$installDir = {dir_lit}\n"
        f"$appExe = {exe_lit}\n"
        "$logFile = Join-Path (Split-Path -Parent $installer) 'update.log'\n"
        "function Log([string]$m) { Add-Content -LiteralPath $logFile -Value (\"[{0}] {1}\" -f (Get-Date -Format 'u'), $m) }\n"
        "Log \"Starting silent update with $installer (installDir=$installDir)\"\n"
        "Start-Sleep -Milliseconds 2000\n"
        "Get-Process -Name 'Antimateri','antimateri-desktop','antimateri-backend' -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID } | Stop-Process -Force -ErrorAction SilentlyContinue\n"
        "Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID -and $_.Path -and $_.Path.StartsWith($installDir, [System.StringComparison]::OrdinalIgnoreCase) } | Stop-Process -Force -ErrorAction SilentlyContinue\n"
        "$deadline = (Get-Date).AddSeconds(8)\n"
        "while ((Get-Date) -lt $deadline) {\n"
        "  $alive = Get-Process -Name 'Antimateri','antimateri-desktop','antimateri-backend' -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID }\n"
        "  $inDir = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Id -ne $PID -and $_.Path -and $_.Path.StartsWith($installDir, [System.StringComparison]::OrdinalIgnoreCase) }\n"
        "  if (-not $alive -and -not $inDir) { break }\n"
        "  Start-Sleep -Milliseconds 250\n"
        "}\n"
        "Log 'Processes stopped; launching installer'\n"
        f"{run_block}\n"
        "Log \"Installer exited with code $($p.ExitCode)\"\n"
        "Start-Sleep -Milliseconds 1000\n"
        "$candidates = @(\n"
        "  $appExe,\n"
        "  (Join-Path $installDir 'Antimateri.exe'),\n"
        "  (Join-Path $installDir 'antimateri-desktop.exe'),\n"
        "  (Join-Path $env:LOCALAPPDATA 'Antimateri\\Antimateri.exe'),\n"
        "  (Join-Path $env:LOCALAPPDATA 'Antimateri\\antimateri-desktop.exe')\n"
        ")\n"
        "$launched = $false\n"
        "foreach ($cand in $candidates) {\n"
        "  if ($cand -and (Test-Path -LiteralPath $cand)) {\n"
        "    Start-Process -FilePath $cand\n"
        "    Log \"Relaunched $cand\"\n"
        "    $launched = $true\n"
        "    break\n"
        "  }\n"
        "}\n"
        "if (-not $launched) { Log 'WARNING: No app executable found to relaunch' }\n"
        "Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue\n"
        "Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue\n"
    )


class UpdateManager:
    """Manages checking, downloading, verifying, and launching OS-native updates."""

    def __init__(
        self,
        base_dir: Path,
        current_version: str = __version__,
        releases_url: str = RELEASES_API_URL,
    ) -> None:
        self.base_dir = base_dir
        self.current_version = current_version
        self.releases_url = releases_url
        self._lock = threading.Lock()
        self._last_check_ts: float = 0.0
        self._worker: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "status": "idle",
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "release_url": f"https://github.com/{GITHUB_REPO}/releases",
            "release_notes": "",
            "asset_name": None,
            "download_url": None,
            "expected_sha256": None,
            "progress_percent": 0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "installer_path": None,
            "message": "",
            "checked_at": None,
            "packaged": bool(getattr(sys, "frozen", False)),
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _update_state(self, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            self._state.update(kwargs)
            return dict(self._state)

    def check_for_updates(self, force: bool = False) -> dict[str, Any]:
        """Check GitHub Releases latest endpoint with 15-minute caching."""
        now = time.time()
        with self._lock:
            busy = self._state["status"] in {"downloading", "installing"}
            cached = not force and self._last_check_ts > 0 and (now - self._last_check_ts) < CHECK_CACHE_SECONDS
            if busy or cached:
                return dict(self._state)

        self._update_state(status="checking", message="Checking for updates...")
        req = urllib.request.Request(
            self.releases_url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"Antimateri/{self.current_version}",
            },
        )
        try:
            with urllib.request.urlopen(
                req, timeout=10, context=build_ssl_context()
            ) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
            return self._update_state(
                status="error",
                message=f"Could not check updates: {exc}",
                checked_at=datetime.now(timezone.utc).isoformat(),
            )

        tag_name = str(data.get("tag_name") or "").strip()
        latest_version = tag_name.lstrip("vV") or self.current_version
        release_url = str(data.get("html_url") or f"https://github.com/{GITHUB_REPO}/releases")
        release_notes = str(data.get("body") or "").strip()
        assets = data.get("assets") if isinstance(data.get("assets"), list) else []
        matched = select_release_asset(assets)
        available = is_newer_version(latest_version, self.current_version)

        asset_name = str(matched.get("name")) if matched and matched.get("name") else None
        download_url = (
            str(matched.get("browser_download_url"))
            if matched and matched.get("browser_download_url")
            else None
        )
        expected_sha256 = str(matched.get("digest")) if matched and matched.get("digest") else None

        self._last_check_ts = now
        if available and download_url:
            status = "available"
            message = f"Antimateri v{latest_version} is available."
        elif available and not download_url:
            status = "available"
            message = f"Antimateri v{latest_version} is available (open release page to download)."
        else:
            status = "up_to_date"
            message = f"You are on the latest version (v{self.current_version})."

        return self._update_state(
            status=status,
            latest_version=latest_version,
            update_available=available,
            release_url=release_url,
            release_notes=release_notes[:2000],
            asset_name=asset_name,
            download_url=download_url,
            expected_sha256=expected_sha256,
            progress_percent=0,
            downloaded_bytes=0,
            total_bytes=int(matched.get("size") or 0) if matched else 0,
            message=message,
            checked_at=datetime.now(timezone.utc).isoformat(),
        )

    def start_install(self) -> dict[str, Any]:
        """Download, verify, and launch the installer for the latest release."""
        with self._lock:
            if self._state["status"] in {"downloading", "installing"}:
                return dict(self._state)

        state = self.get_status()
        if not state.get("update_available") or not state.get("download_url"):
            state = self.check_for_updates(force=True)
        if not state.get("update_available"):
            return state
        if not state.get("download_url") or not state.get("asset_name"):
            return self._update_state(
                status="error",
                message="No compatible installer asset found for this platform.",
            )

        self._update_state(
            status="downloading",
            progress_percent=0,
            downloaded_bytes=0,
            message=f"Downloading {state['asset_name']}...",
        )
        worker = threading.Thread(
            target=self._download_and_install,
            args=(
                str(state["asset_name"]),
                str(state["download_url"]),
                state.get("expected_sha256"),
                int(state.get("total_bytes") or 0),
            ),
            daemon=True,
        )
        self._worker = worker
        worker.start()
        return self.get_status()

    def _download_and_install(
        self,
        asset_name: str,
        download_url: str,
        expected_sha256: str | None,
        known_total: int,
    ) -> None:
        updates_dir = self.base_dir / "updates"
        updates_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(asset_name).name
        dest_path = updates_dir / safe_name
        part_path = updates_dir / f".download-{int(time.time() * 1000)}.tmp"

        req = urllib.request.Request(
            download_url,
            headers={"User-Agent": f"Antimateri/{self.current_version}"},
        )
        try:
            with (
                urllib.request.urlopen(
                    req, timeout=60, context=build_ssl_context()
                ) as resp,
                part_path.open("wb") as fh,
            ):
                header_len = resp.headers.get("Content-Length")
                total_bytes = int(header_len) if header_len and header_len.isdigit() else known_total
                downloaded = 0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    downloaded += len(chunk)
                    pct = int((downloaded * 100) / total_bytes) if total_bytes > 0 else 0
                    self._update_state(
                        downloaded_bytes=downloaded,
                        total_bytes=total_bytes,
                        progress_percent=min(pct, 99),
                        message=f"Downloading {safe_name} ({min(pct, 99)}%)...",
                    )
            dest_path = _finalize_download(part_path, dest_path)
        except Exception as exc:
            try:
                if part_path.exists():
                    part_path.unlink()
            except OSError:
                pass
            self._update_state(status="error", message=f"Download failed: {exc}")
            return

        self._update_state(
            status="installing",
            progress_percent=100,
            installer_path=str(dest_path),
            message="Verifying SHA-256 checksum...",
        )
        if not verify_sha256(dest_path, expected_sha256):
            try:
                dest_path.unlink()
            except OSError:
                pass
            self._update_state(
                status="error",
                installer_path=None,
                message="SHA-256 verification failed. Update aborted for safety.",
            )
            return

        try:
            msg = self._launch_installer(dest_path, updates_dir=updates_dir)
            self._update_state(status="ready", message=msg)
        except Exception as exc:
            self._update_state(
                status="error",
                message=f"Downloaded to {dest_path}, but failed to launch installer: {exc}",
            )

    @staticmethod
    def _launch_installer(installer_path: Path, updates_dir: Path | None = None) -> str:
        system = platform.system()
        target_dir = updates_dir or installer_path.parent
        if system == "Windows":
            if getattr(sys, "frozen", False):
                install_dir = Path(sys.executable).resolve().parent
            else:
                local_appdata = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
                install_dir = Path(local_appdata) / "Antimateri"
            app_exe = install_dir / "Antimateri.exe"
            script_path = target_dir / "apply-update.ps1"
            script_path.write_text(
                _build_windows_silent_update_script(installer_path, install_dir, app_exe),
                encoding="utf-8",
            )
            creationflags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            )
            ps = shutil.which("powershell") or "powershell.exe"
            subprocess.Popen(
                [
                    ps,
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-WindowStyle",
                    "Hidden",
                    "-File",
                    str(script_path),
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                creationflags=creationflags,
            )
            return "Installing update silently in the background. Antimateri will close and reopen automatically."

        if system == "Darwin":
            if installer_path.suffix.lower() == ".dmg" and shutil.which("hdiutil"):
                attach = subprocess.run(
                    ["hdiutil", "attach", str(installer_path), "-nobrowse", "-quiet", "-plist"],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if attach.returncode == 0 and attach.stdout:
                    plist = plistlib.loads(attach.stdout)
                    mount_point = None
                    for entity in plist.get("system-entities", []):
                        mp = entity.get("mount-point")
                        if mp:
                            mount_point = Path(mp)
                            break
                    if mount_point is not None:
                        src_app = mount_point / "Antimateri.app"
                        apps_dir = Path("/Applications")
                        if src_app.is_dir() and os.access(apps_dir, os.W_OK):
                            script = (
                                'sleep 1.5; '
                                'osascript -e \'quit app "Antimateri"\' >/dev/null 2>&1 || true; '
                                'pkill -x antimateri-backend >/dev/null 2>&1 || true; '
                                'sleep 0.5; '
                                'rm -rf /Applications/Antimateri.app && '
                                'ditto "$1" /Applications/Antimateri.app; '
                                'hdiutil detach "$2" -quiet >/dev/null 2>&1 || true; '
                                'rm -f "$3" >/dev/null 2>&1 || true; '
                                'open -a /Applications/Antimateri.app'
                            )
                            subprocess.Popen(
                                ["/bin/sh", "-c", script, "_", str(src_app), str(mount_point), str(installer_path)],
                                start_new_session=True,
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                            )
                            return "Installing update silently. Antimateri will close and reopen automatically."
            platform_mac.open_app(str(installer_path))
            return f"Opened update image: {installer_path.name}"

        # Linux
        appimage_env = os.environ.get("APPIMAGE")
        if appimage_env and installer_path.name.endswith(".AppImage"):
            target = Path(appimage_env)
            if os.access(target.parent, os.W_OK):
                staged = target.with_suffix(".AppImage.new")
                shutil.copy2(installer_path, staged)
                staged.chmod(staged.stat().st_mode | stat.S_IEXEC)
                script = (
                    'sleep 1.5; '
                    'pkill -x antimateri-desktop >/dev/null 2>&1 || true; '
                    'pkill -x antimateri-backend >/dev/null 2>&1 || true; '
                    'sleep 0.5; '
                    'mv -f "$1" "$2"; '
                    'rm -f "$3" >/dev/null 2>&1 || true; '
                    '"$2" >/dev/null 2>&1 &'
                )
                subprocess.Popen(
                    ["/bin/sh", "-c", script, "_", str(staged), str(target), str(installer_path)],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return "Installing AppImage update silently. Antimateri will reopen automatically."
        if installer_path.suffix.lower() == ".deb":
            if getattr(os, "geteuid", lambda: 1)() == 0 and shutil.which("dpkg"):
                script = (
                    'sleep 1.5; '
                    'pkill -x antimateri-backend >/dev/null 2>&1 || true; '
                    'pkill -x antimateri-desktop >/dev/null 2>&1 || true; '
                    'sleep 0.5; '
                    'dpkg -i "$1" >/dev/null 2>&1 || true; '
                    'rm -f "$1" >/dev/null 2>&1 || true; '
                    'if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet antimateri.service; then '
                    'systemctl restart antimateri.service >/dev/null 2>&1 || true; '
                    'fi'
                )
                subprocess.Popen(
                    ["/bin/sh", "-c", script, "_", str(installer_path)],
                    start_new_session=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                return "Installing .deb update silently in the background..."
            if not platform_mac.is_headless_linux() and shutil.which("xdg-open"):
                platform_mac.open_app(str(installer_path.parent))
                return f"Update downloaded to {installer_path}."
            return f"Update downloaded to {installer_path}. Install with: sudo dpkg -i '{installer_path}'"
        if not platform_mac.is_headless_linux() and shutil.which("xdg-open"):
            platform_mac.open_app(str(installer_path.parent))
        return f"Update downloaded to {installer_path}."
