"""Claim Extraction Agent: claims from documents not yet processed, then abstracts and snippets."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence import claim_extractor


class ClaimExtractionAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        have_claims = {r["source_id"] for r in self.ctx.repo.db.query("SELECT DISTINCT source_id FROM claims WHERE run_id=?", (rid,))}
        docs = [d for d in self.ctx.repo.documents(rid) if d["status"] == "ok" and not d.get("duplicate_of")]
        sources = {s["id"]: s for s in self.ctx.sources()}
        from_docs = from_abs = from_snip = 0
        for d in docs:
            if d["source_id"] in have_claims or d["source_id"] not in sources:
                continue
            passages = [p for p in self.ctx.repo.passages(rid, d["source_id"]) if p["doc_id"] == d["id"]]
            from_docs += self.extract_claims_from_doc(sources[d["source_id"]], d["id"], passages, agent_id=self.id)
            have_claims.add(d["source_id"])
        # Sources without full text: abstracts (academic) and snippets (clearly labelled as snippet evidence).
        min_rel = 0.25
        for s in sorted(sources.values(), key=lambda s: -(s.get("relevance") or 0)):
            if s["id"] in have_claims or (s.get("relevance") or 0) < min_rel:
                continue
            cl = claim_extractor.extract_from_source_record(s, agent_id=self.id, angle=self.angle_for_source(s["id"]),
                                                            topic=self.ctx.topic)
            n = self.store_claims(cl, s["id"], self.id)
            if cl and cl[0]["evidence_basis"] == "abstract":
                from_abs += n
                if s.get("full_text_status") in (None, "not_attempted"):
                    self.ctx.repo.update_source(rid, s["id"], full_text_status="abstract")
            else:
                from_snip += n
        total = from_docs + from_abs + from_snip
        return result(f"{total} new claims: {from_docs} from full text, {from_abs} from abstracts, {from_snip} from snippets",
                      outputs={"full_text": from_docs, "abstract": from_abs, "snippet": from_snip}, confidence="moderate",
                      uncertainty="Snippet claims stay 'unverified' until a full source is read.")
