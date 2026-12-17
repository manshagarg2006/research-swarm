"""Devil's Advocate: alternative explanations and searches for evidence supporting them."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import result
from ..core.task_manager import Task
from ..intelligence import nlp
from ..intelligence.query_builder import topic_core
from ..models.local_inference import alternative_hypotheses
from .counter_research import CounterAgentBase

TEMPLATES = [
    "Apparent success reflects subsidised growth or hype rather than durable economics",
    "Results depend on a specific market context and do not transfer to other countries",
    "Reported figures come from interested parties (vendors, investors) and are not independently verified",
    "Incumbents capture most of the value, leaving little room for new entrants",
    "Costs (compute, data, talent, regulation) rise faster than revenue",
]


class DevilsAdvocateAgent(CounterAgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        conclusions = [c["text"] for c in self.top_claims("supportive", 8)]
        alts, used_model = [], False
        if self.ctx.use_local_model and conclusions:
            alts, used_model = await alternative_hypotheses(self.ctx.gateway, self.ctx.topic, conclusions, self.instruction)
        if not alts:
            alts = TEMPLATES[:4]
        providers = [p for p in ("duckduckgo", "openalex") if self.ctx.search.usable(p)]
        plan = []
        for i, alt in enumerate(alts[:4]):
            if not providers:
                break
            q = f"{topic_core(self.ctx.topic, 3)} {' '.join(nlp.content_terms(alt)[:4])}"
            plan.append((providers[i % len(providers)], {"q": q, "type": "alternative"}, self.ctx.angles[i % max(1, len(self.ctx.angles))] if self.ctx.angles else ""))
        stats = await self.run_counter_queries(plan)
        hyps = self.ctx.hypotheses
        await self.ctx.update_plan(alternative_hypotheses=[{"text": a, "source": "local_model" if used_model else "template"} for a in alts])
        return result(f"proposed {len(alts)} alternative explanations ({'local model' if used_model else 'templates'}); "
                      f"searched {stats['queries']} queries, {stats['new_sources']} new sources",
                      outputs={"alternatives": alts, "hypotheses_considered": len(hyps)}, provenance=stats["source_ids"],
                      confidence="low", uncertainty="Alternatives are hypotheses to test, not findings.")
