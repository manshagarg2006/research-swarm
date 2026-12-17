"""Research Gap Detector."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.coverage_analyzer import angle_coverage
from ..utils.canonicalization import stable_id


class GapDetectorAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        angles = self.ctx.angles
        sources = self.ctx.sources()
        claims = self.ctx.claims()
        cov = angle_coverage(angles, sources, claims, self.ctx.repo.source_hits(rid),
                             int(self.ctx.mode_cfg.get("min_angle_coverage", 3)))
        want_academic = any(a in (self.ctx.mode_cfg.get("agents") or []) for a in ("academic_scout",)) or \
            self.ctx.mode_cfg.get("agents") == "all"
        gaps: list[dict[str, Any]] = []
        for a, v in cov.items():
            if not v["covered"]:
                gaps.append({"angle": a, "kind": "insufficient_coverage", "priority": 1.0 - min(1, v["full_text_or_abstract"] / 3),
                             "description": f"'{a}' has evidence from only {v['sources_with_claims']} source(s) "
                                            f"({v['full_text_or_abstract']} read in full or abstract)"})
            if v["claims"] and not v["critical_claims"]:
                gaps.append({"angle": a, "kind": "missing_counter_evidence", "priority": 0.6,
                             "description": f"no critical or mixed evidence found for '{a}'"})
            if want_academic and not v["academic_sources"]:
                gaps.append({"angle": a, "kind": "missing_academic", "priority": 0.5,
                             "description": f"no academic source supports any claim on '{a}'"})
        # single-source important claims
        by_src = Counter()
        for c in sorted(claims, key=lambda c: -(c.get("importance") or 0))[:15]:
            if not (c.get("assessment") or {}).get("independent_corroboration"):
                by_src[c["angle"]] += 1
        for a, n in by_src.items():
            if n >= 3:
                gaps.append({"angle": a, "kind": "single_source_claims", "priority": 0.55,
                             "description": f"{n} of the most important claims on '{a}' have no independent corroboration"})
        for h in self.ctx.hypotheses:
            if h.get("angle") and cov.get(h["angle"], {}).get("claims", 0) == 0:
                gaps.append({"angle": h["angle"], "kind": "untested_hypothesis", "priority": 0.7,
                             "description": f"hypothesis {h.get('id')} untested: {h.get('statement', '')[:120]}"})
        for ct in self.ctx.repo.contradictions(rid):
            if ct.get("severity") == "high" and (ct.get("resolution") or "").startswith("unresolved"):
                gaps.append({"angle": None, "kind": "unresolved_disagreement", "priority": 0.65,
                             "description": f"unresolved high-severity disagreement {ct['id']}: {ct.get('followup')}"})
        existing = {g["id"]: g for g in self.ctx.repo.gaps(rid)}
        current_ids = set()
        for g in gaps:
            g["id"] = stable_id(g["kind"], g.get("angle") or "", g["description"][:60] if g["kind"] in ("unresolved_disagreement", "untested_hypothesis") else "", prefix="gap_")
            g["wave"] = task.wave
            g["round"] = task.round
            g["status"] = "open"
            current_ids.add(g["id"])
            self.ctx.repo.upsert_gap(rid, g)
        closed = 0
        for gid, g in existing.items():
            if gid not in current_ids and g.get("status") == "open":
                g["status"] = "closed"
                g["followup_queries"] = g.get("followup_queries")
                self.ctx.repo.upsert_gap(rid, g)
                closed += 1
        await self.ctx.update_plan(coverage=cov)
        for g in gaps[:6]:
            self.ctx.emit("gap", f"{g['kind']}: {g['description'][:150]}", agent_id=self.id)
        return result(f"{len(gaps)} open gaps ({closed} closed since last round); "
                      f"{sum(1 for v in cov.values() if v['covered'])}/{len(cov)} angles covered",
                      outputs={"gaps": Counter(g["kind"] for g in gaps), "coverage": cov}, confidence="moderate")
