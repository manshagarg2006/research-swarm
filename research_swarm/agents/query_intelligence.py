"""Query Intelligence Agent: query bank per angle (planning) and follow-up queries for gaps."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence import nlp
from ..intelligence.query_builder import build_queries, expand_terms, topic_core
from ..models.local_inference import expand_queries


class QueryIntelligenceAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        if task.wave == "planning":
            return await self.query_bank()
        return await self.followups(task)

    async def query_bank(self) -> dict[str, Any]:
        bank: dict[str, Any] = {}
        used_model = False
        focus = self.ctx.mode_cfg.get("query_focus") or []
        for angle in self.ctx.angles:
            fams = {}
            for style in ("broad", "exact", "official", "academic", "critical", "recent", "historical"):
                fams[style] = [q["q"] for q in build_queries(self.ctx.topic, angle, style, extra_terms=focus)]
            if self.ctx.use_local_model:
                qs, ok = await expand_queries(self.ctx.gateway, self.ctx.topic, angle, self.instruction, n=3)
                if ok:
                    fams["model_suggested"] = qs
                    used_model = True
            bank[angle] = {"queries": fams, "synonyms": expand_terms(f"{self.ctx.topic} {angle}", 6)}
        await self.ctx.update_plan(query_bank=bank, topic_core=topic_core(self.ctx.topic, 6))
        n = sum(len(v) for b in bank.values() for v in b["queries"].values())
        return result(f"built {n} query variants across {len(bank)} angles"
                      + (" (with local-model suggestions)" if used_model else ""), outputs={"angles": list(bank)},
                      confidence="high")

    async def followups(self, task: Task) -> dict[str, Any]:
        gaps = [g for g in self.ctx.repo.gaps(self.ctx.run_id) if g.get("status") == "open"][:8]
        entities = [e["name"] for e in self.ctx.repo.entities(self.ctx.run_id)[:30]
                    if e["type"] in ("organization", "technology", "business_model")]
        out = {}
        for g in gaps:
            angle = g.get("angle") or (self.ctx.angles[0] if self.ctx.angles else "")
            gterms = " ".join(nlp.content_terms(g["description"])[:4])
            qs = [q["q"] for q in build_queries(self.ctx.topic, angle, "broad", extra_terms=[gterms])][:2]
            rel_ents = [e for e in entities if e.lower() in g["description"].lower()][:1] or entities[:1]
            if rel_ents:
                qs.append(f"{topic_core(self.ctx.topic, 3)} {rel_ents[0]}")
            if g.get("kind") == "missing_counter_evidence":
                qs += [q["q"] for q in build_queries(self.ctx.topic, angle, "critical")][:1]
            if g.get("kind") == "missing_academic":
                qs += [q["q"] for q in build_queries(self.ctx.topic, angle, "academic")][:1]
            if self.ctx.use_local_model:
                mq, ok = await expand_queries(self.ctx.gateway, self.ctx.topic, f"{angle}: {g['description']}", self.instruction, 2)
                qs += mq if ok else []
            qs = list(dict.fromkeys(q.strip() for q in qs if q.strip()))[:4]
            g["followup_queries"] = qs
            self.ctx.repo.upsert_gap(self.ctx.run_id, g)
            out[g["id"]] = qs
            self.ctx.emit("follow_up", f"follow-up queries for gap '{g['description'][:80]}': {qs}", agent_id=self.id)
        return result(f"generated follow-up queries for {len(out)} open gaps", outputs={"followups": out}, confidence="moderate")
