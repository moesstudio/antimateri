"""MCP Server (Streamable HTTP via mcp.server.mcpserver.MCPServer) + OAuth 2.1 app."""

from __future__ import annotations

import hmac
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from antimateri import __version__
from antimateri.auth import AuthManager, create_oauth_router
from antimateri.tools import RuntimeContext
from antimateri.tools.browser import register_browser_tools
from antimateri.tools.context_tools import register_context_tools
from antimateri.tools.files import register_file_tools
from antimateri.tools.git_tools import register_git_tools
from antimateri.tools.gui_mac import register_gui_tools
from antimateri.tools.shell import register_shell_tools
from antimateri.tools.skills import register_skill_tools
from antimateri.tools.system_mac import register_system_tools
from antimateri.tools.tasks import register_task_tools


def build_mcp_server(ctx: RuntimeContext) -> MCPServer:
    """Instantiate MCPServer and register all Antimateri tools."""
    mcp_server = MCPServer("antimateri", version=__version__)
    register_file_tools(mcp_server, ctx)
    register_shell_tools(mcp_server, ctx)
    register_git_tools(mcp_server, ctx)
    register_system_tools(mcp_server, ctx)
    register_context_tools(mcp_server, ctx)
    register_gui_tools(mcp_server, ctx)
    register_browser_tools(mcp_server, ctx)
    register_task_tools(mcp_server, ctx)
    register_skill_tools(mcp_server, ctx)
    return mcp_server


def _normalize_hostname(raw: str) -> str:
    value = raw.strip().lower()
    if value.startswith("https://"):
        value = value[8:]
    elif value.startswith("http://"):
        value = value[7:]
    value = value.split("/", 1)[0].split("?", 1)[0].strip()
    if value.startswith("["):
        return value.split("]", 1)[0] + "]"
    return value.rsplit(":", 1)[0].strip(".")


def _is_allowed_host(raw_host: str, extra_hosts: set[str] | None = None) -> bool:
    host = raw_host.strip().lower()
    if not host:
        return False
    if host.startswith("["):
        hostname = host.split("]", 1)[0] + "]"
    else:
        hostname = host.rsplit(":", 1)[0]
    if hostname in {"127.0.0.1", "localhost", "[::1]", "testserver"}:
        return True
    if extra_hosts and hostname in extra_hosts:
        return True
    allowed_suffixes = (
        ".trycloudflare.com",
        ".ts.net",
        ".ngrok-free.app",
        ".ngrok-free.dev",
        ".ngrok.app",
        ".ngrok.io",
    )
    return hostname.endswith(allowed_suffixes)


def create_mcp_app(ctx: RuntimeContext, auth_manager: AuthManager) -> FastAPI:
    """Create FastAPI app hosting OAuth 2.1 routes + authenticated MCP Streamable HTTP."""
    mcp_server = build_mcp_server(ctx)
    transport_security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    mcp_subapp = mcp_server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        transport_security=transport_security,
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with mcp_subapp.router.lifespan_context(mcp_subapp):
            yield

    app = FastAPI(title="Antimateri MCP Server", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Mcp-Session-Id"],
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "antimateri-mcp"}

    app.include_router(create_oauth_router(auth_manager))

    @app.middleware("http")
    async def mcp_auth_middleware(request: Request, call_next):
        path = request.url.path

        # Allow legacy /<TOKEN>/mcp path when auth.mode == "token"
        parts = [p for p in path.split("/") if p]
        if (
            ctx.config.auth.mode == "token"
            and len(parts) == 2
            and parts[1] == "mcp"
            and hmac.compare_digest(parts[0], auth_manager.secret_token)
        ):
            request.scope["path"] = "/mcp"
            request.scope["raw_path"] = b"/mcp"
            return await call_next(request)

        if path == "/mcp" or path.startswith("/mcp/"):
            if request.method == "OPTIONS":
                return await call_next(request)
            extra_hosts: set[str] = set()
            for candidate in (
                ctx.config.tunnel.cloudflare_hostname,
                ctx.config.tunnel.ngrok_domain,
            ):
                norm = _normalize_hostname(candidate)
                if norm:
                    extra_hosts.add(norm)
            if not _is_allowed_host(request.headers.get("host", ""), extra_hosts=extra_hosts):
                return JSONResponse(
                    {"error": "misdirected_request", "message": "Invalid Host header."},
                    status_code=421,
                )
            if not auth_manager.verify_request(request):
                base = str(request.base_url).rstrip("/")
                return JSONResponse(
                    {"error": "unauthorized", "message": "Valid Bearer token required."},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": (
                            f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource"'
                        )
                    },
                )

        return await call_next(request)

    app.mount("/", mcp_subapp)
    return app
