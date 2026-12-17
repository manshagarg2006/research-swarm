"""Evidence Verification Agent."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.evidence_verifier import verify_claims


class EvidenceVerificationAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        claims = self.ctx.claims()
        sources = {s["id"]: s for s in self.ctx.sources()}
        passages: dict[str, list[str]] = {}
        for p in self.ctx.repo.passages(rid):
            passages.setdefault(p["source_id"], []).append(p["text"])
        # Sources reused from an earlier run keep their retrieved text in that run: verify against it.
        for sid, s in sources.items():
            if s.get("reused_from") and sid not in passages:
                txt = [p["text"] for p in self.ctx.repo.passages(s["reused_from"], sid)]
                if txt:
                    passages[sid] = txt
        joined = {k: "\n".join(v) for k, v in passages.items()}
        outcomes = verify_claims(claims, sources=sources, passages_by_source=joined, contradictions=self.ctx.repo.contradictions(rid))
        changed = 0
        for o in outcomes:
            self.ctx.repo.update_claim(rid, o["claim_id"], verification=o["new"], assessment=o["assessment"])
            if o["new"] != o["old"]:
                changed += 1
                self.ctx.repo.log_verification(rid, o["claim_id"], self.id, o["old"], o["new"], o["reason"])
        dist = Counter(o["new"] for o in outcomes)
        self.ctx.emit("verification", f"verification statuses: {dict(dist)}", agent_id=self.id, data=dict(dist))
        return result(f"classified {len(outcomes)} claims ({changed} changed): {dict(dist)}", outputs={"distribution": dict(dist)},
                      confidence="moderate",
                      uncertainty="Verification checks grounding and independent corroboration, not real-world truth.")
