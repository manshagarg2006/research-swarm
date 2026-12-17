"""Citation Network Agent: influential papers and citation links (OpenAlex / Semantic Scholar)."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..utils.canonicalization import stable_id


class CitationNetworkAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        academic = [s for s in self.ctx.sources() if s.get("result_type") == "academic"]
        if not academic:
            return result("no academic sources to expand", confidence="low")
        seeds = sorted(academic, key=lambda s: (s.get("relevance") or 0) * (1 + (s.get("citations") or 0) ** 0.3), reverse=True)[:4]
        added, edges, checked = 0, 0, 0
        oa = self.ctx.search.providers.get("openalex")
        for seed in seeds:
            meta = seed.get("metadata") or {}
            oid = meta.get("openalex_id")
            angle = self.angle_for_source(seed["id"])
            if oa is None or not oid or not self.ctx.search.usable("openalex") or not self.ctx.budget.can_query(self.id, 12):
                continue
            for mode in ("cited_by", "references"):
                self.ctx.budget.use_query(self.id)
                self.progress(0.4, current_query=f"openalex {mode} {oid}")
                try:
                    if mode == "cited_by":
                        works = await oa.cited_by(oid, limit=5)
                    else:
                        works = await oa.works_by_ids((meta.get("referenced_works") or [])[:8])
                except Exception as exc:  # noqa: BLE001
                    self.ctx.emit("error", f"openalex {mode} failed: {exc.__class__.__name__}", agent_id=self.id)
                    continue
                checked += 1
                self.ctx.repo.log_search(self.ctx.run_id, agent_id=self.id, provider="openalex", query=f"{mode}:{oid}",
                                         angle=angle, query_type="citation", status="ok" if works else "empty",
                                         n_results=len(works))
                for w in works:
                    rec = w.to_source(query=f"{mode}:{oid}", agent_id=self.id, angle=angle)
                    rec["relevance"] = round((seed.get("relevance") or 0) * 0.8, 3)
                    if self.ctx.repo.upsert_source(self.ctx.run_id, rec):
                        added += 1
                    self.ctx.repo.add_source_hit(self.ctx.run_id, rec["id"], "openalex", f"{mode}:{oid}", w.rank, self.id, angle)
                    src, dst = (rec["id"], seed["id"]) if mode == "cited_by" else (seed["id"], rec["id"])
                    self.ctx.repo.upsert_relation(self.ctx.run_id, {"id": stable_id(src, dst, "cites", prefix="rel_"), "src": src,
                                                                    "src_type": "source", "dst": dst, "dst_type": "source",
                                                                    "type": "cites", "source_id": src})
                    edges += 1
        influential = sorted(academic, key=lambda s: s.get("citations") or 0, reverse=True)[:10]
        authors: dict[str, int] = {}
        for s in academic:
            for a in (s.get("authors") or [])[:5]:
                authors[a] = authors.get(a, 0) + (s.get("citations") or 0) + 1
        top_authors = sorted(authors.items(), key=lambda x: -x[1])[:10]
        await self.ctx.update_plan(citation_network={
            "influential": [{"id": s["id"], "title": s.get("title"), "citations": s.get("citations"), "year": s.get("year")} for s in influential],
            "top_authors": top_authors, "seeds": [s["id"] for s in seeds]})
        self.ctx.repo.incr_agent(self.ctx.run_id, self.id, sources_found=added)
        return result(f"followed {checked} citation lists from {len(seeds)} seed papers; {added} new sources, {edges} citation edges",
                      outputs={"influential": [s["title"] for s in influential[:5]], "top_authors": top_authors[:5]},
                      provenance=[s["id"] for s in seeds], confidence="moderate",
                      uncertainty="Citation counts come from OpenAlex and differ between indexes.")
