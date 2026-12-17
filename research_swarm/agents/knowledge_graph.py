"""Knowledge Graph Agent."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.knowledge_graph import build_graph_edges


class KnowledgeGraphAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        sources, claims = self.ctx.sources(), self.ctx.claims()
        entities = {e["id"]: e for e in self.ctx.repo.entities(rid)}
        refs = {d["source_id"]: (d.get("metadata") or {}).get("references") or [] for d in self.ctx.repo.documents(rid)}
        edges = build_graph_edges(sources=sources, claims=claims, mentions=self.ctx.repo.entity_mentions(rid), entities=entities,
                                  contradictions=self.ctx.repo.contradictions(rid), angles=self.ctx.angles,
                                  references_by_source=refs)
        for e in edges:
            self.ctx.repo.upsert_relation(rid, e)
        types = Counter(e["type"] for e in edges)
        return result(f"{len(edges)} provenance-carrying relationships: {dict(types)}", outputs={"types": dict(types)},
                      confidence="moderate", uncertainty="Entity-entity relations are co-mention based unless a pattern matched.")
