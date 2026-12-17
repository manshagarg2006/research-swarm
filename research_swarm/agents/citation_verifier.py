"""Citation Verification Agent: DOIs resolve to the right work; in-text citations match references."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.citation_verifier import doi_check, match_in_text_citation


class CitationVerifierAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        counts: Counter = Counter()
        cr = self.ctx.search.providers.get("crossref")
        dois = [s for s in self.ctx.sources() if s.get("doi") and s.get("title")]
        dois.sort(key=lambda s: -(s.get("relevance") or 0))
        for s in dois[:15]:
            meta = s.get("metadata") or {}
            if meta.get("doi_check"):
                counts[meta["doi_check"]["status"]] += 1
                continue
            if not cr or not self.ctx.search.usable("crossref") or not self.ctx.budget.can_query(self.id, 20):
                counts["doi_not_checked"] += 1
                continue
            self.ctx.budget.use_query(self.id)
            self.progress(0.4, current_query=f"crossref DOI {s['doi']}")
            try:
                rec = await cr.lookup_doi(s["doi"])
            except Exception as exc:  # noqa: BLE001
                counts["doi_lookup_failed"] += 1
                self.ctx.emit("error", f"crossref lookup failed for {s['doi']}: {exc.__class__.__name__}", agent_id=self.id)
                continue
            chk = doi_check(s["title"], rec)
            counts[chk["status"]] += 1
            self.ctx.repo.update_source(rid, s["id"], metadata={**meta, "doi_check": chk})
            if chk["status"] in ("retracted", "doi_title_mismatch"):
                self.ctx.emit("verification", f"citation problem for {s['doi']}: {chk['status']}", agent_id=self.id, data=chk)
        # in-text citations inside claims vs the reference list of their documents
        refs_by_doc = {d["id"]: (d.get("metadata") or {}).get("references") or [] for d in self.ctx.repo.documents(rid)}
        for c in self.ctx.claims():
            cites = [q for q in (c.get("qualifiers") or []) if q.get("type") == "in_text_citation"]
            if not cites or not c.get("doc_id"):
                continue
            refs = refs_by_doc.get(c["doc_id"], [])
            if not refs:
                # No reference list could be parsed from this document: the citation cannot be checked.
                counts["citation_not_checkable"] += len(cites[0]["citations"][:3])
                continue
            for cit in cites[0]["citations"][:3]:
                m = match_in_text_citation(cit, refs)
                counts["citation_matched" if m else "citation_unmatched"] += 1
                if not m:
                    flags = list(set((c.get("flags") or []) + ["citation:unmatched_in_text_citation"]))
                    self.ctx.repo.update_claim(rid, c["id"], flags=flags)
        await self.ctx.update_plan(citation_checks=dict(counts))
        return result(f"citation checks: {dict(counts)}", outputs=dict(counts), confidence="moderate",
                      uncertainty="Reference-list parsing is best effort; unmatched citations need human checking.")
