"""Source Reliability Agent."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.source_evaluator import evaluate_source
from ..utils.canonicalization import independence_key


class SourceReliabilityAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        sources = self.ctx.sources()
        domains = Counter(independence_key(s) for s in sources)
        tiers: Counter = Counter()
        for s in sources:
            r = evaluate_source(s, domain_counts=domains)
            self.ctx.repo.update_source(self.ctx.run_id, s["id"], reliability=r)
            tiers[r["tier"]] += 1
        return result(f"assessed {len(sources)} sources: {dict(tiers)}", outputs={"tiers": dict(tiers)}, confidence="moderate",
                      uncertainty="Reliability is a transparent heuristic per factor, not a truth score.")
