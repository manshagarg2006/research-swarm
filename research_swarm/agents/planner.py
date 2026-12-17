"""Chief Research Orchestrator agent: allocation, coverage monitoring and the completion report."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task

SEARCH_AGENTS = ["google_scout", "bing_scout", "duckduckgo_scout", "brave_scout", "global_web", "news", "government",
                 "academic_scout", "scientific_scout", "empirical", "meta_analysis"]


def allocate(angles: list[str], agents: list[str], per_agent: int = 3) -> dict[str, list[str]]:
    """Give each search agent a distinct, rotating subset of angles so that
    coverage is complete while assignments differ between agents."""
    if not angles:
        return {a: [] for a in agents}
    out: dict[str, list[str]] = {}
    n = len(angles)
    k = min(per_agent, n)
    for i, a in enumerate(agents):
        start = (i * k) % n
        out[a] = [angles[(start + j) % n] for j in range(k)]
    covered = {x for v in out.values() for x in v}
    missing = [x for x in angles if x not in covered]
    for i, m in enumerate(missing):
        out[agents[i % len(agents)]].append(m)
    return out


class ChiefOrchestratorAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        if task.wave == "planning":
            return await self.allocate(task)
        return self.completion_report(task)

    async def allocate(self, task: Task) -> dict[str, Any]:
        enabled = task.payload.get("enabled_agents", [])
        searchers = [a for a in SEARCH_AGENTS if a in enabled]
        angles = self.ctx.angles
        assignments = allocate(angles, searchers, per_agent=max(2, min(4, len(angles) // 2 + 1)))
        await self.ctx.update_plan(assignments=assignments)
        for agent_id, a in assignments.items():
            self.ctx.repo.upsert_agent_state(self.ctx.run_id, agent_id, objective=f"Angles: {', '.join(a)}"[:300])
        avail = self.ctx.search.availability()
        usable = [p for p, v in avail.items() if v["configured"]]
        unusable = {p: v["reason"] for p, v in avail.items() if not v["configured"]}
        await self.ctx.update_plan(provider_availability={"usable": usable, "unconfigured": unusable})
        return result(f"allocated {len(angles)} angles across {len(searchers)} search agents; "
                      f"{len(usable)} providers usable, {len(unusable)} need configuration",
                      outputs={"assignments": assignments, "unconfigured_providers": unusable}, confidence="high")

    def completion_report(self, task: Task) -> dict[str, Any]:
        run = self.ctx.repo.get_run(self.ctx.run_id) or {}
        counts = self.ctx.counts()
        plan = self.ctx.plan
        report = {"stop_reason": plan.get("stop_reason") or run.get("stop_reason"), "counts": counts,
                  "budget": self.ctx.budget.as_dict(), "decisions": plan.get("decisions", {}),
                  "coverage": self.ctx.search.coverage(self.ctx.run_id)}
        return result(f"investigation complete: {counts['sources']} sources, {counts['claims']} claims, "
                      f"{counts['contradictions']} disagreements. Stop reason: {report['stop_reason']}",
                      outputs=report, confidence="high")
