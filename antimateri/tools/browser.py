"""Interactive Playwright browser automation MCP tools."""

from __future__ import annotations

from datetime import datetime, timezone
import ipaddress
import socket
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


class BrowserSession:
    """Lazy async Playwright Chromium session shared across browser tools."""

    def __init__(self) -> None:
        self._playwright: Any = None
        self._browser: Any = None
        self._page: Any = None
        self._headless: bool = True

    async def _ensure_page(self, headless: bool = True) -> Any:
        if self._page is not None and self._headless == headless and not self._page.is_closed():
            return self._page

        await self.close()
        from playwright.async_api import async_playwright

        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(headless=headless)
        self._page = await self._browser.new_page(viewport={"width": 1280, "height": 800})
        self._headless = headless
        return self._page

    async def open(self, url: str, headless: bool = True) -> dict[str, str]:
        safe_url = validate_browser_url(url)
        page = await self._ensure_page(headless=headless)
        await page.goto(safe_url, wait_until="domcontentloaded", timeout=30000)
        return {"url": page.url, "title": await page.title()}

    async def read_page(self, max_chars: int = 8000) -> dict[str, str]:
        if self._page is None or self._page.is_closed():
            raise RuntimeError("No active browser page. Call browser_open first.")
        title = await self._page.title()
        text = await self._page.inner_text("body")
        limit = max(200, min(max_chars, 50000))
        return {
            "url": self._page.url,
            "title": title,
            "text": text[:limit],
        }

    async def click(self, selector: str) -> str:
        if self._page is None or self._page.is_closed():
            raise RuntimeError("No active browser page. Call browser_open first.")
        await self._page.locator(selector).first.click(timeout=10000)
        return f"Clicked '{selector}' (current URL: {self._page.url})"

    async def type_text(self, selector: str, text: str, press_enter: bool = False) -> str:
        if self._page is None or self._page.is_closed():
            raise RuntimeError("No active browser page. Call browser_open first.")
        loc = self._page.locator(selector).first
        await loc.fill(text, timeout=10000)
        if press_enter:
            await loc.press("Enter")
        return f"Typed {len(text)} chars into '{selector}'"

    async def screenshot(self, ctx: RuntimeContext) -> str:
        if self._page is None or self._page.is_closed():
            raise RuntimeError("No active browser page. Call browser_open first.")
        out_dir = ctx.base_dir / "logs" / "screenshots"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_path = out_dir / f"browser_{stamp}.png"
        await self._page.screenshot(path=str(out_path))
        return str(out_path)

    async def close(self) -> None:
        if self._browser is not None:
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
        self._browser = None
        self._playwright = None


def register_browser_tools(mcp_server: Any, ctx: RuntimeContext) -> BrowserSession:
    session = BrowserSession()

    @mcp_server.tool()
    async def browser_open(url: str, headless: bool = True) -> dict[str, str]:
        """Navigate Playwright Chromium to an http/https URL."""
        return await execute_with_guardrails(
            ctx,
            "browser_open",
            {"url": url, "headless": headless},
            lambda: session.open(url, headless=headless),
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
    async def browser_screenshot() -> str:
        """Capture a screenshot of the current browser page and return its PNG path."""
        return await execute_with_guardrails(
            ctx,
            "browser_screenshot",
            {},
            lambda: session.screenshot(ctx),
        )

    return session
