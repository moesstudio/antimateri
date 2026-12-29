"""CLI entrypoint running MCP server, Admin Dashboard, scheduler, and optional tunnel."""

from __future__ import annotations

import argparse
import asyncio
import os
import signal

import uvicorn

from antimateri import __version__
from antimateri.admin import create_admin_app
from antimateri.auth import AuthManager
from antimateri.bridge import BridgeManager
from antimateri.config import ensure_tokens, get_base_dir, load_config, save_config
from antimateri.scheduler import TaskScheduler
from antimateri.security import ApprovalQueue, AuditLogger
from antimateri.server import create_mcp_app
from antimateri.tools import RuntimeContext
from antimateri.tunnel import TunnelManager
from antimateri.updater import UpdateManager


async def run_servers(
    mode: str | None = None,
    default_mode: str | None = None,
    admin_host: str | None = None,
    admin_port: int | None = None,
) -> None:
    base_dir = get_base_dir()
    config_existed = (base_dir / "config.json").exists()
    cfg = load_config(base_dir)
    if not config_existed and mode is None and default_mode:
        cfg.tunnel.mode = default_mode  # type: ignore[assignment]
        save_config(cfg, base_dir)
    resolved_admin_host = admin_host or os.environ.get("ANTIMATERI_ADMIN_HOST") or cfg.admin_host
    resolved_admin_port = admin_port or cfg.admin_port
    secret_token, admin_token = ensure_tokens(base_dir)

    tunnel_mode = mode or cfg.tunnel.mode
    tunnel_manager = TunnelManager(base_dir=base_dir, mcp_port=cfg.mcp_port)
    tunnel_status = tunnel_manager.start(
        mode=tunnel_mode,
        expose=cfg.tunnel.expose,
        cloudflare_token=cfg.tunnel.cloudflare_token,
        cloudflare_hostname=cfg.tunnel.cloudflare_hostname,
        ngrok_authtoken=cfg.tunnel.ngrok_authtoken,
        ngrok_domain=cfg.tunnel.ngrok_domain,
    )
    update_manager = UpdateManager(base_dir=base_dir, current_version=__version__)

    ctx = RuntimeContext(
        config=cfg,
        approval_queue=ApprovalQueue(timeout_seconds=cfg.approval_timeout_seconds),
        audit_logger=AuditLogger(log_file=base_dir / "logs" / "audit.jsonl"),
        base_dir=base_dir,
    )
    auth_manager = AuthManager(
        secret_token=secret_token,
        issuer=tunnel_status.url,
        state_file=base_dir / "oauth-state.json",
    )
    scheduler = TaskScheduler(ctx=ctx, base_dir=base_dir)
    bridge_manager = BridgeManager(base_dir=base_dir)

    mcp_app = create_mcp_app(ctx, auth_manager)
    admin_app = create_admin_app(
        ctx,
        admin_token,
        tunnel_manager,
        base_dir,
        scheduler=scheduler,
        bridge_manager=bridge_manager,
        secret_token=secret_token,
        update_manager=update_manager,
    )

    mcp_server = uvicorn.Server(
        uvicorn.Config(
            mcp_app,
            host=cfg.mcp_host,
            port=cfg.mcp_port,
            log_level="info",
        )
    )
    admin_server = uvicorn.Server(
        uvicorn.Config(
            admin_app,
            host=resolved_admin_host,
            port=resolved_admin_port,
            log_level="info",
        )
    )

    print(f"Antimateri MCP endpoint : {tunnel_status.url}/mcp ({tunnel_status.message})")
    print(f"Antimateri Admin UI     : http://{resolved_admin_host}:{resolved_admin_port}")
    print(f"Admin token file        : {base_dir / 'admin-token.txt'}")

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, lambda: _stop_all(mcp_server, admin_server, scheduler))
        except NotImplementedError:
            pass

    try:
        await asyncio.gather(
            mcp_server.serve(),
            admin_server.serve(),
            scheduler.run_loop(),
        )
    finally:
        scheduler.stop()
        tunnel_manager.stop()


def _stop_all(
    mcp_server: uvicorn.Server, admin_server: uvicorn.Server, scheduler: TaskScheduler
) -> None:
    mcp_server.should_exit = True
    admin_server.should_exit = True
    scheduler.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Start Antimateri MCP Server and Admin Dashboard")
    parser.add_argument(
        "--mode",
        choices=["none", "tailscale", "cloudflare", "cloudflare_named", "ngrok"],
        default=None,
        help="Tunnel mode override (default: value from config.json)",
    )
    parser.add_argument(
        "--default-mode",
        choices=["none", "tailscale", "cloudflare", "cloudflare_named", "ngrok"],
        default=None,
        help="Initial tunnel mode used only when config.json does not exist yet",
    )
    parser.add_argument(
        "--admin-host",
        default=None,
        help="Override Admin Dashboard bind host (or set ANTIMATERI_ADMIN_HOST)",
    )
    parser.add_argument(
        "--admin-port",
        type=int,
        default=None,
        help="Override Admin Dashboard bind port",
    )
    args = parser.parse_args()
    asyncio.run(
        run_servers(
            mode=args.mode,
            default_mode=args.default_mode,
            admin_host=args.admin_host,
            admin_port=args.admin_port,
        )
    )


if __name__ == "__main__":
    main()
