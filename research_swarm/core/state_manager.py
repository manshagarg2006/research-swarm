"""Shared research state and the run context handed to every agent.

``RunContext`` bundles the services (repository, search engine, fetcher, local
model gateway, event bus, budgets) and exposes the shared state: objective,
research angles, hypotheses, agent assignments and accessors for sources,
claims, contradictions and gaps stored in the database.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import Config
from ..ingestion.fetcher import SafeFetcher
from ..models.ollama_gateway import OllamaGateway
from ..search.search_engine import SearchEngine
from ..storage.repositories import Repository
from .event_bus import EventBus
from .resource_manager import Budget, ResourceManager


@dataclass
class RunContext:
    run_id: str
    topic: str
    mode: str
    mode_cfg: dict[str, Any]
    config: Config
    repo: Repository
    bus: EventBus
    search: SearchEngine
    fetcher: SafeFetcher
    gateway: OllamaGateway
    resources: ResourceManager
    budget: Budget
    run_dir: Path
    use_local_model: bool = False
    fetch_sem: asyncio.Semaphore = field(default_factory=lambda: asyncio.Semaphore(4))
    plan_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    # ------------------------------------------------------------ shared plan
    @property
    def plan(self) -> dict[str, Any]:
        run = self.repo.get_run(self.run_id) or {}
        return run.get("plan") or {}

    def save_plan(self, plan: dict[str, Any]) -> None:
        self.repo.update_run(self.run_id, plan=plan)

    async def update_plan(self, **updates: Any) -> dict[str, Any]:
        async with self.plan_lock:
            plan = self.plan
            plan.update(updates)
            self.save_plan(plan)
            return plan

    @property
    def angles(self) -> list[str]:
        return [a["name"] for a in self.plan.get("angles", [])]

    @property
    def hypotheses(self) -> list[dict[str, Any]]:
        return self.plan.get("hypotheses", [])

    def assignment(self, agent_id: str) -> list[str]:
        return (self.plan.get("assignments") or {}).get(agent_id) or self.angles

    # --------------------------------------------------------------- accessors
    def sources(self) -> list[dict[str, Any]]:
        return self.repo.sources(self.run_id)

    def claims(self) -> list[dict[str, Any]]:
        return self.repo.claims(self.run_id)

    def emit(self, type_: str, message: str, *, agent_id: str | None = None, data: dict[str, Any] | None = None) -> None:
        self.bus.emit(self.run_id, type_, message, agent_id=agent_id, data=data)

    def counts(self) -> dict[str, int]:
        return self.repo.run_counts(self.run_id)
