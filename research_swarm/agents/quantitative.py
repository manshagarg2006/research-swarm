"""Quantitative Intelligence Agent: numeric evidence and cross-source comparison."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.quantitative_analyzer import group_comparable, metric_records
from ..utils.canonicalization import stable_id


class QuantitativeAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        claims = self.ctx.claims()
        rows = metric_records(claims)
        groups = group_comparable(rows)
        multi = [g for g in groups if g["independent_sources"] > 1]
        divergent = [g for g in multi if g["divergent"]]
        for g in multi[:15]:
            self.ctx.repo.upsert_finding(self.ctx.run_id, {
                "id": stable_id(self.id, g["metric"], g["unit"] or "", prefix="fnd_"), "agent_id": self.id, "angle": None,
                "statement": f"{g['n']} estimates of '{g['metric']}' ({g['unit']}) from {g['independent_sources']} sources range "
                             f"{g['min']:,.4g}–{g['max']:,.4g} (median {g['median']:,.4g}; spread {g['relative_spread']:.0%})",
                "kind": "quantitative", "claim_ids": [i["claim_id"] for i in g["items"]][:20],
                "confidence": "low" if g["divergent"] else "moderate", "status": "divergent" if g["divergent"] else "consistent"})
        await self.ctx.update_plan(quantitative_summary={"metrics": len(rows), "groups": len(groups), "comparable": len(multi),
                                                         "divergent": len(divergent)})
        return result(f"{len(rows)} metrics in {len(claims)} claims; {len(multi)} comparable groups, {len(divergent)} divergent",
                      outputs={"metrics": len(rows), "comparable_groups": len(multi), "divergent_groups": len(divergent)},
                      confidence="moderate", uncertainty="Grouping uses shared context words; units/definitions may still differ.")
