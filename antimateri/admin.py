"""Local Admin Dashboard FastAPI backend (localhost-only, token-protected)."""

from __future__ import annotations

import hmac
import ipaddress
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from antimateri import __version__, platform_mac
from antimateri.bridge import BridgeConfig, BridgeManager
from antimateri.config import save_config
from antimateri.scheduler import TaskScheduler
from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext
from antimateri.tools.browser import close_active_browser_session, launch_manual_login_browser
from antimateri.tools.context_tools import ensure_context_files
from antimateri.tools.skills import SkillManager
from antimateri.tunnel import TunnelManager
from antimateri.updater import UpdateManager


class ConfigUpdateRequest(BaseModel):
    access_scope: Literal["full", "project_folders", "read_only"] | None = None
    allowed_paths: list[str] | None = None
    tool_policies: dict[str, Literal["allow", "ask", "deny"]] | None = None
    auth_mode: Literal["oauth", "token"] | None = None
    auto_update: bool | None = None


class TunnelStartRequest(BaseModel):
    mode: Literal["none", "cloudflare", "tailscale", "cloudflare_named", "ngrok"]
    expose: Literal["funnel", "private"] = "funnel"
    cloudflare_token: str | None = None
    cloudflare_hostname: str | None = None
    ngrok_authtoken: str | None = None
    ngrok_domain: str | None = None


class ContextUpdateRequest(BaseModel):
    memory: str | None = None
    rules: str | None = None


class ScheduleCreateRequest(BaseModel):
    name: str
    command: str
    interval_seconds: int = 300
    cwd: str | None = None


class ScheduleToggleRequest(BaseModel):
    enabled: bool


class AutostartUpdateRequest(BaseModel):
    enabled: bool


class SkillSaveRequest(BaseModel):
    name: str
    content: str


class OpenUrlRequest(BaseModel):
    url: str


class BrowserLoginRequest(BaseModel):
    url: str = "https://accounts.google.com"
    browser: str = "auto"


class IdeFileWriteRequest(BaseModel):
    path: str
    content: str


class IdeFileCreateRequest(BaseModel):
    path: str
    is_dir: bool = False


IDE_SKIP_DIRS = {
    ".git",
    "node_modules",
    "target",
    ".venv",
    "venv",
    "__pycache__",
    ".next",
    ".nuxt",
    "dist",
    "build",
    ".pytest_cache",
    ".gradle",
    ".wrangler",
}

_EXT_LANG_MAP = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".jsx": "javascript",
    ".json": "json",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".md": "markdown",
    ".rs": "rust",
    ".toml": "ini",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".sh": "shell",
    ".ps1": "powershell",
    ".sql": "sql",
    ".xml": "xml",
    ".svg": "xml",
    ".go": "go",
    ".swift": "swift",
    ".kt": "kotlin",
    ".java": "java",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "cpp",
}


_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


def _is_trusted_admin_client(host: str | None) -> bool:
    """Return True for loopback and Tailscale mesh client IPs."""
    if not host:
        return False
    cleaned = host.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    try:
        ip = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return True
    if isinstance(ip, ipaddress.IPv4Address) and ip in _TAILSCALE_V4:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip in _TAILSCALE_V6:
        return True
    return False


