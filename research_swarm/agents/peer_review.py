"""Cross-Agent Peer Review: the eight-stage research courtroom.

Stage 1  independent conclusions (one per discovering agent and angle, from the
         evidence that agent found)
Stage 2  evidence submission
Stage 3  challenge (counter-research agents challenge each conclusion)
Stage 4  rebuttal
Stage 5  methodological review
Stage 6  source verification
Stage 7  final evidence assessment
Stage 8  uncertainty classification

Majority voting is never used: agreement between agents that rely on the same
sources is reported as agent agreement, not corroboration.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..utils.canonicalization import independence_key, stable_id

STAGES = {1: "independent_conclusions", 2: "evidence_submission", 3: "challenge", 4: "rebuttal",
          5: "methodological_review", 6: "source_verification", 7: "final_assessment", 8: "uncertainty_classification"}
STRONG = {"verified", "strongly_supported"}


class PeerReviewAgent(AgentBase):
    challengers: list[AgentBase] = []

    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        self.ctx.repo.clear_debates(rid)
        claims = {c["id"]: c for c in self.ctx.claims()}
        sources = {s["id"]: s for s in self.ctx.sources()}
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for c in claims.values():
            agents = [f.split(":", 1)[1] for f in (c.get("flags") or []) if f.startswith("source_discovered_by:")] or [c.get("agent_id")]
            for a in agents:
                groups[(a, c.get("angle") or "general")].append(c["id"])
        findings = []
        for (agent, angle), cids in groups.items():
            if len(cids) < 2:
                continue
            pol = Counter(claims[c]["polarity"] for c in cids)
            sup, crit = pol.get("supportive", 0), pol.get("critical", 0) + pol.get("mixed", 0)
            kind = "supportive" if sup > crit * 1.5 else "critical" if crit > sup * 1.5 else "mixed"
            top = sorted(cids, key=lambda c: -(claims[c].get("importance") or 0))[:6]
            f = {"id": stable_id(agent, angle, prefix="fnd_"), "agent_id": agent, "angle": angle, "kind": kind, "claim_ids": top,
                 "statement": f"Evidence found by {agent} on '{angle}' is predominantly {kind} "
                              f"({sup} supportive, {crit} critical/mixed of {len(cids)} claims)."}
            findings.append(f)
            self.ctx.repo.add_debate(rid, 1, STAGES[1], agent, angle, kind, {"finding": f})
            bases = Counter(claims[c].get("evidence_basis") for c in top)
            self.ctx.repo.add_debate(rid, 2, STAGES[2], agent, angle, "evidence",
                                     {"claim_ids": top, "evidence_basis": dict(bases),
                                      "sources": sorted({claims[c]["source_id"] for c in top})})
        challenged = 0
        verdicts: Counter = Counter()
        for f in findings:
            challenges = []
            for ch in self.challengers:
                if ch.id == f["agent_id"]:
                    continue
                cobj = ch.challenge(f, claims, sources)
                if cobj:
                    challenges.append(cobj)
                    self.ctx.repo.add_debate(self.ctx.run_id, 3, STAGES[3], ch.id, f["angle"], cobj["kind"], cobj)
            if challenges:
                challenged += 1
            cids = f["claim_ids"]
            src_ids = {claims[c]["source_id"] for c in cids}
            domains = {independence_key(sources.get(s)) or s for s in src_ids}
            full = sum(1 for c in cids if claims[c].get("evidence_basis") == "full_text")
            corroborators = {d for c in cids for d in ((claims[c].get("assessment") or {}).get("independent_corroboration") or [])}
            rebuttal = (f"{full}/{len(cids)} supporting claims are read from full text; support spans {len(domains)} independent origin(s); "
                        f"{len(corroborators)} independent corroborating domain(s).")
            self.ctx.repo.add_debate(rid, 4, STAGES[4], f["agent_id"], f["angle"], "rebuttal", {"text": rebuttal, "challenges": len(challenges)})
            designs = Counter(claims[c].get("study_design") or (sources.get(claims[c]["source_id"], {}).get("methodology") or {}).get("design") or "not_stated" for c in cids)
            self.ctx.repo.add_debate(rid, 5, STAGES[5], self.id, f["angle"], "methods", {"designs": dict(designs)})
            ver = Counter(claims[c].get("verification") for c in cids)
            self.ctx.repo.add_debate(rid, 6, STAGES[6], "evidence_verifier", f["angle"], "verification", {"statuses": dict(ver)})
            strong = sum(ver.get(s, 0) for s in STRONG)
            if any(ch["kind"] == "counter_evidence" for ch in challenges) and strong < len(cids) / 2:
                verdict = "unresolved_disagreement"
            elif strong >= 2 and len(corroborators) >= 1:
                verdict = "independently_corroborated"
            elif strong >= 1:
                verdict = "verified_fact_single_source" if len(domains) == 1 else "supported_interpretation"
            elif all(claims[c].get("evidence_basis") == "snippet" for c in cids):
                verdict = "unverified_leads"
            else:
                verdict = "analytical_interpretation"
            verdicts[verdict] += 1
            self.ctx.repo.add_debate(rid, 7, STAGES[7], self.id, f["angle"], verdict, {"finding_id": f["id"], "strong_claims": strong})
            unc = "low" if verdict == "independently_corroborated" and not challenges else \
                  "high" if verdict in ("unresolved_disagreement", "unverified_leads") else "moderate"
            self.ctx.repo.add_debate(rid, 8, STAGES[8], self.id, f["angle"], unc, {"finding_id": f["id"]})
            f.update(challenged=int(bool(challenges)), status=verdict, confidence={"low": "high", "moderate": "moderate", "high": "low"}[unc])
            self.ctx.repo.upsert_finding(rid, f)
        # agent agreement vs source agreement per angle
        by_angle: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for f in findings:
            by_angle[f["angle"]].append(f)
        agreement = {}
        for angle, fs in by_angle.items():
            kinds = Counter(f["kind"] for f in fs)
            shared = set.intersection(*[{claims[c]["source_id"] for c in f["claim_ids"]} for f in fs]) if len(fs) > 1 else set()
            agreement[angle] = {"agents": len(fs), "directions": dict(kinds),
                                "agent_agreement": len(kinds) == 1 and len(fs) > 1,
                                "agreement_from_shared_sources": bool(shared),
                                "note": "agents agree but rely on shared sources: not independent corroboration" if shared and len(kinds) == 1 else ""}
        await self.ctx.update_plan(peer_review={"findings": len(findings), "challenged": challenged, "verdicts": dict(verdicts),
                                                "agreement": agreement})
        self.ctx.emit("peer_review", f"courtroom: {len(findings)} conclusions, {challenged} challenged; verdicts {dict(verdicts)}", agent_id=self.id)
        return result(f"reviewed {len(findings)} agent conclusions; {challenged} challenged; {dict(verdicts)}",
                      outputs={"verdicts": dict(verdicts), "agreement": agreement}, confidence="moderate",
                      uncertainty="Agent agreement is never treated as evidence; only independent sources count.")
