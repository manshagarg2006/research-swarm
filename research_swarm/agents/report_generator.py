"""Final Report Generator."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..synthesis.report_builder import generate_reports


class ReportGeneratorAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        kinds = list(self.ctx.mode_cfg.get("reports") or ["executive", "dossier", "disagreements", "datasets"])
        formats = list(task.payload.get("formats") or self.ctx.mode_cfg.get("formats") or ["md", "html", "json", "csv"])
        self.progress(0.3, current_task=f"writing {', '.join(kinds)}")
        import asyncio

        written = await asyncio.to_thread(generate_reports, self.ctx.repo, self.ctx.run_id, self.ctx.run_dir / "reports",
                                          kinds=kinds, formats=formats, availability=self.ctx.search.availability())
        files = {k: v for k, v in written.items() if not k.startswith("_") and not k.endswith(".error")}
        errors = {k[: -len(".error")]: v for k, v in written.items() if k.endswith(".error")}
        for k in files:
            self.ctx.emit("report", f"wrote {k}", agent_id=self.id)
        for k, err in errors.items():
            self.ctx.emit("error", f"could not write {k}: {err}", agent_id=self.id)
        return result(f"generated {len(files)} files" + (f"; {len(errors)} failed ({', '.join(errors)})" if errors else "")
                      + f": {', '.join(sorted(files))[:300]}", outputs={"files": files, "errors": errors},
                      confidence="high" if not errors else "moderate")
