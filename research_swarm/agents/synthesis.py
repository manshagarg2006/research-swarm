"""Research Synthesis Agent."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..models.local_inference import synthesise_theme
from ..synthesis.thematic_synthesis import build_themes, select_claims


class SynthesisAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        claims = self.ctx.claims()
        sources = {s["id"]: s for s in self.ctx.sources()}
        contradictions = self.ctx.repo.contradictions(self.ctx.run_id)
        paragraphs: dict[str, str] = {}
        rejected = 0
        if self.ctx.use_local_model:
            for angle in self.ctx.angles:
                pool = select_claims([c for c in claims if c.get("angle") == angle], 10,
                                     exclude_status={"unsupported", "contradicted"})
                if len(pool) < 2:
                    continue
                self.progress(0.3, current_query=f"local model: synthesising '{angle}'")
                para, ok = await synthesise_theme(self.ctx.gateway, self.ctx.topic, angle, pool, self.instruction)
                if ok and para:
                    paragraphs[angle] = para
                else:
                    rejected += 1
        themes = build_themes(self.ctx.angles, claims, sources, contradictions, paragraphs)
        await self.ctx.update_plan(synthesis={"themes": [{k: t[k] for k in ("angle", "summary", "strength", "n_claims", "n_sources")}
                                                         for t in themes], "model_paragraphs": paragraphs})
        return result(f"{len(themes)} themes synthesised; {len(paragraphs)} model-drafted paragraphs accepted, {rejected} rejected "
                      "for unverifiable citations" if self.ctx.use_local_model else f"{len(themes)} themes synthesised (extractive)",
                      outputs={"themes": [t["angle"] for t in themes]}, confidence="moderate",
                      uncertainty="Synthesis restates stored claims; it adds no new facts.")
