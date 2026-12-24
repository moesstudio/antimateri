"""Tests for persistent system browser detection, CDP attach, and extended browser tools."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from httpx import ASGITransport, AsyncClient

from antimateri.admin import create_admin_app
from antimateri.config import AppConfig
from antimateri.security import ApprovalQueue, AuditLogger, SecurityError
from antimateri.tools import RuntimeContext
from antimateri.tools.browser import (
    BrowserSession,
    detect_system_browser,
    launch_manual_login_browser,
    validate_cdp_url,
)
from antimateri.tunnel import TunnelManager


def _make_ctx(tmp_path: Path) -> RuntimeContext:
    cfg = AppConfig(allowed_paths=[str(tmp_path)], access_scope="project_folders")
    return RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=5),
        audit_logger=AuditLogger(log_file=tmp_path / "logs" / "audit.jsonl"),
        base_dir=tmp_path,
    )


def test_validate_cdp_url() -> None:
    assert validate_cdp_url("http://127.0.0.1:9222") == "http://127.0.0.1:9222"
    assert validate_cdp_url("ws://localhost:9222/devtools/browser/abc") == "ws://localhost:9222/devtools/browser/abc"
    with pytest.raises(SecurityError):
        validate_cdp_url("https://evil.example.com:9222")
    with pytest.raises(SecurityError):
        validate_cdp_url("http://192.168.1.10:9222")


def test_detect_system_browser_override_and_windows_brave(tmp_path: Path) -> None:
    custom = tmp_path / "my-brave.exe"
    custom.write_text("", encoding="utf-8")
    with patch.dict("os.environ", {"ANTIMATERI_BROWSER_PATH": str(custom)}, clear=False):
        exe, label = detect_system_browser()
    assert exe == str(custom)
    assert "my-brave.exe" in label

    win_brave = tmp_path / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"
    win_brave.parent.mkdir(parents=True)
    win_brave.write_text("", encoding="utf-8")
    with (
        patch.dict("os.environ", {"ANTIMATERI_BROWSER_PATH": "", "ProgramFiles": str(tmp_path)}, clear=False),
        patch("antimateri.tools.browser.platform.system", return_value="Windows"),
    ):
        exe2, label2 = detect_system_browser(preferred="auto")
    assert exe2 == str(win_brave)
    assert label2 == "brave"


async def test_persistent_browser_open_and_actions(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    fake_page = AsyncMock()
    fake_page.is_closed = MagicMock(return_value=False)
    fake_page.url = "https://example.com"
    fake_page.title = AsyncMock(return_value="Example")
    fake_page.keyboard = AsyncMock()
    fake_page.mouse = AsyncMock()
    fake_loc = AsyncMock()
    fake_loc.first = fake_loc
    fake_page.locator = MagicMock(return_value=fake_loc)

    fake_context = AsyncMock()
    fake_context.pages = [fake_page]
    fake_context.new_page = AsyncMock(return_value=fake_page)

    fake_pw = MagicMock()
    fake_pw.chromium.launch_persistent_context = AsyncMock(return_value=fake_context)
    fake_pw.stop = AsyncMock()

    fake_cm = MagicMock()
    fake_cm.start = AsyncMock(return_value=fake_pw)

    session = BrowserSession(base_dir=tmp_path)
    with (
        patch("playwright.async_api.async_playwright", return_value=fake_cm),
        patch("antimateri.tools.browser.detect_system_browser", return_value=("/usr/bin/brave", "brave")),
    ):
        res = await session.open("https://example.com", headless=False)
        assert res["browser"] == "brave"
        assert res["mode"] == "persistent"
        call_args = fake_pw.chromium.launch_persistent_context.call_args
        assert call_args.args[0] == str(tmp_path / "browser-profile")
        assert call_args.kwargs["executable_path"] == "/usr/bin/brave"
        assert call_args.kwargs["headless"] is False
        assert call_args.kwargs["ignore_default_args"] == ["--enable-automation"]
        assert "--disable-blink-features=AutomationControlled" in call_args.kwargs["args"]
        assert call_args.kwargs["no_viewport"] is True

        assert "Pressed 'Enter'" in await session.press_key("Enter")
        assert "Scrolled down" in await session.scroll("down", 400)
        assert "visible" in await session.wait(1.0, selector="#ok")
        tabs = await session.tabs(ctx, action="list")
        assert len(tabs["tabs"]) == 1

        await session.close()
        fake_context.close.assert_awaited_once()


async def test_connect_cdp_does_not_close_user_context(tmp_path: Path) -> None:
    fake_page = AsyncMock()
    fake_page.is_closed = MagicMock(return_value=False)
    fake_page.url = "https://dash.cloudflare.com"
    fake_page.title = AsyncMock(return_value="Cloudflare")

    fake_context = AsyncMock()
    fake_context.pages = [fake_page]

    fake_browser = AsyncMock()
    fake_browser.contexts = [fake_context]

    fake_pw = MagicMock()
    fake_pw.chromium.connect_over_cdp = AsyncMock(return_value=fake_browser)
    fake_pw.stop = AsyncMock()

    fake_cm = MagicMock()
    fake_cm.start = AsyncMock(return_value=fake_pw)

    session = BrowserSession(base_dir=tmp_path)
    with patch("playwright.async_api.async_playwright", return_value=fake_cm):
        res = await session.connect_cdp("http://127.0.0.1:9222")
        assert res["connected"] is True
        assert res["mode"] == "cdp"
        await session.close()
        fake_context.close.assert_not_awaited()
        fake_browser.close.assert_awaited_once()


def test_launch_manual_login_browser_uses_shared_profile_no_automation(tmp_path: Path) -> None:
    with (
        patch("antimateri.tools.browser.detect_system_browser", return_value=("/usr/bin/brave", "brave")),
        patch("antimateri.tools.browser.subprocess.Popen") as mock_popen,
    ):
        res = launch_manual_login_browser(tmp_path, url="https://accounts.google.com")
    assert res["ok"] is True
    assert res["browser"] == "brave"
    cmd = mock_popen.call_args.args[0]
    assert cmd[0] == "/usr/bin/brave"
    assert f"--user-data-dir={tmp_path / 'browser-profile'}" in cmd
    assert "--enable-automation" not in cmd
    assert "https://accounts.google.com" in cmd


async def test_admin_browser_login_endpoint(tmp_path: Path) -> None:
    ctx = _make_ctx(tmp_path)
    tm = TunnelManager(base_dir=tmp_path)
    app = create_admin_app(ctx, "secret-admin", tm, tmp_path)
    headers = {"X-Admin-Token": "secret-admin"}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        with (
            patch("antimateri.admin.close_active_browser_session", new=AsyncMock()) as mock_close,
            patch("antimateri.admin.launch_manual_login_browser", return_value={"ok": True, "browser": "brave", "message": "Opened"}),
        ):
            r = await client.post("/api/browser/login", headers=headers, json={})
    assert r.status_code == 200
    assert r.json()["ok"] is True
    mock_close.assert_awaited_once()
