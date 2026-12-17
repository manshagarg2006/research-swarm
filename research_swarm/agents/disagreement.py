"""Disagreement Resolution Agent: detect, classify and debate conflicting evidence."""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence import nlp
from ..intelligence.contradiction_detector import CATEGORIES, detect_contradictions
from ..models.local_inference import classify_contradiction
from ..utils.canonicalization import independence_key

FOLLOWUP = {
    "direct_outcome_conflict": "Find primary data measuring the same outcome for the same population and period.",
    "methodological_divergence": "Compare study designs; look for a study using a stronger design on the same question.",
    "scope_or_context_split": "Check whether both claims hold in their own geography/segment; avoid generalising across contexts.",
    "temporal_shift": "Find the most recent measurement; the earlier claim may be outdated.",
    "conflicting_definitions": "Align definitions before comparing; find a source that states both.",
    "conflicting_numerical_estimates": "Trace each figure to its original dataset and check units, scope and base year.",
    "different_causal_explanations": "Look for studies that test the competing causes directly.",
    "conflicting_expert_interpretations": "Separate the shared data from each interpretation; seek independent analysis.",
}


def side(c: dict[str, Any], s: dict[str, Any]) -> dict[str, Any]:
    meth = s.get("methodology") or {}
    return {"claim_id": c["id"], "text": c["text"], "source_id": s.get("id"), "title": s.get("title"), "url": s.get("url"),
            "domain": s.get("domain"), "published": s.get("published") or s.get("year"),
            "methodology": c.get("study_design") or meth.get("design") or "not stated",
            "sample_size": meth.get("sample_size") or next((m[2:] for m in (c.get("method_cues") or []) if m.startswith("n=")), None),
            "population": c.get("population") or meth.get("population"), "geography": c.get("geography"),
            "definition_cue": bool(nlp.DEFINITION_RE.search(c["text"])), "evidence_basis": c.get("evidence_basis"),
            "verification": c.get("verification"), "reliability": (s.get("reliability") or {}).get("score"),
            "limitations": [f for f in (c.get("flags") or []) if f.startswith("critical:")] + (["hedged"] if c.get("hedged") else [])}


class DisagreementAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        claims = [c for c in self.ctx.claims() if c.get("verification") not in ("unsupported",)]
        sources = {s["id"]: s for s in self.ctx.sources()}
        domains = {sid: independence_key(s) or sid for sid, s in sources.items()}
        years = {sid: s.get("year") for sid, s in sources.items() if s.get("year")}
        self.progress(0.2, current_task=f"comparing {len(claims)} claims")
        found = detect_contradictions(claims, source_domains=domains, source_years=years)
        by_id = {c["id"]: c for c in claims}
        model_used = 0
        for k, ct in enumerate(found):
            a, b = by_id[ct["claim_a"]], by_id[ct["claim_b"]]
            sa, sb = sources.get(a["source_id"], {}), sources.get(b["source_id"], {})
            if self.ctx.use_local_model and k < 8:
                verdict, ok = await classify_contradiction(self.ctx.gateway, a["text"], b["text"], self.instruction)
                if ok and verdict:
                    model_used += 1
                    ct["model_opinion"] = verdict
                    if verdict.get("category") == "not_a_contradiction" and verdict.get("genuine") == "no":
                        ct["genuine"] = "unclear"
                        ct["severity"] = "low"
            A, B = side(a, sa), side(b, sb)
            ra, rb = A["reliability"] or 0.4, B["reliability"] or 0.4
            if ct["genuine"] == "contextual":
                resolution = "contextual: each claim may hold within its own scope/period/design"
            elif A["verification"] in ("unsupported", "outdated") or B["verification"] in ("unsupported", "outdated"):
                weak = "A" if A["verification"] in ("unsupported", "outdated") else "B"
                resolution = f"leans_{'B' if weak == 'A' else 'A'}: claim {weak} is {A['verification'] if weak == 'A' else B['verification']}"
            elif abs(ra - rb) >= 0.25 and (A["evidence_basis"] == "snippet" or B["evidence_basis"] == "snippet"):
                resolution = f"leans_{'A' if ra > rb else 'B'}: substantially stronger source and evidence access (not conclusive)"
            else:
                resolution = "unresolved: evidence insufficient to decide"
            ct["resolution"] = resolution
            ct["followup"] = FOLLOWUP[ct["category"]]
            ct["debate"] = {
                "A_claims": {"A": A["text"], "B": B["text"]},
                "B_sources": {"A": {k: A[k] for k in ("title", "url", "domain")}, "B": {k: B[k] for k in ("title", "url", "domain")}},
                "C_methodologies": {"A": A["methodology"], "B": B["methodology"]},
                "D_publication_dates": {"A": A["published"], "B": B["published"]},
                "E_sample_sizes": {"A": A["sample_size"], "B": B["sample_size"]},
                "F_populations": {"A": A["population"], "B": B["population"]},
                "G_geographies": {"A": A["geography"], "B": B["geography"]},
                "H_definitions": {"A_defines": A["definition_cue"], "B_defines": B["definition_cue"]},
                "I_supporting_evidence": {"A": (a.get("assessment") or {}).get("corroborating_claims", [])[:5],
                                          "B": (b.get("assessment") or {}).get("corroborating_claims", [])[:5]},
                "J_limitations": {"A": A["limitations"] + [f"evidence: {A['evidence_basis']}"],
                                  "B": B["limitations"] + [f"evidence: {B['evidence_basis']}"]},
                "K_genuine_or_contextual": ct["genuine"],
                "L_further_research": ct["followup"],
                "signals": ct["signals"], "numeric": ct.get("numeric"), "context": ct.get("context"),
                "model_opinion": ct.get("model_opinion"), "sides": {"A": A, "B": B},
            }
            ct["detected_by"] = self.id
            self.ctx.repo.upsert_contradiction(rid, ct)
            self.ctx.emit("contradiction", f"{CATEGORIES[ct['category']]} ({ct['severity']}, {ct['genuine']}): "
                          f"'{a['text'][:70]}' vs '{b['text'][:70]}'", agent_id=self.id, data={"id": ct["id"]})
        cats = Counter(ct["category"] for ct in found)
        return result(f"{len(found)} disagreements between independent sources: {dict(cats)}"
                      + (f"; local model reviewed {model_used}" if model_used else ""),
                      outputs={"categories": dict(cats), "genuine": sum(1 for c in found if c['genuine'] == 'genuine')},
                      confidence="moderate",
                      uncertainty="Only pairs with an explicit conflict signal are reported; subtle disagreements may be missed.")
