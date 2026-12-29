"""Configuration and token management for Antimateri."""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

DEFAULT_TOOL_POLICIES: dict[str, Literal["allow", "ask", "deny"]] = {
    "list_dir": "allow",
    "read_file": "allow",
    "search_files": "allow",
    "write_file": "ask",
    "edit_file": "ask",
    "run_shell": "ask",
    "git_status": "allow",
    "git_diff": "allow",
    "git_log": "allow",
    "git_branch": "allow",
    "git_commit": "ask",
    "system_info": "allow",
    "clipboard_get": "allow",
    "clipboard_set": "ask",
    "open_app": "ask",
    "read_memory": "allow",
    "update_memory": "ask",
    "read_project_memory": "allow",
    "save_project_memory": "ask",
    "read_rules": "allow",
    "update_rules": "ask",
    "list_windows": "allow",
    "focus_app": "ask",
    "capture_screen": "ask",
    "browser_open": "ask",
    "browser_connect_cdp": "ask",
    "browser_read_page": "allow",
    "browser_click": "ask",
    "browser_type": "ask",
    "browser_press_key": "ask",
    "browser_wait": "allow",
    "browser_tabs": "allow",
    "browser_scroll": "allow",
    "browser_screenshot": "allow",
    "start_task": "ask",
    "list_tasks": "allow",
    "read_task_log": "allow",
    "stop_task": "ask",
    "list_skills": "allow",
    "read_skill": "allow",
    "save_skill": "ask",
    "delete_skill": "ask",
}


class AuthConfig(BaseModel):
    mode: Literal["oauth", "token"] = "oauth"
    issuer: str = "http://127.0.0.1:8767"


class TunnelConfig(BaseModel):
    mode: Literal["none", "tailscale", "cloudflare", "cloudflare_named", "ngrok"] = "none"
    expose: Literal["funnel", "private"] = "funnel"
    cloudflare_token: str = ""
    cloudflare_hostname: str = ""
    ngrok_authtoken: str = ""
    ngrok_domain: str = ""


def _default_allowed_paths() -> list[str]:
    """Use ~/Documents & ~/Desktop when present; fall back to ~ on headless servers."""
    candidates = ["~/Documents", "~/Desktop"]
    if any(Path(p).expanduser().is_dir() for p in candidates):
        return candidates
    return ["~"]


class AppConfig(BaseModel):
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8767
    admin_host: str = "127.0.0.1"
    admin_port: int = 8768
    auth: AuthConfig = Field(default_factory=AuthConfig)
    access_scope: Literal["full", "project_folders", "read_only"] = "project_folders"
    allowed_paths: list[str] = Field(default_factory=_default_allowed_paths)
    tool_policies: dict[str, Literal["allow", "ask", "deny"]] = Field(
        default_factory=lambda: dict(DEFAULT_TOOL_POLICIES)
    )
    tunnel: TunnelConfig = Field(default_factory=TunnelConfig)
    approval_timeout_seconds: int = 120
    include_global_skills: bool = True
    auto_update: bool = True
    admin_auto_unlock: bool = True


def get_base_dir() -> Path:
    """Return the workspace base directory (overridable via ANTIMATERI_HOME)."""
    env_home = os.environ.get("ANTIMATERI_HOME")
    if env_home:
        return Path(env_home).expanduser().resolve()
    return Path(__file__).resolve().parent.parent


def load_config(base_dir: Path | None = None) -> AppConfig:
    """Load config.json, bootstrapping from config.example.json or defaults."""
    root = base_dir or get_base_dir()
    config_path = root / "config.json"
    example_path = root / "config.example.json"

    config_existed = config_path.exists()
    if not config_existed:
        if example_path.exists():
            config_path.write_text(example_path.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            cfg = AppConfig()
            save_config(cfg, root)
            return cfg

    raw = json.loads(config_path.read_text(encoding="utf-8"))
    cfg = AppConfig.model_validate(raw)
    is_missing_desktop_defaults = (
        cfg.allowed_paths == ["~/Documents", "~/Desktop"]
        and not any(Path(p).expanduser().is_dir() for p in cfg.allowed_paths)
    )
    if (
        not config_existed and not any(Path(p).expanduser().is_dir() for p in cfg.allowed_paths)
    ) or is_missing_desktop_defaults:
        cfg.allowed_paths = ["~"]
        save_config(cfg, root)
    # Merge any newly added default tool policies without overriding user choices.
    for tool_name, policy in DEFAULT_TOOL_POLICIES.items():
        cfg.tool_policies.setdefault(tool_name, policy)
    return cfg


def save_config(cfg: AppConfig, base_dir: Path | None = None) -> Path:
    """Persist AppConfig to config.json atomically."""
    root = base_dir or get_base_dir()
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "config.json"
    tmp_path = root / "config.json.tmp"
    tmp_path.write_text(json.dumps(cfg.model_dump(), indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(config_path)
    return config_path


def _ensure_token_file(path: Path) -> str:
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
            return token
    token = secrets.token_urlsafe(32)
    path.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return token


def ensure_tokens(base_dir: Path | None = None) -> tuple[str, str]:
    """Ensure secret-token.txt and admin-token.txt exist with 0o600 permissions."""
    root = base_dir or get_base_dir()
    root.mkdir(parents=True, exist_ok=True)
    secret_token = _ensure_token_file(root / "secret-token.txt")
    admin_token = _ensure_token_file(root / "admin-token.txt")
    return secret_token, admin_token
