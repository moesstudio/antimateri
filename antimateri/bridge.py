"""External MCP bridge configuration registry persisted to mcp_bridges.json."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator


class BridgeConfig(BaseModel):
    name: str
    transport: Literal["stdio", "http"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    url: str | None = None
    enabled: bool = True

    @model_validator(mode="after")
    def validate_transport_fields(self) -> BridgeConfig:
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Bridge name cannot be empty.")
        if self.transport == "stdio" and not (self.command and self.command.strip()):
            raise ValueError("command is required for stdio bridges.")
        if self.transport == "http" and not (self.url and self.url.strip()):
            raise ValueError("url is required for http bridges.")
        return self


class BridgeManager:
    """Manages external MCP server definitions in mcp_bridges.json."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.file_path = base_dir / "mcp_bridges.json"
        self._bridges: dict[str, BridgeConfig] = {}
        self._load()

    def _load(self) -> None:
        if not self.file_path.exists():
            return
        try:
            raw = json.loads(self.file_path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for item in raw:
                    b = BridgeConfig.model_validate(item)
                    self._bridges[b.name] = b
        except Exception:
            self._bridges = {}

    def _save(self) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.file_path.with_suffix(".json.tmp")
        payload = [b.model_dump() for b in self._bridges.values()]
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.file_path)

    def list_bridges(self) -> list[dict[str, Any]]:
        return [b.model_dump() for b in self._bridges.values()]

    def upsert_bridge(self, bridge: BridgeConfig) -> BridgeConfig:
        self._bridges[bridge.name] = bridge
        self._save()
        return bridge

    def delete_bridge(self, name: str) -> bool:
        removed = self._bridges.pop(name, None)
        if removed is None:
            return False
        self._save()
        return True
