"""Academic Literature Scout and Meta-Analysis Agent."""

from __future__ import annotations

from typing import Any

from ..core.task_manager import Task
from .web_researcher import SearchingAgent


class AcademicScoutAgent(SearchingAgent):
    styles = ["academic"]


class MetaAnalysisAgent(SearchingAgent):
    styles = ["meta"]

    def plan_queries(self, task: Task) -> list[tuple[str, dict[str, str], str]]:
        plan = super().plan_queries(task)
        # meta-analysis queries are topic-level: keep one per query text
        seen, out = set(), []
        for p, q, a in plan:
            if q["q"] not in seen:
                seen.add(q["q"])
                out.append((p, q, a))
        return out

    async def execute(self, task: Task) -> dict[str, Any]:
        res = await super().execute(task)
        n = sum(1 for s in self.ctx.sources() if s.get("pub_type") in ("meta_analysis", "systematic_review"))
        res["outputs"]["reviews_in_corpus"] = n
        res["summary"] += f"; {n} systematic reviews/meta-analyses now in corpus"
        return res
