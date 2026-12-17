"""Entity Intelligence Agent."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.entity_extractor import entities_from_source, extract_entities, spacy_available


class EntityIntelligenceAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        done = {r["claim_id"] for r in self.ctx.repo.db.query("SELECT DISTINCT claim_id FROM entity_mentions WHERE run_id=?", (rid,))}
        n_ent, n_men = 0, 0
        by_type: dict[str, int] = {}
        for c in self.ctx.claims():
            if c["id"] in done:
                continue
            for e in extract_entities(c["text"]):
                self.ctx.repo.upsert_entity(rid, e["id"], e["name"], e["type"])
                self.ctx.repo.add_entity_mention(rid, e["id"], c["source_id"], c["id"])
                n_men += 1
                by_type[e["type"]] = by_type.get(e["type"], 0) + 1
        seen_src = {r["source_id"] for r in self.ctx.repo.db.query(
            "SELECT DISTINCT source_id FROM entity_mentions WHERE run_id=? AND claim_id=''", (rid,))}
        for s in self.ctx.sources():
            if s["id"] in seen_src:
                continue
            for e in entities_from_source(s):
                self.ctx.repo.upsert_entity(rid, e["id"], e["name"], e["type"])
                self.ctx.repo.add_entity_mention(rid, e["id"], s["id"], None)
                n_men += 1
        n_ent = self.ctx.repo.db.scalar("SELECT COUNT(*) FROM entities WHERE run_id=?", (rid,))
        top = [(e["name"], e["type"], e["mentions"]) for e in self.ctx.repo.entities(rid)[:10]]
        self.ctx.emit("entities", f"{n_ent} entities; top: " + ", ".join(f"{n} ({t})" for n, t, _ in top[:6]), agent_id=self.id)
        return result(f"{n_men} new mentions; {n_ent} entities total ({'spaCy NER' if spacy_available() else 'rule-based NER'})",
                      outputs={"by_type": by_type, "top": top}, confidence="moderate",
                      uncertainty="Rule-based NER misses entities without known suffixes or roles.")
