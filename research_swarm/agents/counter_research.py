"""Counter-research: Contradiction Hunter and Critical Review Agent (plus shared base)."""

from __future__ import annotations

import re
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence import claim_extractor, nlp
from ..intelligence.query_builder import topic_core

ANTONYMS = {"increase": "decrease", "increased": "decreased", "growth": "decline", "grew": "declined", "rise": "fall",
            "profitable": "unprofitable", "profitability": "losses", "success": "failure", "successful": "failed",
            "effective": "ineffective", "improve": "worsen", "improved": "worsened", "benefit": "harm",
            "sustainable": "unsustainable", "advantage": "disadvantage", "higher": "lower", "boost": "reduce",
            "opportunity": "risk", "adoption": "abandonment", "strong": "weak", "efficient": "inefficient"}


class CounterAgentBase(AgentBase):
    """Search, then read: ingest abstracts/snippets of new sources and fetch the best few documents."""

    max_docs = 2

    async def run_counter_queries(self, plan: list[tuple[str, dict[str, str], str]]) -> dict[str, Any]:
        plan = [(p, q, a) for p, q, a in plan if self.ctx.search.usable(p)]
        stats = await self.search_many(plan) if plan else {"queries": 0, "results": 0, "new_sources": 0, "source_ids": [], "statuses": {}}
        new_ids = list(dict.fromkeys(stats["source_ids"]))
        sources = {s["id"]: s for s in self.ctx.sources()}
        fresh = [sources[i] for i in new_ids if i in sources and sources[i].get("full_text_status") in (None, "not_attempted")]
        claims = 0
        for s in fresh:
            cl = claim_extractor.extract_from_source_record(s, agent_id=self.id, angle=self.angle_for_source(s["id"]),
                                                            topic=self.ctx.topic)
            claims += self.store_claims(cl, s["id"], self.id)
        fresh.sort(key=lambda s: ((s.get("relevance") or 0) + (0.5 if s.get("oa_url") else 0)), reverse=True)
        h = await self.harvest(fresh[: self.max_docs], self.max_docs) if fresh else {"ok": 0, "claims": 0}
        stats.update(abstract_claims=claims, documents=h.get("ok", 0), document_claims=h.get("claims", 0))
        return stats

    def top_claims(self, polarity: str | None = "supportive", k: int = 5) -> list[dict[str, Any]]:
        cl = [c for c in self.ctx.claims() if polarity is None or c.get("polarity") == polarity]
        return sorted(cl, key=lambda c: c.get("importance") or 0, reverse=True)[:k]

    def challenge(self, finding: dict[str, Any], claims: dict[str, dict[str, Any]], sources: dict[str, dict[str, Any]]):
        base = super().challenge(finding, claims, sources)
        if base:
            return base
        angle = finding.get("angle")
        counter = [c for c in claims.values() if c.get("angle") == angle and c.get("polarity") in ("critical", "mixed")
                   and c["id"] not in finding.get("claim_ids", [])]
        if counter and finding.get("kind") == "supportive":
            ex = sorted(counter, key=lambda c: -(c.get("importance") or 0))[0]
            return {"by": self.id, "kind": "counter_evidence",
                    "text": f"{len(counter)} critical/mixed claims on this angle, e.g. [{ex['id']}] {ex['text'][:160]}",
                    "claim_ids": [c["id"] for c in counter[:5]]}
        return None


def negate_query(text: str, topic: str) -> str:
    terms = nlp.content_terms(text)
    flipped = [ANTONYMS.get(t, t) for t in terms]
    changed = [t for t, o in zip(flipped, terms, strict=False) if t != o]
    key = [t for t in flipped if t in changed or t in set(terms[:6])][:5]
    return f"{topic_core(topic, 3)} {' '.join(key)}".strip()


class ContradictionHunterAgent(CounterAgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        providers = [p for p in ("duckduckgo", "searxng", "openalex") if self.ctx.search.usable(p)]
        plan = []
        for i, c in enumerate(self.top_claims("supportive", 5)):
            if not providers:
                break
            q = negate_query(c["text"], self.ctx.topic)
            plan.append((providers[i % len(providers)], {"q": q, "type": "critical"}, c.get("angle") or ""))
        stats = await self.run_counter_queries(plan)
        return result(f"targeted {len(plan)} strongest supportive claims with opposing queries; {stats['new_sources']} new "
                      f"sources, {stats['abstract_claims'] + stats['document_claims']} new claims",
                      outputs={k: v for k, v in stats.items() if k != "source_ids"}, provenance=stats["source_ids"],
                      confidence="moderate", uncertainty="Absence of opposing results is not proof that none exist.")


PROMO = re.compile(r"\b(revolutionary|game[- ]chang\w+|unprecedented|best[- ]in[- ]class|world[- ]class|cutting[- ]edge|"
                   r"disrupt\w*|transformative|massive|explosive|skyrocket\w*|leading provider)\b", re.I)
OVERGEN = re.compile(r"\b(all|always|never|every|everyone|no one|guarantee\w*|certainly|undoubtedly|will (?:replace|transform))\b", re.I)
CAUSAL = re.compile(r"\b(causes?|caused|leads? to|results? in|drives?|because of)\b", re.I)
CORRELATIONAL = {"cross_sectional_survey", "case_study", "qualitative_interviews", "market_estimate", None}


class CriticalReviewAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        sources = {s["id"]: s for s in self.ctx.sources()}
        counts = {"promotional": 0, "overgeneralisation": 0, "causal_from_correlational": 0, "missing_baseline": 0,
                  "vendor_self_report": 0, "low_reliability_source": 0}
        for c in self.ctx.claims():
            flags = [f for f in (c.get("flags") or []) if not f.startswith("critical:")]
            t = c["text"]
            src = sources.get(c["source_id"]) or {}
            if PROMO.search(t):
                flags.append("critical:promotional_language")
                counts["promotional"] += 1
            if OVERGEN.search(t):
                flags.append("critical:overgeneralisation")
                counts["overgeneralisation"] += 1
            if CAUSAL.search(t) and c.get("study_design") in CORRELATIONAL and src.get("result_type") != "academic":
                flags.append("critical:causal_claim_without_causal_design")
                counts["causal_from_correlational"] += 1
            if re.search(r"\b(increase|grew|growth|rose|decline)\w*\b.*\d+\s?%", t, re.I) and not re.search(r"\bfrom\b|\bto\b|\bcompared\b|\bversus\b|\bvs\b", t, re.I):
                flags.append("critical:percentage_change_without_baseline")
                counts["missing_baseline"] += 1
            dom = (src.get("domain") or "").split(".")[0]
            if dom and len(dom) > 3 and re.search(r"\b(we|our)\b", t, re.I) and dom.lower() in (src.get("title") or "").lower():
                flags.append("critical:vendor_self_report")
                counts["vendor_self_report"] += 1
            if (src.get("reliability") or {}).get("tier") == "low":
                flags.append("critical:low_reliability_source")
                counts["low_reliability_source"] += 1
            if flags != (c.get("flags") or []):
                self.ctx.repo.update_claim(self.ctx.run_id, c["id"], flags=flags)
        total = sum(counts.values())
        return result(f"flagged {total} weaknesses across claims: {counts}", outputs=counts, confidence="moderate",
                      uncertainty="Flags are heuristic prompts for scrutiny, not judgements of falsity.")
