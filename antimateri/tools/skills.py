"""Permanent Skills Manager (Antigravity-compatible SKILL.md format)."""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

from antimateri.security import SecurityError
from antimateri.tools import RuntimeContext, execute_with_guardrails

SKILL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def parse_skill_frontmatter(text: str, fallback_name: str) -> tuple[str, str]:
    """Extract optional YAML frontmatter name and description from SKILL.md."""
    name = fallback_name
    description = ""
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0].strip() == "---":
        for line in lines[1:]:
            stripped = line.strip()
            if stripped == "---":
                break
            if ":" in stripped:
                k, v = stripped.split(":", 1)
                key = k.strip().lower()
                val = v.strip().strip('"').strip("'")
                if key == "name" and val:
                    name = val
                elif key == "description" and val:
                    description = val
    return name, description


class SkillManager:
    """Discovers and manages permanent SKILL.md definitions (local + optional global)."""

    def __init__(
        self,
        base_dir: Path,
        include_global: bool = True,
        global_dir: Path | None = None,
    ) -> None:
        self.base_dir = base_dir
        self.local_dir = base_dir / "skills"
        self.include_global = include_global
        self.global_dir = global_dir or (Path.home() / ".gemini" / "config" / "skills")

    @staticmethod
    def validate_slug(name: str) -> str:
        slug = name.strip().lower()
        if not SKILL_SLUG_RE.match(slug):
            raise SecurityError(
                f"Invalid skill slug '{name}'. Use lowercase letters, digits, '-' or '_'."
            )
        return slug

    def _scan_dir(self, root: Path, source: str) -> list[dict[str, Any]]:
        if not root.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir():
                continue
            skill_file = entry / "SKILL.md"
            if not skill_file.is_file():
                continue
            content = skill_file.read_text(encoding="utf-8", errors="replace")
            display_name, desc = parse_skill_frontmatter(content, entry.name)
            items.append(
                {
                    "slug": entry.name,
                    "name": display_name,
                    "description": desc,
                    "source": source,
                    "path": str(skill_file),
                }
            )
        return items

    def list_skills(self) -> list[dict[str, Any]]:
        local_items = self._scan_dir(self.local_dir, "local")
        seen = {item["slug"] for item in local_items}
        if not self.include_global:
            return local_items
        for item in self._scan_dir(self.global_dir, "global"):
            if item["slug"] not in seen:
                local_items.append(item)
        return local_items

    def _resolve_skill_file(self, name: str) -> tuple[Path, str]:
        slug = self.validate_slug(name)
        local_file = self.local_dir / slug / "SKILL.md"
        if local_file.is_file():
            return local_file, "local"
        if self.include_global:
            global_file = self.global_dir / slug / "SKILL.md"
            if global_file.is_file():
                return global_file, "global"
        raise FileNotFoundError(f"Skill '{slug}' not found.")

    def read_skill(self, name: str) -> dict[str, Any]:
        skill_file, source = self._resolve_skill_file(name)
        content = skill_file.read_text(encoding="utf-8", errors="replace")
        display_name, desc = parse_skill_frontmatter(content, skill_file.parent.name)
        return {
            "slug": skill_file.parent.name,
            "name": display_name,
            "description": desc,
            "source": source,
            "path": str(skill_file),
            "content": content,
        }

    def save_skill(self, name: str, content: str) -> dict[str, Any]:
        slug = self.validate_slug(name)
        if not content.strip():
            raise ValueError("Skill content cannot be empty.")
        skill_dir = self.local_dir / slug
        skill_dir.mkdir(parents=True, exist_ok=True)
        skill_file = skill_dir / "SKILL.md"
        skill_file.write_text(content, encoding="utf-8")
        display_name, desc = parse_skill_frontmatter(content, slug)
        return {
            "slug": slug,
            "name": display_name,
            "description": desc,
            "source": "local",
            "path": str(skill_file),
        }

    def delete_skill(self, name: str) -> bool:
        slug = self.validate_slug(name)
        skill_dir = self.local_dir / slug
        if not skill_dir.is_dir():
            return False
        shutil.rmtree(skill_dir)
        return True


def register_skill_tools(mcp_server: Any, ctx: RuntimeContext) -> SkillManager:
    manager = SkillManager(
        base_dir=ctx.base_dir,
        include_global=ctx.config.include_global_skills,
    )

    @mcp_server.tool()
    async def list_skills() -> list[dict[str, Any]]:
        """List all installed permanent skills (local and global SKILL.md)."""
        return await execute_with_guardrails(ctx, "list_skills", {}, manager.list_skills)

    @mcp_server.tool()
    async def read_skill(name: str) -> dict[str, Any]:
        """Read the full SKILL.md instructions for a named skill before executing a matching task."""
        return await execute_with_guardrails(
            ctx, "read_skill", {"name": name}, lambda: manager.read_skill(name)
        )

    @mcp_server.tool()
    async def save_skill(name: str, content: str) -> dict[str, Any]:
        """Create or update a permanent local skill in skills/<name>/SKILL.md."""
        def _save() -> dict[str, Any]:
            if ctx.config.access_scope == "read_only":
                raise SecurityError("save_skill blocked when access_scope is 'read_only'.")
            return manager.save_skill(name, content)

        return await execute_with_guardrails(
            ctx, "save_skill", {"name": name, "chars": len(content)}, _save
        )

    @mcp_server.tool()
    async def delete_skill(name: str) -> dict[str, Any]:
        """Delete a local permanent skill from skills/<name>/."""
        def _delete() -> dict[str, Any]:
            if ctx.config.access_scope == "read_only":
                raise SecurityError("delete_skill blocked when access_scope is 'read_only'.")
            deleted = manager.delete_skill(name)
            return {"deleted": deleted, "slug": name}

        return await execute_with_guardrails(
            ctx, "delete_skill", {"name": name}, _delete
        )

    return manager