def create_admin_app(
    ctx: RuntimeContext,
    admin_token: str,
    tunnel_manager: TunnelManager,
    base_dir: Path,
    scheduler: TaskScheduler | None = None,
    bridge_manager: BridgeManager | None = None,
    secret_token: str = "",
    update_manager: UpdateManager | None = None,
) -> FastAPI:
    """Create the Local Admin Dashboard FastAPI app."""
    app = FastAPI(title="Antimateri Local Admin", version=__version__)
    web_dir = base_dir / "web"
    if not web_dir.is_dir() and getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", ""))
        if (meipass / "web").is_dir():
            web_dir = meipass / "web"
    if not web_dir.is_dir():
        pkg_web = Path(__file__).resolve().parent.parent / "web"
        if pkg_web.is_dir():
            web_dir = pkg_web
    task_scheduler = scheduler or TaskScheduler(ctx, base_dir)
    bridges = bridge_manager or BridgeManager(base_dir)
    skill_manager = SkillManager(
        base_dir=base_dir,
        include_global=ctx.config.include_global_skills,
    )
    updater = update_manager or UpdateManager(base_dir=base_dir, current_version=__version__)
    resolved_secret = secret_token
    if not resolved_secret:
        secret_file = base_dir / "secret-token.txt"
        if secret_file.exists():
            resolved_secret = secret_file.read_text(encoding="utf-8").strip()

    def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
        if not x_admin_token or not hmac.compare_digest(x_admin_token.strip(), admin_token):
            raise HTTPException(status_code=401, detail="Invalid or missing X-Admin-Token")

    @app.get("/api/health")
    async def api_health() -> dict[str, str]:
        return {"status": "ok", "service": "antimateri-admin", "version": __version__}

    @app.get("/api/auth/bootstrap")
    async def api_auth_bootstrap(request: Request) -> JSONResponse:
        sec_fetch_site = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sec_fetch_site and sec_fetch_site not in {"same-origin", "none"}:
            raise HTTPException(status_code=403, detail="Cross-site bootstrap forbidden")
        origin = (request.headers.get("origin") or "").strip()
        if origin:
            origin_host = (urlparse(origin).hostname or "").strip().lower()
            req_host = (request.url.hostname or "").strip().lower()
            if origin_host != req_host:
                raise HTTPException(status_code=403, detail="Cross-origin bootstrap forbidden")
        client_host = request.client.host if request.client else None
        if ctx.config.admin_auto_unlock and _is_trusted_admin_client(client_host):
            return JSONResponse(
                {"auto_unlock": True, "admin_token": admin_token},
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(
            {"auto_unlock": False},
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/secret-token", dependencies=[Depends(require_admin)])
    async def api_secret_token() -> dict[str, str]:
        return {"secret_token": resolved_secret}

    @app.get("/api/status", dependencies=[Depends(require_admin)])
    async def api_status() -> dict[str, Any]:
        ts = tunnel_manager.status
        mcp_url = f"{ts.url.rstrip('/')}/mcp"
        return {
            "version": __version__,
            "mcp_url": mcp_url,
            "local_mcp_url": f"http://{ctx.config.mcp_host}:{ctx.config.mcp_port}/mcp",
            "auth_mode": ctx.config.auth.mode,
            "access_scope": ctx.config.access_scope,
            "tunnel": {
                "mode": ts.mode,
                "active": ts.active,
                "url": ts.url,
                "message": ts.message,
                "action_url": ts.action_url,
                "action_label": ts.action_label,
            },
            "system": platform_mac.get_system_info(),
            "pending_approvals_count": len(ctx.approval_queue.list_pending()),
        }

    @app.post("/api/tunnel/start", dependencies=[Depends(require_admin)])
    def api_tunnel_start(payload: TunnelStartRequest) -> dict[str, Any]:
        if payload.cloudflare_token is not None and payload.cloudflare_token.strip():
            ctx.config.tunnel.cloudflare_token = payload.cloudflare_token.strip()
        if payload.cloudflare_hostname is not None:
            ctx.config.tunnel.cloudflare_hostname = payload.cloudflare_hostname.strip()
        if payload.ngrok_authtoken is not None and payload.ngrok_authtoken.strip():
            ctx.config.tunnel.ngrok_authtoken = payload.ngrok_authtoken.strip()
        if payload.ngrok_domain is not None:
            ctx.config.tunnel.ngrok_domain = payload.ngrok_domain.strip()
        status = tunnel_manager.start(
            mode=payload.mode,
            expose=payload.expose,
            cloudflare_token=ctx.config.tunnel.cloudflare_token,
            cloudflare_hostname=ctx.config.tunnel.cloudflare_hostname,
            ngrok_authtoken=ctx.config.tunnel.ngrok_authtoken,
            ngrok_domain=ctx.config.tunnel.ngrok_domain,
            verify_public=True,
        )
        ctx.config.tunnel.mode = payload.mode
        ctx.config.tunnel.expose = payload.expose
        save_config(ctx.config, base_dir)
        return {
            "mcp_url": f"{status.url.rstrip('/')}/mcp",
            "tunnel": {
                "mode": status.mode,
                "active": status.active,
                "url": status.url,
                "message": status.message,
                "action_url": status.action_url,
                "action_label": status.action_label,
            },
        }

    @app.get("/api/config", dependencies=[Depends(require_admin)])
    async def api_get_config() -> dict[str, Any]:
        data = ctx.config.model_dump()
        tunnel_data = data.get("tunnel") or {}
        has_cf_tok = bool(tunnel_data.get("cloudflare_token"))
        has_ng_tok = bool(tunnel_data.get("ngrok_authtoken"))
        tunnel_data["cloudflare_token"] = ""
        tunnel_data["ngrok_authtoken"] = ""
        tunnel_data["has_cloudflare_token"] = has_cf_tok
        tunnel_data["has_ngrok_authtoken"] = has_ng_tok
        data["tunnel"] = tunnel_data
        return data

    @app.put("/api/config", dependencies=[Depends(require_admin)])
    async def api_update_config(payload: ConfigUpdateRequest) -> dict[str, Any]:
        if payload.access_scope is not None:
            ctx.config.access_scope = payload.access_scope
        if payload.allowed_paths is not None:
            ctx.config.allowed_paths = [p.strip() for p in payload.allowed_paths if p.strip()]
        if payload.tool_policies is not None:
            for k, v in payload.tool_policies.items():
                ctx.config.tool_policies[k] = v
        if payload.auth_mode is not None:
            ctx.config.auth.mode = payload.auth_mode
        if payload.auto_update is not None:
            ctx.config.auto_update = payload.auto_update
        save_config(ctx.config, base_dir)
        return ctx.config.model_dump()

    @app.get("/api/approvals", dependencies=[Depends(require_admin)])
    async def api_list_approvals() -> dict[str, Any]:
        return {"pending": ctx.approval_queue.list_pending()}

    @app.post("/api/approvals/{request_id}/approve", dependencies=[Depends(require_admin)])
    async def api_approve(request_id: str) -> dict[str, Any]:
        if not ctx.approval_queue.resolve(request_id, True):
            raise HTTPException(status_code=404, detail="Approval request not found or expired")
        return {"ok": True, "id": request_id, "decision": "approved"}

    @app.post("/api/approvals/{request_id}/deny", dependencies=[Depends(require_admin)])
    async def api_deny(request_id: str) -> dict[str, Any]:
        if not ctx.approval_queue.resolve(request_id, False):
            raise HTTPException(status_code=404, detail="Approval request not found or expired")
        return {"ok": True, "id": request_id, "decision": "denied"}

    @app.get("/api/logs", dependencies=[Depends(require_admin)])
    async def api_logs(limit: int = 100) -> dict[str, Any]:
        return {"logs": ctx.audit_logger.recent(limit=limit)}

    @app.get("/api/context", dependencies=[Depends(require_admin)])
    async def api_get_context() -> dict[str, str]:
        mem_path, rules_path = ensure_context_files(base_dir)
        return {
            "memory": mem_path.read_text(encoding="utf-8"),
            "rules": rules_path.read_text(encoding="utf-8"),
        }

    @app.put("/api/context", dependencies=[Depends(require_admin)])
    async def api_update_context(payload: ContextUpdateRequest) -> dict[str, str]:
        mem_path, rules_path = ensure_context_files(base_dir)
        if payload.memory is not None:
            mem_path.write_text(payload.memory, encoding="utf-8")
        if payload.rules is not None:
            rules_path.write_text(payload.rules, encoding="utf-8")
        return {
            "memory": mem_path.read_text(encoding="utf-8"),
            "rules": rules_path.read_text(encoding="utf-8"),
        }

    @app.get("/api/schedules", dependencies=[Depends(require_admin)])
    async def api_list_schedules() -> dict[str, Any]:
        return {"tasks": task_scheduler.list_tasks()}

    @app.post("/api/schedules", dependencies=[Depends(require_admin)])
    async def api_create_schedule(payload: ScheduleCreateRequest) -> dict[str, Any]:
        try:
            task = task_scheduler.add_task(
                name=payload.name,
                command=payload.command,
                interval_seconds=payload.interval_seconds,
                cwd=payload.cwd,
            )
            return task.model_dump()
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.patch("/api/schedules/{task_id}", dependencies=[Depends(require_admin)])
    async def api_toggle_schedule(task_id: str, payload: ScheduleToggleRequest) -> dict[str, Any]:
        task = task_scheduler.toggle_task(task_id, payload.enabled)
        if task is None:
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return task.model_dump()

    @app.delete("/api/schedules/{task_id}", dependencies=[Depends(require_admin)])
    async def api_delete_schedule(task_id: str) -> dict[str, Any]:
        if not task_scheduler.delete_task(task_id):
            raise HTTPException(status_code=404, detail="Scheduled task not found")
        return {"ok": True, "id": task_id}

    @app.get("/api/bridges", dependencies=[Depends(require_admin)])
    async def api_list_bridges() -> dict[str, Any]:
        return {"bridges": bridges.list_bridges()}

    @app.post("/api/bridges", dependencies=[Depends(require_admin)])
    async def api_upsert_bridge(payload: BridgeConfig) -> dict[str, Any]:
        saved = bridges.upsert_bridge(payload)
        return saved.model_dump()

    @app.delete("/api/bridges/{name}", dependencies=[Depends(require_admin)])
    async def api_delete_bridge(name: str) -> dict[str, Any]:
        if not bridges.delete_bridge(name):
            raise HTTPException(status_code=404, detail="Bridge not found")
        return {"ok": True, "name": name}

    @app.get("/api/autostart", dependencies=[Depends(require_admin)])
    async def api_get_autostart() -> dict[str, Any]:
        return platform_mac.get_autostart_status()

    @app.post("/api/autostart", dependencies=[Depends(require_admin)])
    async def api_set_autostart(payload: AutostartUpdateRequest) -> dict[str, Any]:
        mode = ctx.config.tunnel.mode or "cloudflare"
        return platform_mac.set_autostart(
            enabled=payload.enabled,
            base_dir=base_dir,
            mode=mode,
        )

    @app.get("/api/tokens", dependencies=[Depends(require_admin)])
    async def api_tokens() -> dict[str, Any]:
        return ctx.audit_logger.token_summary()

    @app.get("/api/skills", dependencies=[Depends(require_admin)])
    async def api_list_skills() -> dict[str, Any]:
        return {"skills": skill_manager.list_skills()}

    @app.get("/api/skills/{name}", dependencies=[Depends(require_admin)])
    async def api_read_skill(name: str) -> dict[str, Any]:
        try:
            return skill_manager.read_skill(name)
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="Skill not found")

    @app.post("/api/skills", dependencies=[Depends(require_admin)])
    async def api_save_skill(payload: SkillSaveRequest) -> dict[str, Any]:
        try:
            return skill_manager.save_skill(payload.name, payload.content)
        except (SecurityError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.delete("/api/skills/{name}", dependencies=[Depends(require_admin)])
    async def api_delete_skill(name: str) -> dict[str, Any]:
        try:
            if not skill_manager.delete_skill(name):
                raise HTTPException(status_code=404, detail="Local skill not found")
            return {"ok": True, "slug": name}
        except SecurityError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/open-url", dependencies=[Depends(require_admin)])
    async def api_open_url(payload: OpenUrlRequest) -> dict[str, Any]:
        target = payload.url.strip()
        if not target.startswith("https://"):
            raise HTTPException(status_code=400, detail="Only https:// URLs are allowed.")
        platform_mac.open_app(target)
        return {"ok": True}

    @app.post("/api/browser/login", dependencies=[Depends(require_admin)])
    async def api_browser_login(
        payload: BrowserLoginRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or BrowserLoginRequest()
        await close_active_browser_session()
        try:
            return launch_manual_login_browser(
                base_dir=base_dir,
                url=req.url,
                preferred=req.browser,
            )
        except (RuntimeError, SecurityError) as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/update/status", dependencies=[Depends(require_admin)])
    async def api_update_status() -> dict[str, Any]:
        return updater.get_status()

    @app.post("/api/update/check", dependencies=[Depends(require_admin)])
    def api_update_check() -> dict[str, Any]:
        return updater.check_for_updates(force=True)

    @app.post("/api/update/install", dependencies=[Depends(require_admin)])
    async def api_update_install() -> dict[str, Any]:
        return updater.start_install()

    @app.get("/api/ide/roots", dependencies=[Depends(require_admin)])
    async def api_ide_roots() -> dict[str, Any]:
        roots: list[dict[str, str]] = []
        seen: set[str] = set()
        for raw in ctx.config.allowed_paths:
            try:
                p = Path(raw).expanduser().resolve()
            except Exception:
                continue
            key = str(p)
            if p.is_dir() and key not in seen:
                seen.add(key)
                roots.append({"name": p.name or key, "path": key})
        return {"roots": roots, "access_scope": ctx.config.access_scope}

    @app.get("/api/ide/tree", dependencies=[Depends(require_admin)])
    async def api_ide_tree(path: str) -> dict[str, Any]:
        try:
            target = ctx.path_guard().resolve(path, write=False)
        except SecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if not target.is_dir():
            raise HTTPException(status_code=404, detail="Directory not found")
        entries: list[dict[str, Any]] = []
        for child in target.iterdir():
            if child.is_dir() and child.name in IDE_SKIP_DIRS:
                continue
            is_dir = child.is_dir()
            size = 0
            if not is_dir:
                try:
                    size = child.stat().st_size
                except OSError:
                    size = 0
            entries.append(
                {
                    "name": child.name,
                    "path": str(child),
                    "is_dir": is_dir,
                    "size": size,
                    "ext": child.suffix.lower() if not is_dir else "",
                }
            )
        entries.sort(key=lambda e: (not e["is_dir"], e["name"].lower()))
        return {"path": str(target), "entries": entries}

    @app.get("/api/ide/file", dependencies=[Depends(require_admin)])
    async def api_ide_read_file(path: str) -> dict[str, Any]:
        try:
            target = ctx.path_guard().resolve(path, write=False)
        except SecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if not target.is_file():
            raise HTTPException(status_code=404, detail="File not found")
        stat = target.stat()
        if stat.st_size > 2 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 2 MB IDE editor limit.")
        content = target.read_text(encoding="utf-8", errors="replace")
        return {
            "path": str(target),
            "name": target.name,
            "content": content,
            "mtime": stat.st_mtime,
            "size": stat.st_size,
            "language": _EXT_LANG_MAP.get(target.suffix.lower(), "plaintext"),
        }

    @app.put("/api/ide/file", dependencies=[Depends(require_admin)])
    async def api_ide_write_file(payload: IdeFileWriteRequest) -> dict[str, Any]:
        if ctx.config.access_scope == "read_only":
            raise HTTPException(status_code=403, detail="Write blocked when access_scope is 'read_only'.")
        try:
            target = ctx.path_guard().resolve(payload.path, write=True)
        except SecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload.content, encoding="utf-8")
        stat = target.stat()
        return {"ok": True, "path": str(target), "mtime": stat.st_mtime, "size": stat.st_size}

    @app.post("/api/ide/file", dependencies=[Depends(require_admin)])
    async def api_ide_create_file(payload: IdeFileCreateRequest) -> dict[str, Any]:
        if ctx.config.access_scope == "read_only":
            raise HTTPException(status_code=403, detail="Create blocked when access_scope is 'read_only'.")
        try:
            target = ctx.path_guard().resolve(payload.path, write=True)
        except SecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if target.exists():
            raise HTTPException(status_code=409, detail="Path already exists")
        if payload.is_dir:
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        return {"ok": True, "path": str(target), "is_dir": payload.is_dir}

    @app.get("/api/ide/git", dependencies=[Depends(require_admin)])
    async def api_ide_git(path: str) -> dict[str, Any]:
        try:
            target = ctx.path_guard().resolve(path, write=False)
        except SecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        if not target.is_dir() or not shutil.which("git"):
            return {"is_repo": False, "branch": "", "changes": []}
        try:
            res = subprocess.run(
                ["git", "-C", str(target), "status", "--porcelain=v1", "-b"],
                text=True,
                capture_output=True,
                timeout=5,
                check=False,
                **platform_mac.subprocess_kwargs(),
            )
        except Exception:
            return {"is_repo": False, "branch": "", "changes": []}
        if res.returncode != 0:
            return {"is_repo": False, "branch": "", "changes": []}
        branch = ""
        changes: list[dict[str, str]] = []
        for line in res.stdout.splitlines():
            if line.startswith("## "):
                branch = line[3:].split("...", 1)[0].strip()
            elif len(line) >= 4:
                status = line[:2].strip() or "M"
                rel = line[3:].strip()
                changes.append(
                    {
                        "status": status,
                        "file": rel,
                        "full_path": str(target / rel),
                    }
                )
        return {"is_repo": True, "branch": branch, "changes": changes}

    @app.get("/api/ide/memory", dependencies=[Depends(require_admin)])
    async def api_ide_memory(path: str) -> dict[str, Any]:
        try:
            target = ctx.path_guard().resolve(path, write=False)
        except SecurityError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        mem_file = target / ".antimateri" / "MEMORY.md"
        if not mem_file.is_file():
            return {"exists": False, "path": str(mem_file), "content": ""}
        return {
            "exists": True,
            "path": str(mem_file),
            "content": mem_file.read_text(encoding="utf-8", errors="replace"),
        }

    if web_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

        @app.get("/ide")
        async def ide_index() -> FileResponse:
            return FileResponse(
                str(web_dir / "ide.html"),
                headers={"Cache-Control": "no-store"},
            )

        @app.get("/")
        async def index() -> FileResponse:
            return FileResponse(
                str(web_dir / "index.html"),
                headers={"Cache-Control": "no-store"},
            )

    return app
