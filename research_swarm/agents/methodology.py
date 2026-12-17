"""Methodology Review Agent: study design, sample size, population, limitations."""

from __future__ import annotations

import re
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence import nlp

WEAK = {"case_study", "qualitative_interviews", "market_estimate", "simulation_modelling"}
LIMIT_RE = re.compile(r"[^.]*\b(limitation|limited by|caveat|small sample|generaliz|generalis|bias|confound)\w*[^.]*\.", re.I)
FUNDING_RE = re.compile(r"[^.]*\b(funded by|funding|grant|sponsored by|conflict of interest)\b[^.]*\.", re.I)


class MethodologyAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        reviewed, weak, designs = 0, 0, {}
        for s in self.ctx.sources():
            if s.get("result_type") != "academic" and s.get("pub_type") not in ("technical_report", "working_paper"):
                continue
            passages = self.ctx.repo.passages(self.ctx.run_id, s["id"])
            body = " ".join(p["text"] for p in passages[:400]) if passages else ""
            text = f"{s.get('title') or ''}. {s.get('abstract') or ''} {body}"
            design = nlp.study_design(text)
            n, pop = nlp.sample_size(text)
            limitations = [m.group(0).strip()[:300] for m in LIMIT_RE.finditer(body or s.get("abstract") or "")][:3]
            funding = [m.group(0).strip()[:200] for m in FUNDING_RE.finditer(body)][:2]
            geo = nlp.geographies(text)
            assessment = {
                "design": design, "sample_size": n, "population": pop, "geography": geo[:5],
                "limitations": limitations, "funding_disclosures": funding,
                "full_text_reviewed": bool(passages), "publication_type": s.get("pub_type"),
                "weak_design": design in WEAK if design else None,
                "notes": ("small sample" if n and n < 50 else None),
            }
            self.ctx.repo.update_source(self.ctx.run_id, s["id"], methodology=assessment)
            reviewed += 1
            weak += 1 if assessment["weak_design"] else 0
            designs[design or "not_stated"] = designs.get(design or "not_stated", 0) + 1
        return result(f"reviewed methodology of {reviewed} studies; designs {designs}; {weak} weak designs flagged",
                      outputs={"designs": designs, "weak": weak}, confidence="moderate",
                      uncertainty="Design detection is keyword-based; abstracts may omit methods.")
