"""Research Quality Controller and Research Auditor."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..intelligence.coverage_analyzer import angle_coverage, quality_score


class QualityControllerAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        sources, claims = self.ctx.sources(), self.ctx.claims()
        cov = angle_coverage(self.ctx.angles, sources, claims, self.ctx.repo.source_hits(rid),
                             int(self.ctx.mode_cfg.get("min_angle_coverage", 3)))
        searched = len(self.ctx.search.coverage(rid)["searched"])
        q = quality_score(sources=sources, claims=claims, contradictions=self.ctx.repo.contradictions(rid), coverage=cov,
                          citation_checks=self.ctx.plan.get("citation_checks") or {}, providers_searched=searched)
        self.ctx.repo.update_run(rid, quality=q)
        weakest = sorted(q["components"].items(), key=lambda kv: kv[1]["score"])[:3]
        return result(f"research quality {q['overall']}/100 ({q['tier']}); weakest: "
                      + ", ".join(f"{k} {v['score']}" for k, v in weakest), outputs=q, confidence="high",
                      uncertainty=q["disclaimer"])


class ResearchAuditorAgent(AgentBase):
    """Audits generated reports: every claim ID and source reference must resolve to a stored record."""

    async def execute(self, task: Task) -> dict[str, Any]:
        rid = self.ctx.run_id
        claims = {c["id"]: c for c in self.ctx.claims()}
        sources = {s["id"]: s for s in self.ctx.sources()}
        reports = [r for r in self.ctx.repo.reports(rid) if r["format"] == "md"]
        problems: list[str] = []
        checked_claims = checked_refs = 0
        for r in reports:
            text = Path(r["path"]).read_text("utf-8") if Path(r["path"]).exists() else ""
            for cid in set(re.findall(r"\b(clm_[0-9a-f]{16})\b", text)):
                checked_claims += 1
                c = claims.get(cid)
                if not c:
                    problems.append(f"{r['kind']}: cites unknown claim {cid}")
                elif c["source_id"] not in sources:
                    problems.append(f"{r['kind']}: claim {cid} has no stored source")
                elif not (sources[c["source_id"]].get("url") or sources[c["source_id"]].get("doi")):
                    problems.append(f"{r['kind']}: source of {cid} has no URL/DOI")
            for sid in set(re.findall(r"source id `(src_[0-9a-f]+)`", text)):
                checked_refs += 1
                if sid not in sources:
                    problems.append(f"{r['kind']}: reference to unknown source {sid}")
            for m in re.finditer(r"\[(S\d+) · (clm_[0-9a-f]+)\]", text):
                if f'id="ref-{m.group(1)}"' not in text:
                    problems.append(f"{r['kind']}: citation {m.group(1)} has no reference entry")
                    break
        pages_ok = all((c.get("page") is None) or c.get("evidence_basis") == "full_text" for c in claims.values())
        if not pages_ok:
            problems.append("a claim carries a page number without full-text evidence")
        snippet_strong = [cid for cid, c in claims.items() if c.get("evidence_basis") == "snippet"
                          and c.get("verification") in ("verified", "strongly_supported")]
        if snippet_strong:
            problems.append(f"{len(snippet_strong)} snippet-only claims are marked verified/strongly supported")
        audit = {"reports_checked": len(reports), "claim_citations_checked": checked_claims,
                 "references_checked": checked_refs, "problems": problems, "passed": not problems}
        path = self.ctx.run_dir / "reports" / "audit.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(audit, indent=2), "utf-8")
        self.ctx.repo.add_report(rid, "audit", "json", str(path))
        await self.ctx.update_plan(audit=audit)
        self.ctx.emit("audit", f"audit {'passed' if not problems else 'found ' + str(len(problems)) + ' problems'}: "
                      f"{checked_claims} claim citations, {checked_refs} references checked", agent_id=self.id)
        return result(f"audit {'passed' if not problems else 'FAILED'}: {checked_claims} citations, {checked_refs} references; "
                      f"{len(problems)} problems", outputs=audit, confidence="high")
