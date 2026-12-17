"""Replication Failure Agent: replications, retractions, corrections."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import result
from ..core.task_manager import Task
from .counter_research import CounterAgentBase


class ReplicationAgent(CounterAgentBase):
    max_docs = 1

    async def execute(self, task: Task) -> dict[str, Any]:
        providers = [p for p in ("openalex", "crossref", "europe_pmc") if self.ctx.search.usable(p)]
        angle = self.ctx.angles[0] if self.ctx.angles else ""
        plan = [(providers[i % len(providers)], q, angle) for i, q in enumerate(self.my_queries(angle, "replication"))] if providers else []
        stats = await self.run_counter_queries(plan)
        retracted = [s for s in self.ctx.sources() if s.get("pub_type") == "retraction" or (s.get("metadata") or {}).get("is_retracted")]
        for s in retracted:
            for c in self.ctx.claims():
                if c["source_id"] == s["id"]:
                    self.ctx.repo.update_claim(self.ctx.run_id, c["id"], flags=list(set((c.get("flags") or []) + ["critical:retracted_source"])))
        return result(f"{stats['queries']} replication/retraction searches; {len(retracted)} retracted works in corpus",
                      outputs={"retracted": [s["title"] for s in retracted]}, provenance=stats["source_ids"],
                      confidence="moderate", uncertainty="Replication evidence is sparse outside medicine and psychology.")
