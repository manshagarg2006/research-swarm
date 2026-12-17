"""Empirical Research Agent: prioritises measurable, empirical studies."""

from __future__ import annotations

from typing import Any

from ..core.task_manager import Task
from .web_researcher import SearchingAgent


class EmpiricalResearchAgent(SearchingAgent):
    styles = ["empirical"]

    async def execute(self, task: Task) -> dict[str, Any]:
        res = await super().execute(task)
        # Boost relevance of sources whose abstracts show empirical designs so the harvester prioritises them.
        from ..intelligence import nlp

        boosted = 0
        for s in self.ctx.sources():
            text = f"{s.get('title') or ''} {s.get('abstract') or ''}"
            design = nlp.study_design(text)
            if design and design not in ("simulation_modelling", "market_estimate") and s.get("result_type") == "academic":
                self.ctx.repo.update_source(self.ctx.run_id, s["id"], relevance=min(1.0, (s.get("relevance") or 0) + 0.1))
                boosted += 1
        res["outputs"]["empirical_sources_prioritised"] = boosted
        return res
