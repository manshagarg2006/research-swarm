"""Research Strategy Planner: research angles, competing hypotheses and memory reuse."""

from __future__ import annotations

from typing import Any

from ..core.agent_base import AgentBase, result
from ..core.task_manager import Task
from ..models.local_inference import plan_angles
from ..storage.research_memory import ResearchMemory


class ResearchStrategyAgent(AgentBase):
    async def execute(self, task: Task) -> dict[str, Any]:
        templates = list(self.ctx.mode_cfg.get("angle_templates") or ["overview", "evidence", "risks"])
        extra = task.payload.get("extra_angles") or []
        if self.ctx.use_local_model:
            self.progress(0.2, current_query="local model: planning research angles")
            self.ctx.emit("model", "asking local model for research angles", agent_id=self.id)
        plan, used_model = (await plan_angles(self.ctx.gateway, self.ctx.topic, templates, extra, self.instruction)
                            if self.ctx.use_local_model else
                            await plan_angles(_NoModel(), self.ctx.topic, templates, extra, self.instruction))
        if self.ctx.use_local_model and not used_model:
            self.ctx.emit("model", f"local model planning not used: {getattr(self.ctx.gateway, 'last_failure', None) or 'no usable output'}; "
                          "using deterministic angle templates", agent_id=self.id)
        angles = plan["angles"][: int(self.ctx.mode_cfg.get("max_angles", 10)) + len(extra)]
        memory = ResearchMemory(self.ctx.repo)
        related = memory.related_runs(self.ctx.topic, exclude_run=self.ctx.run_id)
        reuse = memory.reuse_into(self.ctx.run_id, self.ctx.topic) if related else {"related_runs": [], "reused_claims": 0}
        if related:
            self.ctx.emit("memory", f"found {len(related)} related earlier investigation(s); reused "
                          f"{reuse.get('reused_sources', 0)} sources / {reuse.get('reused_claims', 0)} claims "
                          f"({reuse.get('outdated', 0)} marked outdated) pending re-verification", agent_id=self.id, data=reuse)
        await self.ctx.update_plan(objective=self.ctx.topic, angles=angles, hypotheses=plan["hypotheses"],
                                   planning_method="local_model" if used_model else "deterministic_templates",
                                   memory_reuse=reuse)
        self.ctx.emit("plan", f"{len(angles)} research angles: " + "; ".join(a["name"] for a in angles), agent_id=self.id,
                      data={"angles": angles, "hypotheses": plan["hypotheses"], "used_model": used_model})
        return result(f"planned {len(angles)} angles and {len(plan['hypotheses'])} hypotheses "
                      f"({'local model' if used_model else 'deterministic fallback'})",
                      outputs={"angles": angles, "hypotheses": plan["hypotheses"]}, confidence="moderate",
                      uncertainty="Angles are a planning device; coverage is checked against evidence later.")


class _NoModel:
    """Stand-in gateway used when the local model is disabled: forces the deterministic path."""

    async def generate_json(self, *a: Any, **k: Any) -> None:
        return None
