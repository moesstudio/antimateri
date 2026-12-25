"""Tests for cross-platform Windows fixes and GitHub Releases auto-updater."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from antimateri.admin import create_admin_app
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger
from antimateri.tools import RuntimeContext, gui_mac
from antimateri.tunnel import TunnelManager
from antimateri.updater import (
    UpdateManager,
    _build_windows_silent_update_script,
    _finalize_download,
    build_ssl_context,
    is_newer_version,
    parse_version,
    select_release_asset,
    verify_sha256,
)

SAMPLE_ASSETS = [
    {"name": "Antimateri_0.2.0_aarch64.dmg", "browser_download_url": "https://example/arm.dmg"},
    {"name": "Antimateri_0.2.0_x64.dmg", "browser_download_url": "https://example/x64.dmg"},
    {"name": "Antimateri_0.2.0_x64-setup.exe", "browser_download_url": "https://example/x64.exe"},
    {"name": "Antimateri_0.2.0_x64_en-US.msi", "browser_download_url": "https://example/x64.msi"},
    {"name": "Antimateri_0.2.0_arm64-setup.exe", "browser_download_url": "https://example/arm64.exe"},
    {"name": "Antimateri_0.2.0_arm64_en-US.msi", "browser_download_url": "https://example/arm64.msi"},
    {"name": "Antimateri_0.2.0_amd64.AppImage", "browser_download_url": "https://example/x64.AppImage"},
    {"name": "Antimateri_0.2.0_amd64.deb", "browser_download_url": "https://example/x64.deb"},
    {"name": "Antimateri_0.2.0_aarch64.AppImage", "browser_download_url": "https://example/arm64.AppImage"},
    {"name": "Antimateri_0.2.0_arm64.deb", "browser_download_url": "https://example/arm64.deb"},
]


def _make_ctx(tmp_path: Path) -> RuntimeContext:
    cfg = AppConfig(allowed_paths=[str(tmp_path)], access_scope="project_folders")
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=tmp_path / "logs" / "audit.jsonl"),
        base_dir=tmp_path,
    )


def test_version_parsing_and_comparison() -> None:
    assert parse_version("v0.1.2") == (0, 1, 2)
    assert parse_version("1.2.3") == (1, 2, 3)
    assert is_newer_version("v0.1.2", "0.1.1") is True
    assert is_newer_version("0.2.0", "0.1.9") is True
    assert is_newer_version("v0.1.1", "0.1.1") is False
    assert is_newer_version("0.1.0", "0.1.1") is False


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("Windows", "AMD64", "Antimateri_0.2.0_x64-setup.exe"),
        ("Windows", "ARM64", "Antimateri_0.2.0_arm64-setup.exe"),
        ("Darwin", "arm64", "Antimateri_0.2.0_aarch64.dmg"),
        ("Darwin", "x86_64", "Antimateri_0.2.0_x64.dmg"),
        ("Linux", "x86_64", "Antimateri_0.2.0_amd64.AppImage"),
        ("Linux", "aarch64", "Antimateri_0.2.0_aarch64.AppImage"),
    ],
)
def test_select_release_asset_all_platforms(system: str, machine: str, expected: str) -> None:
    asset = select_release_asset(SAMPLE_ASSETS, system=system, machine=machine)
    assert asset is not None
    assert asset["name"] == expected


def test_verify_sha256(tmp_path: Path) -> None:
    sample = tmp_path / "installer.exe"
    payload = b"antimateri-binary-test"
    sample.write_bytes(payload)
    expected = "sha256:" + hashlib.sha256(payload).hexdigest()

    assert verify_sha256(sample, expected) is True
    assert verify_sha256(sample, None) is True
    assert verify_sha256(sample, "sha256:0000") is False


def test_update_manager_check_mocked(tmp_path: Path) -> None:
    payload = json.dumps(
        {
            "tag_name": "v0.2.0",
            "html_url": "https://github.com/moesstudio/antimateri/releases/tag/v0.2.0",
            "body": "Bug fixes and improvements",
            "assets": SAMPLE_ASSETS,
        }
    ).encode("utf-8")

    fake_resp = MagicMock()
    fake_resp.__enter__.return_value = io.BytesIO(payload)
    fake_resp.__exit__.return_value = False

    mgr = UpdateManager(base_dir=tmp_path, current_version="0.1.2")
    with patch("urllib.request.urlopen", return_value=fake_resp):
        status = mgr.check_for_updates(force=True)

    assert status["status"] == "available"
    assert status["update_available"] is True
    assert status["latest_version"] == "0.2.0"
    assert status["download_url"] is not None


async def test_admin_update_endpoints(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    tm = TunnelManager(base_dir=tmp_path)
    upd = UpdateManager(base_dir=tmp_path, current_version="0.1.2")
    app = create_admin_app(ctx, "secret-admin", tm, tmp_path, update_manager=upd)

    payload = json.dumps(
        {
            "tag_name": "v0.1.2",
            "html_url": "https://github.com/moesstudio/antimateri/releases/tag/v0.1.2",
            "body": "Current release",
            "assets": SAMPLE_ASSETS,
        }
    ).encode("utf-8")
    fake_resp = MagicMock()
    fake_resp.__enter__.return_value = io.BytesIO(payload)
    fake_resp.__exit__.return_value = False

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_unauth = await client.get("/api/update/status")
        assert r_unauth.status_code == 401

        headers = {"X-Admin-Token": "secret-admin"}
        r_status = await client.get("/api/update/status", headers=headers)
        assert r_status.status_code == 200
        assert r_status.json()["current_version"] == "0.1.2"

        with patch("urllib.request.urlopen", return_value=fake_resp):
            r_check = await client.post("/api/update/check", headers=headers)
        assert r_check.status_code == 200
        assert r_check.json()["status"] == "up_to_date"
        assert r_check.json()["update_available"] is False


def test_tunnel_windows_tailscale_missing_message(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    with (
        patch("antimateri.tunnel.TunnelManager._find_tailscale", return_value=None),
        patch("antimateri.tunnel.platform.system", return_value="Windows"),
    ):
        st = tm.start(mode="tailscale")

    assert st.active is False
    assert "Windows" in st.message
    assert st.action_url == "https://tailscale.com/download"
    assert st.action_label == "Download Tailscale"


def test_tunnel_tailscale_finds_windows_install_path(tmp_path: Path) -> None:
    fake_exe = tmp_path / "Tailscale" / "tailscale.exe"
    fake_exe.parent.mkdir(parents=True)
    fake_exe.write_text("", encoding="utf-8")

    with (
        patch("antimateri.tunnel.shutil.which", return_value=None),
        patch("antimateri.tunnel.platform.system", return_value="Windows"),
        patch.dict("os.environ", {"ProgramFiles": str(tmp_path)}, clear=False),
    ):
        found = TunnelManager._find_tailscale()
    assert found == str(fake_exe)


def test_tunnel_tailscale_extracts_approval_url_on_nonzero_exit(tmp_path: Path) -> None:
    tm = TunnelManager(base_dir=tmp_path)
    approval = "https://login.tailscale.com/f/funnel?node=abc123"
    fake_res = subprocess.CompletedProcess(
        args=["tailscale", "funnel", "--bg", "8767"],
        returncode=1,
        stdout="",
        stderr=f"Funnel is not enabled. Visit {approval}.",
    )
    with (
        patch("antimateri.tunnel.TunnelManager._find_tailscale", return_value="tailscale"),
        patch("antimateri.tunnel.subprocess.run", return_value=fake_res),
    ):
        st = tm.start(mode="tailscale")

    assert st.active is False
    assert st.action_url == approval
    assert st.action_label == "Enable Tailscale Funnel (1x)"


def test_gui_windows_dispatch_mocked(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    fake_list = subprocess.CompletedProcess(args=[], returncode=0, stdout="explorer\nchrome\n", stderr="")
    fake_ok = subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    with (
        patch("antimateri.tools.gui_mac.platform.system", return_value="Windows"),
        patch("antimateri.tools.gui_mac.shutil.which", return_value="powershell"),
        patch("antimateri.tools.gui_mac.subprocess.run", return_value=fake_list) as mock_run,
    ):
        windows = gui_mac.list_windows_impl()
    assert windows == ["explorer", "chrome"]
    assert "powershell" in mock_run.call_args.args[0][0]

    with (
        patch("antimateri.tools.gui_mac.platform.system", return_value="Windows"),
        patch("antimateri.tools.gui_mac.shutil.which", return_value="powershell"),
        patch("antimateri.tools.gui_mac.subprocess.run", return_value=fake_ok) as mock_focus,
    ):
        msg = gui_mac.focus_app_impl(ctx, "Notepad")
    assert "Notepad" in msg
    assert mock_focus.call_args.kwargs["env"]["ANTIMATERI_TARGET_APP"] == "Notepad"


def test_finalize_download_retries_permission_error(tmp_path: Path) -> None:
    part = tmp_path / ".download-1.tmp"
    dest = tmp_path / "Antimateri_0.1.4_x64-setup.exe"
    part.write_bytes(b"ok")

    real_replace = Path.replace
    attempts = {"n": 0}

    def flaky_replace(self: Path, target: Path) -> Path:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise PermissionError(5, "Access is denied")
        return real_replace(self, target)

    with (
        patch.object(Path, "replace", flaky_replace),
        patch("antimateri.updater.time.sleep"),
    ):
        result = _finalize_download(part, dest, retries=5, base_delay=0.01)

    assert result == dest
    assert dest.read_bytes() == b"ok"
    assert attempts["n"] == 3


def test_finalize_download_falls_back_to_unique_filename(tmp_path: Path) -> None:
    part = tmp_path / ".download-2.tmp"
    dest = tmp_path / "Antimateri_0.1.4_x64-setup.exe"
    part.write_bytes(b"fallback-data")

    real_replace = Path.replace

    def locked_dest_replace(self: Path, target: Path) -> Path:
        if target == dest:
            raise PermissionError(5, "Access is denied")
        return real_replace(self, target)

    with (
        patch.object(Path, "replace", locked_dest_replace),
        patch("antimateri.updater.time.sleep"),
    ):
        result = _finalize_download(part, dest, retries=3, base_delay=0.01)

    assert result != dest
    assert result.suffix == ".exe"
    assert result.read_bytes() == b"fallback-data"


def test_windows_silent_update_script_content(tmp_path: Path) -> None:
    installer = tmp_path / "Antimateri_0.2.2_x64-setup.exe"
    install_dir = tmp_path / "App"
    app_exe = install_dir / "Antimateri.exe"
    script = _build_windows_silent_update_script(installer, install_dir, app_exe)
    assert "'/S'" in script
    assert "Antimateri','antimateri-desktop','antimateri-backend" in script
    assert "update.log" in script
    assert "StartsWith($installDir" in script
    assert "antimateri-desktop.exe" in script
    assert "Remove-Item -LiteralPath $installer" in script


def test_launch_installer_windows_spawns_hidden_powershell(tmp_path: Path) -> None:
    installer = tmp_path / "Antimateri_0.2.2_x64-setup.exe"
    installer.write_bytes(b"exe")
    with (
        patch("antimateri.updater.platform.system", return_value="Windows"),
        patch("antimateri.updater.shutil.which", return_value="powershell.exe"),
        patch("antimateri.updater.subprocess.Popen") as mock_popen,
        patch("antimateri.updater.subprocess.DETACHED_PROCESS", 0x00000008, create=True),
        patch("antimateri.updater.subprocess.CREATE_NO_WINDOW", 0x08000000, create=True),
        patch("antimateri.updater.subprocess.CREATE_NEW_PROCESS_GROUP", 0x00000200, create=True),
    ):
        msg = UpdateManager._launch_installer(installer, updates_dir=tmp_path)
    assert "silently" in msg.lower()
    assert (tmp_path / "apply-update.ps1").is_file()
    cmd = mock_popen.call_args.args[0]
    flags = mock_popen.call_args.kwargs["creationflags"]
    assert "-WindowStyle" in cmd and "Hidden" in cmd
    assert "-File" in cmd
    assert (flags & 0x08000000) != 0
    assert (flags & 0x00000008) == 0


async def test_admin_config_auto_update_toggle(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    tm = TunnelManager(base_dir=tmp_path)
    app = create_admin_app(ctx, "secret-admin", tm, tmp_path)
    headers = {"X-Admin-Token": "secret-admin"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        r_default = await client.get("/api/config", headers=headers)
        assert r_default.status_code == 200
        assert r_default.json()["auto_update"] is True

        r_off = await client.put("/api/config", headers=headers, json={"auto_update": False})
        assert r_off.status_code == 200
        assert r_off.json()["auto_update"] is False
        assert ctx.config.auto_update is False


def test_build_ssl_context_and_check_passes_context(tmp_path: Path) -> None:
    import ssl

    ctx = build_ssl_context()
    assert isinstance(ctx, ssl.SSLContext)

    payload = json.dumps(
        {
            "tag_name": "v0.2.1",
            "html_url": "https://github.com/moesstudio/antimateri/releases/tag/v0.2.1",
            "body": "SSL fix",
            "assets": SAMPLE_ASSETS,
        }
    ).encode("utf-8")
    fake_resp = MagicMock()
    fake_resp.__enter__.return_value = io.BytesIO(payload)
    fake_resp.__exit__.return_value = False

    mgr = UpdateManager(base_dir=tmp_path, current_version="0.2.1")
    with patch("urllib.request.urlopen", return_value=fake_resp) as mock_open:
        mgr.check_for_updates(force=True)
    assert isinstance(mock_open.call_args.kwargs.get("context"), ssl.SSLContext)
