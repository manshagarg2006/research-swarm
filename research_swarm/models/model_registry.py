"""Model registry: configured preferences + models actually installed in Ollama."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ModelInfo:
    name: str
    family: str
    parameter_size: str = ""
    quantization: str = ""
    context_length: int | None = None
    size_bytes: int = 0
    capabilities: list[str] = field(default_factory=list)
    licence: str = ""


class ModelRegistry:
    def __init__(self, models_cfg: dict[str, Any]):
        self.cfg = models_cfg or {}
        self.installed: dict[str, ModelInfo] = {}

    def families(self) -> dict[str, Any]:
        return self.cfg.get("families", {})

    def family_of(self, name: str) -> str:
        low = name.lower()
        for fam in self.families():
            if low.startswith(fam):
                return fam
        return low.split(":")[0]

    def register_installed(self, tags_payload: dict[str, Any]) -> None:
        self.installed.clear()
        for m in tags_payload.get("models", []):
            details = m.get("details", {}) or {}
            fam = self.family_of(m.get("name", ""))
            self.installed[m["name"]] = ModelInfo(
                name=m["name"], family=fam, parameter_size=details.get("parameter_size", ""),
                quantization=details.get("quantization_level", ""), context_length=details.get("context_length"),
                size_bytes=m.get("size", 0), capabilities=m.get("capabilities", []) or [],
                licence=self.families().get(fam, {}).get("licence", "see model card"),
            )

    def select(self, requested: str | None = None, agent_id: str | None = None) -> str | None:
        """Pick an installed model: explicit request > agent assignment > default > preference order."""
        candidates: list[str] = []
        if requested:
            candidates.append(requested)
        if agent_id:
            assigned = (self.cfg.get("agent_assignments", {}).get(agent_id) or {}).get("model")
            if assigned:
                candidates.append(assigned)
        if self.cfg.get("default_model"):
            candidates.append(self.cfg["default_model"])
        for c in candidates:
            if c in self.installed:
                return c
            match = next((n for n in self.installed if n.split(":")[0] == c.split(":")[0] and ":" not in c), None)
            if match:
                return match
        names = list(self.installed)
        for pattern in self.cfg.get("preferred", []):
            for n in names:
                if n.lower().startswith(pattern.lower()) and "embed" not in n.lower():
                    return n
        non_embed = [n for n in names if "embed" not in n.lower()]
        return non_embed[0] if non_embed else None

    def context_tokens(self, name: str) -> int:
        info = self.installed.get(name)
        if info and info.context_length:
            return int(info.context_length)
        return int(self.cfg.get("default_context_tokens", 8192))

    def as_list(self) -> list[dict[str, Any]]:
        return [vars(m) for m in self.installed.values()]
