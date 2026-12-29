"""Interactive persistent browser automation MCP tools (Brave/Chrome/Edge + CDP attach)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import ipaddress
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
from typing import Any
from urllib.parse import urlparse

from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails


def _is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    )


def validate_browser_url(url: str) -> str:
    """Ensure URL uses http/https and does not target localhost or private/internal networks."""
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise SecurityError(f"Unsupported or invalid browser URL: '{url}'. Only http/https allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SecurityError(f"Missing hostname in URL: '{url}'.")
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise SecurityError(f"Blocked internal/localhost browser target: '{hostname}'.")

    if _is_forbidden_ip(hostname):
        raise SecurityError(f"Blocked private/loopback IP target: '{hostname}'.")

    try:
        infos = socket.getaddrinfo(hostname, None)
        for info in infos:
            addr = info[4][0]
            if _is_forbidden_ip(addr):
                raise SecurityError(f"Blocked URL resolving to internal IP '{addr}'.")
    except socket.gaierror:
        pass

    return cleaned


def validate_cdp_url(cdp_url: str) -> str:
    """Ensure CDP attach endpoint targets loopback only (127.0.0.1 / localhost / [::1])."""
    cleaned = cdp_url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "ws"} or not parsed.netloc:
        raise SecurityError(f"Invalid CDP URL '{cdp_url}'. Only local http:// or ws:// allowed.")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if hostname not in {"127.0.0.1", "localhost", "::1", "[::1]"}:
        raise SecurityError(
            f"CDP attach blocked for non-loopback host '{hostname}'. Use 127.0.0.1:9222."
        )
    return cleaned


def detect_system_browser(preferred: str = "auto") -> tuple[str | None, str]:
    """Locate installed Brave, Chrome, or Edge executable across Windows, macOS, and Linux."""
    env_override = os.environ.get("ANTIMATERI_BROWSER_PATH", "").strip()
    if env_override and Path(env_override).is_file():
        return env_override, f"custom:{Path(env_override).name}"

    system = platform.system()
    candidates: dict[str, list[Path]] = {"brave": [], "chrome": [], "edge": [], "chromium": []}

    if system == "Windows":
        roots = [
            Path(os.environ[k])
            for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")
            if os.environ.get(k)
        ]
        for root in roots:
            candidates["brave"].append(root / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe")
            candidates["chrome"].append(root / "Google" / "Chrome" / "Application" / "chrome.exe")
            candidates["edge"].append(root / "Microsoft" / "Edge" / "Application" / "msedge.exe")
    elif system == "Darwin":
        candidates["brave"].append(Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"))
        candidates["chrome"].append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
        candidates["edge"].append(Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"))
        candidates["chromium"].append(Path("/Applications/Chromium.app/Contents/MacOS/Chromium"))
    else:
        for key, bins in (
            ("brave", ("brave-browser", "brave")),
            ("chrome", ("google-chrome", "google-chrome-stable")),
            ("edge", ("microsoft-edge", "microsoft-edge-stable")),
            ("chromium", ("chromium", "chromium-browser")),
        ):
            for b in bins:
                found = shutil.which(b)
                if found:
                    candidates[key].append(Path(found))

    pref = preferred.strip().lower()
    order = ["brave", "chrome", "edge", "chromium"]
    if pref in order:
        order = [pref] + [k for k in order if k != pref]

    for label in order:
        for path in candidates.get(label, []):
            if path.is_file():
                return str(path), label
    return None, "playwright-chromium"


class BrowserSession:
    """Lazy async Playwright session with persistent system browser profile & CDP attach."""

    def __init__(self, base_dir: Path | None = None) -> None:
        self.base_dir = base_dir
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._headless: bool = False
        self._mode: str = "persistent"
        self._browser_label: str = "playwright-chromium"

    def _profile_dir(self) -> Path:
        root = self.base_dir or Path.cwd()
        profile = root / "browser-profile"
        profile.mkdir(parents=True, exist_ok=True)
        return profile

    def _active_page(self) -> Any:
        if self._page is None or self._page.is_closed():
            if self._context is not None and getattr(self._context, "pages", None):
                for p in reversed(self._context.pages):
                    if not p.is_closed():
                        self._page = p
                        return self._page
            raise RuntimeError(
                "No active browser page. Call browser_open or browser_connect_cdp first."
            )
        return self._page

    async def _ensure_persistent_page(
        self, headless: bool = False, preferred: str = "auto"
    ) -> Any:
        if (
            self._mode == "persistent"
            and self._context is not None
            and self._headless == headless
            and self._page is not None
            and not self._page.is_closed()
        ):
            return self._page

        await self.close()
        from playwright.async_api import async_playwright

        exe_path, label = detect_system_browser(preferred=preferred)
        profile_dir = self._profile_dir()
        if platform.system() == "Linux" and not (
            os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
        ):
            headless = True
        args = ["--disable-blink-features=AutomationControlled"]
        if platform.system() == "Linux" and getattr(os, "geteuid", lambda: 1)() == 0:
            args.extend(["--no-sandbox", "--disable-setuid-sandbox"])
        launch_kwargs: dict[str, Any] = {
            "headless": headless,
            "ignore_default_args": ["--enable-automation"],
            "args": args,
        }
        if headless:
            launch_kwargs["viewport"] = {"width": 1280, "height": 820}
        else:
            launch_kwargs["no_viewport"] = True
        if exe_path:
            launch_kwargs["executable_path"] = exe_path

        self._playwright = await async_playwright().start()
        self._context = await self._playwright.chromium.launch_persistent_context(
            str(profile_dir),
            **launch_kwargs,
        )
        existing_pages = [p for p in getattr(self._context, "pages", []) if not p.is_closed()]
        self._page = existing_pages[0] if existing_pages else await self._context.new_page()
        self._headless = headless
        self._mode = "persistent"
        self._browser_label = label
        return self._page

    async def open(
        self, url: str, headless: bool = False, browser: str = "auto"
    ) -> dict[str, str]:
        safe_url = validate_browser_url(url)
        if self._mode == "cdp" and self._page is not None and not self._page.is_closed():
            await self._page.goto(safe_url, wait_until="domcontentloaded", timeout=30000)
            return {
                "url": self._page.url,
                "title": await self._page.title(),
                "browser": self._browser_label,
                "mode": self._mode,
            }
        page = await self._ensure_persistent_page(headless=headless, preferred=browser)
        await page.goto(safe_url, wait_until="domcontentloaded", timeout=30000)
        return {
            "url": page.url,
            "title": await page.title(),
            "browser": self._browser_label,
            "mode": self._mode,
        }

    async def connect_cdp(self, cdp_url: str = "http://127.0.0.1:9222") -> dict[str, Any]:
        safe_cdp = validate_cdp_url(cdp_url)
        await self.close()
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.connect_over_cdp(safe_cdp)
        contexts = list(getattr(self._browser, "contexts", []) or [])
        if contexts:
            self._context = contexts[0]
        else:
            self._context = await self._browser.new_context()
        pages = [p for p in getattr(self._context, "pages", []) if not p.is_closed()]
        self._page = pages[0] if pages else await self._context.new_page()
        self._mode = "cdp"
        self._browser_label = f"cdp:{safe_cdp}"
        return {
            "connected": True,
            "mode": "cdp",
            "cdp_url": safe_cdp,
            "tabs": len(getattr(self._context, "pages", []) or []),
            "url": self._page.url,
            "title": await self._page.title(),
        }

    async def read_page(self, max_chars: int = 8000) -> dict[str, str]:
        page = self._active_page()
        title = await page.title()
        text = await page.inner_text("body")
        limit = max(200, min(max_chars, 50000))
        return {
            "url": page.url,
            "title": title,
            "browser": self._browser_label,
            "mode": self._mode,
            "text": text[:limit],
        }

    async def click(self, selector: str) -> str:
        page = self._active_page()
        await page.locator(selector).first.click(timeout=10000)
        return f"Clicked '{selector}' (current URL: {page.url})"

    async def type_text(self, selector: str, text: str, press_enter: bool = False) -> str:
        page = self._active_page()
        loc = page.locator(selector).first
        await loc.fill(text, timeout=10000)
        if press_enter:
            await loc.press("Enter")
        return f"Typed {len(text)} chars into '{selector}'"

    async def press_key(self, key: str, selector: str | None = None) -> str:
        page = self._active_page()
        cleaned = key.strip()
        if not cleaned:
            raise ValueError("key cannot be empty.")
        if selector and selector.strip():
            await page.locator(selector.strip()).first.press(cleaned, timeout=10000)
            return f"Pressed '{cleaned}' on '{selector.strip()}'"
        await page.keyboard.press(cleaned)
        return f"Pressed '{cleaned}'"

    async def wait(self, seconds: float = 2.0, selector: str | None = None) -> str:
        page = self._active_page()
        clamped = max(0.1, min(float(seconds), 30.0))
        if selector and selector.strip():
            await page.locator(selector.strip()).first.wait_for(
                state="visible", timeout=int(clamped * 1000)
            )
            return f"Selector '{selector.strip()}' is visible."
        await asyncio.sleep(clamped)
        return f"Waited {clamped:.1f}s (current URL: {page.url})"

    async def scroll(self, direction: str = "down", amount: int = 600) -> str:
        page = self._active_page()
        dist = max(50, min(abs(int(amount)), 5000))
        delta = dist if direction.strip().lower() != "up" else -dist
        await page.mouse.wheel(0, delta)
        return f"Scrolled {direction} by {dist}px"

    async def tabs(
        self,
        ctx: RuntimeContext,
        action: str = "list",
        index: int | None = None,
        url: str | None = None,
    ) -> dict[str, Any]:
        if self._context is None:
            raise RuntimeError("No active browser session. Call browser_open or browser_connect_cdp first.")
        act = action.strip().lower()
        pages = [p for p in list(getattr(self._context, "pages", []) or []) if not p.is_closed()]

        if act == "new":
            if ctx.config.access_scope == "read_only":
                raise SecurityError("Opening new tab blocked when access_scope is 'read_only'.")
            new_page = await self._context.new_page()
            if url:
                await new_page.goto(validate_browser_url(url), wait_until="domcontentloaded", timeout=30000)
            self._page = new_page
            pages.append(new_page)
        elif act == "switch":
            if index is None or index < 0 or index >= len(pages):
                raise ValueError(f"Invalid tab index '{index}' (open tabs: {len(pages)}).")
            self._page = pages[index]
            await self._page.bring_to_front()
        elif act == "close":
            if ctx.config.access_scope == "read_only":
                raise SecurityError("Closing tab blocked when access_scope is 'read_only'.")
            target_idx = index if index is not None else (pages.index(self._page) if self._page in pages else -1)
            if target_idx < 0 or target_idx >= len(pages):
                raise ValueError(f"Invalid tab index '{target_idx}' (open tabs: {len(pages)}).")
            closing = pages.pop(target_idx)
            await closing.close()
            self._page = pages[0] if pages else None

        tab_list: list[dict[str, Any]] = []
        for idx, p in enumerate(pages):
            tab_list.append(
                {
                    "index": idx,
                    "url": p.url,
                    "title": await p.title(),
                    "active": p == self._page,
                }
            )
        return {"action": act, "mode": self._mode, "tabs": tab_list}

    async def screenshot(self, ctx: RuntimeContext) -> str:
        page = self._active_page()
        out_dir = ctx.base_dir / "logs" / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_path = out_dir / f"browser_{stamp}.png"
        await page.screenshot(path=str(out_path))
        return str(out_path)

    async def close(self) -> None:
        if self._mode == "persistent" and self._context is not None:
            try:
                await self._context.close()
            except Exception:
                pass
        if self._mode == "cdp" and self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
        if self._playwright is not None:
            try:
                await self._playwright.stop()
            except Exception:
                pass
        self._page = None
        self._context = None
        self._browser = None
        self._playwright = None
        self._mode = "persistent"


_ACTIVE_SESSION: BrowserSession | None = None


async def close_active_browser_session() -> None:
    """Release the active Playwright browser session so a native login window can open."""
    if _ACTIVE_SESSION is not None:
        await _ACTIVE_SESSION.close()


def launch_manual_login_browser(
    base_dir: Path,
    url: str = "https://accounts.google.com",
    preferred: str = "auto",
) -> dict[str, Any]:
    """Launch Brave/Chrome/Edge natively (no Playwright flags) on the shared browser-profile."""
    safe_url = validate_browser_url(url)
    if platform.system() == "Linux" and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        raise RuntimeError(
            "Manual GUI browser login requires a desktop display ($DISPLAY or $WAYLAND_DISPLAY). "
            "On headless Linux servers, use browser_open(headless=True) or connect via CDP."
        )
    exe_path, label = detect_system_browser(preferred=preferred)
    if not exe_path:
        raise RuntimeError(
            "No Brave, Chrome, or Edge installation found. Install Brave or Chrome first."
        )
    profile_dir = base_dir / "browser-profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe_path,
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        safe_url,
    ]
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if platform.system() == "Windows":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **popen_kwargs)
    return {
        "ok": True,
        "browser": label,
        "executable": exe_path,
        "profile_dir": str(profile_dir),
        "url": safe_url,
        "message": (
            f"Opened {label} natively on Antimateri's shared profile. "
            "Sign in to Google/Cloudflare, close that browser window, then Gemini can reuse the session."
        ),
    }


def register_browser_tools(mcp_server: Any, ctx: RuntimeContext) -> BrowserSession:
    global _ACTIVE_SESSION
    session = BrowserSession(base_dir=ctx.base_dir)
    _ACTIVE_SESSION = session

    @mcp_server.tool()
    async def browser_open(
        url: str, headless: bool = False, browser: str = "auto"
    ) -> dict[str, str]:
        """Open an http/https URL in a persistent Brave/Chrome/Edge window preserving logins."""
        return await execute_with_guardrails(
            ctx,
            "browser_open",
            {"url": url, "headless": headless, "browser": browser},
            lambda: session.open(url, headless=headless, browser=browser),
        )

    @mcp_server.tool()
    async def browser_connect_cdp(cdp_url: str = "http://127.0.0.1:9222") -> dict[str, Any]:
        """Attach to an already-open local Brave/Chrome/Edge window started with --remote-debugging-port=9222."""
        return await execute_with_guardrails(
            ctx,
            "browser_connect_cdp",
            {"cdp_url": cdp_url},
            lambda: session.connect_cdp(cdp_url=cdp_url),
        )

    @mcp_server.tool()
    async def browser_read_page(max_chars: int = 8000) -> dict[str, str]:
        """Read visible text, title, and URL of the current browser page."""
        return await execute_with_guardrails(
            ctx,
            "browser_read_page",
            {"max_chars": max_chars},
            lambda: session.read_page(max_chars=max_chars),
        )

    @mcp_server.tool()
    async def browser_click(selector: str) -> str:
        """Click an element matching a CSS or Playwright selector on the current page."""
        return await execute_with_guardrails(
            ctx,
            "browser_click",
            {"selector": selector},
            lambda: session.click(selector),
        )

    @mcp_server.tool()
    async def browser_type(selector: str, text: str, press_enter: bool = False) -> str:
        """Fill text into an input matching selector and optionally press Enter."""
        return await execute_with_guardrails(
            ctx,
            "browser_type",
            {"selector": selector, "chars": len(text), "press_enter": press_enter},
            lambda: session.type_text(selector, text, press_enter=press_enter),
        )

    @mcp_server.tool()
    async def browser_press_key(key: str, selector: str | None = None) -> str:
        """Press a keyboard key (e.g. Enter, Tab, Escape) on the page or a target selector."""
        return await execute_with_guardrails(
            ctx,
            "browser_press_key",
            {"key": key, "selector": selector or ""},
            lambda: session.press_key(key, selector=selector),
        )

    @mcp_server.tool()
    async def browser_wait(seconds: float = 2.0, selector: str | None = None) -> str:
        """Wait for a duration (up to 30s) or until a selector becomes visible."""
        return await execute_with_guardrails(
            ctx,
            "browser_wait",
            {"seconds": seconds, "selector": selector or ""},
            lambda: session.wait(seconds=seconds, selector=selector),
        )

    @mcp_server.tool()
    async def browser_tabs(
        action: str = "list", index: int | None = None, url: str | None = None
    ) -> dict[str, Any]:
        """List, switch, open ('new'), or close browser tabs in the current session."""
        return await execute_with_guardrails(
            ctx,
            "browser_tabs",
            {"action": action, "index": index if index is not None else -1, "url": url or ""},
            lambda: session.tabs(ctx, action=action, index=index, url=url),
        )

    @mcp_server.tool()
    async def browser_scroll(direction: str = "down", amount: int = 600) -> str:
        """Scroll the active browser page up or down by pixels."""
        return await execute_with_guardrails(
            ctx,
            "browser_scroll",
            {"direction": direction, "amount": amount},
            lambda: session.scroll(direction=direction, amount=amount),
        )

    @mcp_server.tool()
    async def browser_screenshot() -> str:
        """Capture a screenshot of the current browser page and return its PNG path."""
        return await execute_with_guardrails(
            ctx,
            "browser_screenshot",
            {},
            lambda: session.screenshot(ctx),
        )

    return session
