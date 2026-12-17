"""Web intelligence agents: engine scouts, global web, news, government and document harvesting.

Each scout has its own query style so that agents search independently rather
than repeating one another: Google → official/PDF/exact, Bing → industry,
DuckDuckGo → broad/geographic, Brave → critical/recent.
"""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.query_builder import topic_core

SCOUT_STYLES = {"google": ["official", "exact"], "bing": ["industry", "recent"], "duckduckgo": ["broad", "official"],
                "brave": ["critical", "recent"]}


class SearchingAgent(AgentBase):
    """Shared discovery/follow-up flow: build own queries per assigned angle, search, record."""

    styles: list[str] = ["broad"]

    def provider_plan(self) -> list[str]:
        return [t.split(":", 1)[1] for t in self.tools if t.startswith("search:")]

    def plan_queries(self, task: Task) -> list[tuple[str, dict[str, str], str]]:
        providers = [p for p in self.provider_plan() if self.ctx.search.usable(p)]
        if not providers:
            return []
        plan: list[tuple[str, dict[str, str], str]] = []
        if task.wave == "follow_up":
            for i, (q, angle) in enumerate(task.payload.get("followup_queries", [])):
                plan.append((providers[i % len(providers)], {"q": q, "type": "follow_up"}, angle))
            return plan
        per_angle = max(1, int(self.ctx.mode_cfg.get("max_queries_per_agent", 4)) // max(1, len(self.styles)))
        focus = self.ctx.mode_cfg.get("query_focus") or []
        for ai, angle in enumerate(self.ctx.assignment(self.id)):
            for si, style in enumerate(self.styles):
                qs = self.my_queries(angle, style, extra_terms=focus[ai % len(focus):][:1] if focus else None)[:per_angle]
                for qi, q in enumerate(qs):
                    plan.append((providers[(ai + si + qi) % len(providers)], q, angle))
        return plan

    async def execute(self, task: Task) -> dict[str, Any]:
        plan = self.plan_queries(task)
        if not plan:
            avail = self.ctx.search.availability()
            reasons = {p: avail.get(p, {}).get("reason") or avail.get(p, {}).get("session_status") for p in self.provider_plan()}
            self.ctx.repo.upsert_agent_state(self.ctx.run_id, self.id, current_task="no usable provider")
            return result(f"no usable provider: {reasons}", outputs={"providers": reasons}, confidence="low",
                          uncertainty="This agent could not search; its angles rely on other agents.")
        stats = await self.search_many(plan)
        return result(f"{stats['queries']} searches, {stats['results']} results, {stats['new_sources']} new sources",
                      outputs={k: v for k, v in stats.items() if k != "source_ids"}, provenance=stats["source_ids"],
                      confidence="moderate" if stats["new_sources"] else "low",
                      uncertainty="Search results are leads, not evidence, until documents are read.")


class WebScoutAgent(SearchingAgent):
    def __init__(self, spec: dict[str, Any], ctx: Any):
        super().__init__(spec, ctx)
        self.engine = spec.get("provider", "duckduckgo")
        self.styles = SCOUT_STYLES.get(self.engine, ["broad"])


class GlobalWebAgent(SearchingAgent):
    styles = ["official", "broad"]

    def plan_queries(self, task: Task) -> list[tuple[str, dict[str, str], str]]:
        plan = super().plan_queries(task)
        if task.wave != "follow_up":
            angle = (self.ctx.assignment(self.id) or ["overview"])[0]
            core = topic_core(self.ctx.topic, 4)
            if self.ctx.search.usable("wikipedia"):
                plan.append(("wikipedia", {"q": core, "type": "reference"}, angle))
            if self.ctx.search.usable("wikidata"):
                plan.append(("wikidata", {"q": topic_core(self.ctx.topic, 3), "type": "reference"}, angle))
        # keep web engines for the web queries, reference sources for the reference queries
        return [(p, q, a) for p, q, a in plan if p not in ("wikipedia", "wikidata") or q["type"] == "reference"]


class NewsAgent(SearchingAgent):
    styles = ["news"]


class GovernmentAgent(SearchingAgent):
    styles = ["government", "official"]

    def plan_queries(self, task: Task) -> list[tuple[str, dict[str, str], str]]:
        plan = super().plan_queries(task)
        # Structured government APIs want short keyword queries; web engines get site/PDF variants.
        short = topic_core(self.ctx.topic, 3)
        out = []
        for p, q, a in plan:
            if p in ("federal_register", "world_bank", "sec_edgar") and q["type"] in ("pdf", "site", "exact", "boolean"):
                q = {"q": short + (" " + a.split()[0] if a else ""), "type": "site"}
            out.append((p, q, a))
        seen, dedup = set(), []
        for p, q, a in out:
            if (p, q["q"]) not in seen:
                seen.add((p, q["q"]))
                dedup.append((p, q, a))
        return dedup


class DocumentHarvesterAgent(AgentBase):
    """Select the most valuable sources and retrieve their full text safely."""

    def priority(self, s: dict[str, Any]) -> float:
        score = (s.get("relevance") or 0.0) * 2
        if s.get("oa_url"):
            score += 0.6
        if s.get("result_type") in ("academic", "government", "filing"):
            score += 0.5
        if s.get("pub_type") in ("meta_analysis", "systematic_review", "peer_reviewed", "technical_report", "working_paper"):
            score += 0.3
        if (s.get("domain") or "").endswith(("wikidata.org",)):
            score -= 2
        if (s.get("url") or "").lower().endswith(".pdf") or (s.get("oa_url") or "").lower().endswith(".pdf"):
            score += 0.2
        hits = len(self.ctx.repo.source_hits(self.ctx.run_id, s["id"]))
        return score + min(0.5, 0.1 * hits)

    async def execute(self, task: Task) -> dict[str, Any]:
        sources = [s for s in self.ctx.sources() if s.get("full_text_status") in (None, "not_attempted")
                   and (s.get("url") or s.get("oa_url"))]
        # balance across angles so every angle gets documents
        ranked = sorted(sources, key=self.priority, reverse=True)
        per_round = int(self.ctx.mode_cfg.get("max_documents", 25))
        if task.wave == "follow_up":
            per_round = max(3, per_round // 3)
        by_angle: dict[str, list[dict[str, Any]]] = {}
        for s in ranked:
            by_angle.setdefault(self.angle_for_source(s["id"]), []).append(s)
        picked: list[dict[str, Any]] = []
        while len(picked) < per_round and any(by_angle.values()):
            for a in list(by_angle):
                if by_angle[a] and len(picked) < per_round:
                    picked.append(by_angle[a].pop(0))
        if not picked:
            return result("no new sources to retrieve", confidence="low")
        self.progress(0.2, current_task=f"retrieving {len(picked)} documents")
        stats = await self.harvest(picked, per_round)
        return result(f"retrieved {stats['ok']}/{stats['attempted']} documents ({stats['duplicates']} duplicates), "
                      f"{stats['claims']} claims extracted; statuses {stats['statuses']}", outputs=stats,
                      provenance=[s["id"] for s in picked], confidence="moderate",
                      uncertainty="Inaccessible documents (robots.txt, paywalls, bot protection) are reported, not bypassed.")
