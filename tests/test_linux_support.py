"""Tests for Linux/Debian headless server support and trusted admin auto-unlock."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from antimateri import platform_mac
from antimateri.admin import _is_trusted_admin_client, create_admin_app
from antimateri.config import AppConfig, load_config, save_config
from antimateri.security import ApprovalQueue, AuditLogger, PathGuard, SecurityError
from antimateri.server import _is_allowed_host
from antimateri.tools import RuntimeContext
from antimateri.tools import browser as browser_mod
from antimateri.tools.shell import run_shell_impl
from antimateri.tunnel import TunnelManager
from antimateri.updater import UpdateManager, select_release_asset


def _make_ctx(tmp_path: Path, **cfg_kwargs) -> RuntimeContext:
    cfg = AppConfig(allowed_paths=[str(tmp_path)], **cfg_kwargs)
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=tmp_path / "logs" / "audit.jsonl"),
        base_dir=tmp_path,
    )


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("[::1]", True),
        ("100.122.213.34", True),
        ("fd7a:115c:a1e0::1", True),
        ("::ffff:100.122.213.34", True),
        ("8.8.8.8", False),
        ("192.168.1.50", False),
        ("testclient", False),
        ("", False),
        (None, False),
    ],
)
def test_is_trusted_admin_client(host: str | None, expected: bool) -> None:
    assert _is_trusted_admin_client(host) is expected


def test_admin_auth_bootstrap_trusted_untrusted_csrf_and_disabled(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    tm = TunnelManager(base_dir=tmp_path)
    app = create_admin_app(ctx, "adm-secret", tm, tmp_path)

    trusted_client = TestClient(app, client=("100.122.213.34", 50000))
    resp = trusted_client.get("/api/auth/bootstrap")
    assert resp.status_code == 200
    assert resp.json() == {"auto_unlock": True, "admin_token": "adm-secret"}
    assert resp.headers.get("cache-control") == "no-store"

    # Cross-site and cross-origin requests must be rejected with 403
    assert (
        trusted_client.get("/api/auth/bootstrap", headers={"Sec-Fetch-Site": "cross-site"}).status_code
        == 403
    )
    assert (
        trusted_client.get("/api/auth/bootstrap", headers={"Origin": "https://evil.example"}).status_code
        == 403
    )

    # Untrusted public IP must not receive the admin token
    untrusted_client = TestClient(app, client=("8.8.8.8", 50000))
    resp_untrusted = untrusted_client.get("/api/auth/bootstrap")
    assert resp_untrusted.status_code == 200
    assert resp_untrusted.json() == {"auto_unlock": False}

    # Explicit opt-out disables auto-unlock even for trusted loopback/Tailscale clients
    ctx_off = _make_ctx(tmp_path, admin_auto_unlock=False)
    app_off = create_admin_app(ctx_off, "adm-secret", tm, tmp_path)
    off_client = TestClient(app_off, client=("127.0.0.1", 50000))
    resp_off = off_client.get("/api/auth/bootstrap")
    assert resp_off.status_code == 200
    assert resp_off.json() == {"auto_unlock": False}


def test_server_is_allowed_host_tailscale_ip() -> None:
    assert _is_allowed_host("100.122.213.34:8767") is True
    assert _is_allowed_host("[fd7a:115c:a1e0::1]:8767") is True
    assert _is_allowed_host("8.8.8.8:8767") is False


def test_read_linux_distro_parses_pretty_name(tmp_path: Path) -> None:
    os_release = tmp_path / "os-release"
    os_release.write_text(
        'NAME="Debian GNU/Linux"\nPRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\n',
        encoding="utf-8",
    )
    assert platform_mac._read_linux_distro(os_release) == "Debian GNU/Linux 12 (bookworm)"


def test_headless_linux_clipboard_and_open_app_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platform_mac.platform, "system", lambda: "Linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    assert platform_mac.is_headless_linux() is True
    with pytest.raises(RuntimeError, match="headless Linux"):
        platform_mac.clipboard_get()
    with pytest.raises(RuntimeError, match="headless Linux"):
        platform_mac.clipboard_set("hello")
    with pytest.raises(RuntimeError, match="headless Linux"):
        platform_mac.open_app("https://example.com")


def test_headless_linux_browser_login_and_root_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_mod.platform, "system", lambda: "Linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    with pytest.raises(RuntimeError, match="desktop display"):
        browser_mod.launch_manual_login_browser(tmp_path, url="https://accounts.google.com")


@pytest.mark.asyncio
async def test_headless_linux_browser_session_forces_headless_and_no_sandbox(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(browser_mod.platform, "system", lambda: "Linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(browser_mod.os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(browser_mod, "detect_system_browser", lambda preferred="auto": (None, "playwright-chromium"))

    captured_kwargs: dict = {}

    class FakePage:
        def is_closed(self) -> bool:
            return False

    class FakeContext:
        pages = [FakePage()]

        async def close(self) -> None:
            pass

    class FakeChromium:
        async def launch_persistent_context(self, profile_dir: str, **kwargs):
            captured_kwargs.update(kwargs)
            return FakeContext()

    class FakePW:
        chromium = FakeChromium()

        async def stop(self) -> None:
            pass

    class FakeStarter:
        async def start(self) -> FakePW:
            return FakePW()

    with patch("playwright.async_api.async_playwright", return_value=FakeStarter()):
        sess = browser_mod.BrowserSession(base_dir=tmp_path)
        await sess._ensure_persistent_page(headless=False)
        await sess.close()

    assert captured_kwargs["headless"] is True
    assert "--no-sandbox" in captured_kwargs["args"]
    assert "--disable-setuid-sandbox" in captured_kwargs["args"]


def test_updater_linux_prefers_deb_and_headless_deb_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assets = [
        {"name": "Antimateri_0.2.3_amd64.AppImage", "browser_download_url": "https://example/x64.AppImage"},
        {"name": "Antimateri_0.2.3_amd64.deb", "browser_download_url": "https://example/x64.deb"},
        {"name": "Antimateri_0.2.3_aarch64.AppImage", "browser_download_url": "https://example/arm64.AppImage"},
        {"name": "Antimateri_0.2.3_arm64.deb", "browser_download_url": "https://example/arm64.deb"},
    ]
    assert select_release_asset(assets, system="Linux", machine="x86_64", prefer_deb=True)["name"] == "Antimateri_0.2.3_amd64.deb"
    assert select_release_asset(assets, system="Linux", machine="aarch64", prefer_deb=True)["name"] == "Antimateri_0.2.3_arm64.deb"

    monkeypatch.setattr("antimateri.updater.platform.system", lambda: "Linux")
    monkeypatch.setattr("antimateri.updater.os.geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(platform_mac, "is_headless_linux", lambda: True)
    deb_file = tmp_path / "Antimateri_0.2.3_amd64.deb"
    deb_file.write_bytes(b"deb")
    with patch.object(platform_mac, "open_app") as mock_open:
        msg = UpdateManager._launch_installer(deb_file)
    mock_open.assert_not_called()
    assert "sudo dpkg -i" in msg


@pytest.mark.asyncio
async def test_run_shell_picks_existing_allowed_path(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    existing = tmp_path / "real-dir"
    existing.mkdir()
    cfg = AppConfig(allowed_paths=[str(missing), str(existing)], access_scope="project_folders")
    ctx = RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=tmp_path / "logs" / "audit.jsonl"),
        base_dir=tmp_path,
    )
    res = await run_shell_impl(ctx, "pwd")
    assert res["exit_code"] == 0
    assert Path(res["cwd"]).resolve() == existing.resolve()


def test_linux_systemd_user_autostart_unit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    service_path = tmp_path / "antimateri.service"
    monkeypatch.setattr(platform_mac.platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform_mac, "is_headless_linux", lambda: True)
    monkeypatch.setattr(platform_mac, "LINUX_SYSTEMD_USER_PATH", service_path)
    monkeypatch.setattr(platform_mac.os, "geteuid", lambda: 1000, raising=False)
    monkeypatch.setattr(platform_mac, "_linux_autostart_mode", lambda: ("systemd_user", service_path))
    monkeypatch.setattr(platform_mac.shutil, "which", lambda name: "/usr/bin/systemctl" if name == "systemctl" else None)

    with patch.object(platform_mac, "_run_cmd", return_value=MagicMock(returncode=0)) as mock_cmd:
        st_on = platform_mac.set_autostart(True, base_dir=tmp_path, mode="cloudflare")
        assert st_on["enabled"] is True
        content = service_path.read_text(encoding="utf-8")
        assert "[Unit]" in content
        assert f"WorkingDirectory={tmp_path}" in content
        assert "WantedBy=default.target" in content
        mock_cmd.assert_any_call(["systemctl", "--user", "daemon-reload"])
        mock_cmd.assert_any_call(["systemctl", "--user", "enable", "antimateri.service"])

        st_off = platform_mac.set_autostart(False, base_dir=tmp_path, mode="cloudflare")
        assert st_off["enabled"] is False
        assert not service_path.exists()


def test_load_config_auto_heals_missing_desktop_defaults_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    cfg_dir = tmp_path / "app"
    cfg_dir.mkdir()
    save_config(AppConfig(allowed_paths=["~/Documents", "~/Desktop"]), cfg_dir)

    healed = load_config(cfg_dir)
    assert healed.allowed_paths == ["~"]

    # Custom allowed_paths must be preserved even if they do not exist yet
    custom_dir = tmp_path / "custom-app"
    custom_dir.mkdir()
    save_config(AppConfig(allowed_paths=["/srv/nas/media"]), custom_dir)
    kept = load_config(custom_dir)
    assert kept.allowed_paths == ["/srv/nas/media"]


def test_read_linux_cpu_model_and_parse_lsblk_disks(tmp_path: Path) -> None:
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text(
        "processor\t: 0\n"
        "vendor_id\t: GenuineIntel\n"
        "model name\t: Intel(R) N100\n",
        encoding="utf-8",
    )
    assert platform_mac._read_linux_cpu_model(cpuinfo) == "Intel(R) N100"

    lsblk_json = """
    {
      "blockdevices": [
        {"name": "nvme0n1", "model": "WD Blue SN580", "size": "500G", "type": "disk", "tran": "nvme", "rota": false},
        {"name": "sda", "model": "WDC WD40EFPX", "size": "3.6T", "type": "disk", "tran": "sata", "rota": true},
        {"name": "loop0", "model": null, "size": "63M", "type": "loop", "tran": null, "rota": false}
      ]
    }
    """
    disks = platform_mac._parse_lsblk_disks(lsblk_json)
    assert len(disks) == 2
    assert disks[0] == {
        "name": "nvme0n1",
        "model": "WD Blue SN580",
        "size": "500G",
        "type": "disk",
        "transport": "nvme",
        "media": "SSD",
    }
    assert disks[1] == {
        "name": "sda",
        "model": "WDC WD40EFPX",
        "size": "3.6T",
        "type": "disk",
        "transport": "sata",
        "media": "HDD",
    }


def test_path_guard_error_lists_allowed_roots(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    guard = PathGuard("project_folders", [str(allowed)])
    with pytest.raises(SecurityError, match="Allowed roots:"):
        guard.resolve(str(outside))
