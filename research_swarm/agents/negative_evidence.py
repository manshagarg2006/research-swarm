"""Negative Evidence Scout: failures, null results and unsuccessful outcomes."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import result
from ..core.task_manager import Task
from .counter_research import CounterAgentBase


class NegativeEvidenceAgent(CounterAgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        providers = [p for p in ("openalex", "duckduckgo", "gdelt") if self.ctx.search.usable(p)]
        plan = []
        for i, angle in enumerate(self.ctx.angles[:4]):
            for j, q in enumerate(self.my_queries(angle, "negative")[:1] + self.my_queries(angle, "critical")[:1]):
                if providers:
                    plan.append((providers[(i + j) % len(providers)], q, angle))
        stats = await self.run_counter_queries(plan)
        critical = sum(1 for c in self.ctx.claims() if c.get("polarity") in ("critical", "mixed"))
        return result(f"{stats['queries']} negative-evidence searches; {stats['new_sources']} new sources; corpus now holds "
                      f"{critical} critical/mixed claims", outputs={k: v for k, v in stats.items() if k != "source_ids"},
                      provenance=stats["source_ids"], confidence="moderate",
                      uncertainty="Failures are under-reported; absence of negative evidence is weak evidence.")
