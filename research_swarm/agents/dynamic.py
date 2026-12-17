"""Dynamically created specialist agents.

When gap analysis finds an angle with insufficient coverage, the orchestrator
creates a temporary specialist for it. Specialists operate under the same tool
permissions, budgets and provenance rules as the default team.
"""

from __future__ import annotations

import re
from typing import Any

from ..core.task_manager import Task
from .web_researcher import SearchingAgent

SPECIALIST_TOOLS = ["search:duckduckgo", "search:searxng", "search:openalex", "search:crossref", "search:wikipedia"]


def specialist_spec(angle: str, description: str) -> dict[str, Any]:
    slug = re.sub(r"[^a-z0-9]+", "_", angle.lower()).strip("_")[:30] or "general"
    return {"id": f"specialist_{slug}", "name": f"{angle.title()} Specialist (dynamic)", "department": "Dynamic",
            "class": "DynamicSpecialistAgent", "dynamic": True, "tools": SPECIALIST_TOOLS, "angle": angle,
            "instruction": f"Temporary specialist created to close the gap: {description}. Find primary and academic "
                           f"evidence on '{angle}' specifically. Same budget, security and provenance rules apply."}


class DynamicSpecialistAgent(SearchingAgent):
    styles = ["broad", "academic"]

    def plan_queries(self, task: Task) -> list[tuple[str, dict[str, str], str]]:
        angle = self.spec.get("angle") or (self.ctx.angles[0] if self.ctx.angles else "")
        providers = [p for p in self.provider_plan() if self.ctx.search.usable(p)]
        if not providers:
            return []
        plan = [(providers[i % len(providers)], {"q": q, "type": "follow_up"}, a)
                for i, (q, a) in enumerate(task.payload.get("followup_queries", []))]
        for si, style in enumerate(self.styles):
            for qi, q in enumerate(self.my_queries(angle, style)[:1]):
                prov = "openalex" if style == "academic" and "openalex" in providers else providers[(si + qi) % len(providers)]
                plan.append((prov, q, angle))
        return plan
