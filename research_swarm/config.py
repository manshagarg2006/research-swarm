"""Configuration loading.

Settings come from ``config/*.yaml`` and may be overridden by environment
variables named ``RS_<SECTION>__<KEY>``. The project home (where ``config/``,
``data/`` and ``runs/`` live) is resolved from ``RS_HOME``, else the current
directory if it contains ``config/settings.yaml``, else the repository root.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

PACKAGE_ROOT = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_ROOT.parent


def project_home() -> Path:
    env = os.environ.get("RS_HOME")
    if env:
        return Path(env).expanduser().resolve()
    cwd = Path.cwd()
    if (cwd / "config" / "settings.yaml").exists():
        return cwd
    return REPO_ROOT


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def _coerce(value: str) -> Any:
    low = value.lower()
    if low in {"true", "false"}:
        return low == "true"
    for cast in (int, float):
        try:
            return cast(value)
        except ValueError:
            pass
    return value


def _apply_env_overrides(settings: dict[str, Any]) -> dict[str, Any]:
    for key, value in os.environ.items():
        if not key.startswith("RS_") or "__" not in key:
            continue
        section, _, name = key[3:].lower().partition("__")
        settings.setdefault(section, {})
        if isinstance(settings[section], dict):
            settings[section][name] = _coerce(value)
    return settings


@dataclass
class Config:
    home: Path
    settings: dict[str, Any]
    agents: dict[str, Any]
    models: dict[str, Any]
    sources: dict[str, Any]
    modes: dict[str, Any]
    extra: dict[str, Any] = field(default_factory=dict)

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.settings
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    @property
    def data_dir(self) -> Path:
        p = self.home / self.get("app.data_dir", "data")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def runs_dir(self) -> Path:
        p = self.home / self.get("app.runs_dir", "runs")
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def db_path(self) -> Path:
        return self.data_dir / "research_swarm.db"

    def agent_specs(self) -> list[dict[str, Any]]:
        return list(self.agents.get("agents", []))

    def agent_spec(self, agent_id: str) -> dict[str, Any] | None:
        return next((a for a in self.agent_specs() if a["id"] == agent_id), None)

    def mode(self, name: str) -> dict[str, Any]:
        modes = self.modes.get("modes", {})
        if name not in modes:
            raise KeyError(f"Unknown research mode '{name}'. Available: {', '.join(modes)}")
        return copy.deepcopy(modes[name])

    def provider(self, name: str) -> dict[str, Any]:
        return dict(self.sources.get("providers", {}).get(name, {}))

    def user_agent(self) -> str:
        contact = (self.get("app.contact_email") or "").strip()
        base = "ResearchSwarm/0.1 (+https://github.com/research-swarm/research_swarm)"
        return f"{base} {contact}".strip() if contact else base


def load_config(home: Path | None = None) -> Config:
    home = home or project_home()
    cfg_dir = home / "config"
    if not (cfg_dir / "settings.yaml").exists():
        cfg_dir = REPO_ROOT / "config"
    settings = _apply_env_overrides(_load_yaml(cfg_dir / "settings.yaml"))
    return Config(
        home=home,
        settings=settings,
        agents=_load_yaml(cfg_dir / "agents.yaml"),
        models=_load_yaml(cfg_dir / "models.yaml"),
        sources=_load_yaml(cfg_dir / "search_sources.yaml"),
        modes=_load_yaml(cfg_dir / "research_modes.yaml"),
    )


@lru_cache(maxsize=1)
def get_config() -> Config:
    return load_config()
