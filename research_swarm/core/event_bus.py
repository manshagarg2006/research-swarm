"""Event bus. Every event is persisted (so the dashboard can show runs started
from the CLI in another process) and fanned out to in-process subscribers.
Only real, recorded activity is ever emitted.
"""

from __future__ import annotations

import asyncio
from typing import Any

from ..storage.repositories import Repository
from ..utils.logging import get_logger

log = get_logger("research_swarm.events")

EVENT_TYPES = {
    "run", "wave", "plan", "agent", "search", "search_result", "academic", "download", "extraction", "claims",
    "entities", "contradiction", "peer_review", "verification", "gap", "follow_up", "report", "error", "checkpoint",
    "resource", "memory", "model", "dynamic_agent", "audit",
}


class EventBus:
    def __init__(self, repo: Repository, *, echo: bool = False):
        self.repo = repo
        self.echo = echo
        self._subscribers: list[asyncio.Queue] = []

    def emit(self, run_id: str | None, type_: str, message: str, *, agent_id: str | None = None,
             data: dict[str, Any] | None = None) -> int:
        eid = self.repo.add_event(run_id, type_, message, agent_id, data)
        if self.echo:
            who = f"[{agent_id}] " if agent_id else ""
            log.info("%-13s %s%s", type_, who, message)
        evt = {"id": eid, "run_id": run_id, "type": type_, "agent_id": agent_id, "message": message, "data": data or {}}
        for q in list(self._subscribers):
            try:
                q.put_nowait(evt)
            except asyncio.QueueFull:
                pass
        return eid

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=1000)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subscribers:
            self._subscribers.remove(q)
