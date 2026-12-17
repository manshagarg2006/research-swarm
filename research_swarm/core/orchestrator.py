"""Wave-based autonomous research orchestrator.

Waves: planning → discovery → collection → extraction → analysis →
counter_research → debate → verification → gap_analysis ⇄ follow_up → synthesis.

The gap-analysis / follow-up loop repeats until a stopping criterion holds:
adequate coverage, diminishing returns, round/wave/time/query limits. Every
decision is persisted so that a resumed run takes the same path, and every
completed task is checkpointed (database + atomic state.json) so that a run
interrupted at any point resumes from the last completed task.
"""

from __future__ import annotations

import asyncio
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..agents import AGENT_CLASSES
from ..agents.dynamic import specialist_spec
from ..agents.planner import SEARCH_AGENTS
from ..config import Config, get_config
from ..ingestion.fetcher import SafeFetcher
from ..models.ollama_gateway import OllamaGateway
from ..search.search_engine import SearchEngine
from ..storage.cache import Cache
from ..storage.database import Database
from ..storage.repositories import Repository, now_iso
from ..utils.logging import get_logger
from .agent_base import AgentBase
from .checkpoint_manager import CheckpointManager
from .event_bus import EventBus
from .execution_manager import ExecutionManager, RunInterrupted
from .resource_manager import Budget, ResourceManager
from .state_manager import RunContext
from .task_manager import DONE, FAILED, PENDING, SKIPPED, Task, TaskManager

log = get_logger(__name__)

WAVES = ["planning", "discovery", "collection", "extraction", "analysis", "counter_research", "debate", "verification",
         "gap_analysis", "follow_up", "synthesis"]

# Intra-wave dependencies (agent -> agents it waits for). Missing/disabled agents are ignored.
DEPENDENCIES: dict[str, dict[str, list[str]]] = {
    "planning": {"query_intelligence": ["research_strategy"], "chief_orchestrator": ["research_strategy"]},
    "extraction": {"entity_intelligence": ["claim_extractor"], "quantitative": ["claim_extractor"]},
    "analysis": {"critical_review": ["source_reliability"], "methodology": ["citation_network"]},
    "verification": {"evidence_verifier": ["citation_verifier"], "peer_review": ["evidence_verifier", "citation_verifier"]},
    "gap_analysis": {"quality_controller": ["gap_detector"]},
    "synthesis": {"synthesis": ["quality_controller", "knowledge_graph"], "report_generator": ["synthesis"],
                  "research_auditor": ["report_generator"], "chief_orchestrator": ["research_auditor"]},
}
# Agents re-run at the end of each follow-up round so new evidence is analysed like the first round's.
FOLLOW_UP_REFRESH = [("entity_intelligence", ["claim_extractor"]), ("source_reliability", ["claim_extractor"]),
                     ("disagreement", ["entity_intelligence", "source_reliability"]), ("evidence_verifier", ["disagreement"])]


def new_run_id(topic: str) -> str:
    slug = "".join(ch if ch.isalnum() else "-" for ch in topic.lower())[:32].strip("-")
    return f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{slug}-{secrets.token_hex(2)}"


class Orchestrator:
    def __init__(self, config: Config | None = None, *, db: Database | None = None, echo: bool = False,
                 search_transport=None, fetch_transport=None, model_transport=None, resolver=None, offline: bool = False):
        self.config = config or get_config()
        self.db = db or Database(self.config.db_path)
        self.repo = Repository(self.db)
        self.bus = EventBus(self.repo, echo=echo)
        self._transports = (search_transport, fetch_transport, model_transport)
        self._resolver = resolver
        self.offline = offline

    # ----------------------------------------------------------- creation
    def create_run(self, topic: str, *, mode: str = "deep", angles: list[str] | None = None,
                   enable: list[str] | None = None, disable: list[str] | None = None, local_llm: bool = False,
                   model: str | None = None, limits: dict[str, Any] | None = None, profile: str | None = None,
                   formats: list[str] | None = None) -> str:
        topic = topic.strip()
        if not topic or len(topic) > 2000:
            raise ValueError("topic must be 1-2000 characters")
        mode_cfg = self.config.mode(mode)
        all_ids = [a["id"] for a in self.config.agent_specs()]
        agents = all_ids if mode_cfg.get("agents") == "all" else [a for a in mode_cfg.get("agents", []) if a in all_ids]
        agents = [a for a in agents if a not in set(mode_cfg.get("disable") or [])]
        if enable:
            agents = [a for a in all_ids if a in set(agents) | set(enable)]
        if disable:
            agents = [a for a in agents if a not in set(disable)]
        lim = {k: mode_cfg[k] for k in ("max_waves", "max_follow_up_rounds", "max_queries", "max_queries_per_agent",
                                         "max_documents", "max_minutes", "min_angle_coverage", "diminishing_returns_ratio")
               if k in mode_cfg}
        for k, v in (limits or {}).items():
            if v is not None:
                lim[k] = v
        if lim.get("max_agents"):
            core = ["chief_orchestrator", "research_strategy", "query_intelligence", "document_harvester", "claim_extractor",
                    "evidence_verifier", "disagreement", "gap_detector", "quality_controller", "synthesis",
                    "report_generator", "research_auditor"]
            keep = [a for a in agents if a in core] + [a for a in agents if a not in core]
            agents = [a for a in all_ids if a in set(keep[: max(len([a for a in agents if a in core]), int(lim["max_agents"]))])]
        run_id = new_run_id(topic)
        cfg = {"mode": mode, "agents": agents, "extra_angles": [a.strip() for a in (angles or []) if a.strip()],
               "local_llm": bool(local_llm), "model": model, "limits": lim, "profile": profile,
               "formats": formats or mode_cfg.get("formats")}
        self.repo.create_run(run_id, topic, mode, cfg)
        self.bus.emit(run_id, "run", f"created run in mode '{mode}' with {len(agents)} agents", data={"config": cfg})
        return run_id

    # ------------------------------------------------------------ context
    def build_context(self, run_id: str) -> tuple[RunContext, dict[str, AgentBase]]:
        run = self.repo.get_run(run_id)
        if not run:
            raise KeyError(f"unknown run {run_id}")
        cfg = run["config"]
        mode_cfg = self.config.mode(run["mode"])
        mode_cfg.update(cfg.get("limits") or {})
        if cfg.get("formats"):
            mode_cfg["formats"] = cfg["formats"]
        st, ft, mt = self._transports
        resources = ResourceManager(self.config, cfg.get("profile"))
        gateway = OllamaGateway(self.config.get("ollama.base_url", "http://127.0.0.1:11434"), self.config.models,
                                enabled=bool(self.config.get("ollama.enabled", True)) and cfg.get("local_llm", False),
                                timeout=float(self.config.get("ollama.timeout_seconds", 180)),
                                max_retries=int(self.config.get("ollama.max_retries", 1)),
                                max_concurrent=max(1, resources.max_local_model_calls), transport=mt)
        if cfg.get("local_llm") and resources.max_local_model_calls == 0:
            gateway.disable(f"performance profile '{resources.profile}' allows no local model processes")
        gateway.forced_model = cfg.get("model")
        cache = Cache(self.db, float(self.config.get("search.cache_ttl_hours", 72)) * 3600)
        search = SearchEngine(self.config, self.repo, cache, transport=st, offline=self.offline)
        fetcher = SafeFetcher(self.config, transport=ft, resolver=self._resolver)
        run_dir = self.config.runs_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        budget = Budget(max_queries=int(mode_cfg.get("max_queries", 120)),
                        max_queries_per_agent=int(mode_cfg.get("max_queries_per_agent", 4)),
                        max_documents=int(mode_cfg.get("max_documents", 25)), max_minutes=float(mode_cfg.get("max_minutes", 30)))
        ctx = RunContext(run_id=run_id, topic=run["topic"], mode=run["mode"], mode_cfg=mode_cfg, config=self.config,
                         repo=self.repo, bus=self.bus, search=search, fetcher=fetcher, gateway=gateway, resources=resources,
                         budget=budget, run_dir=run_dir, fetch_sem=asyncio.Semaphore(resources.max_concurrent_fetches))
        agents: dict[str, AgentBase] = {}
        for spec in self.config.agent_specs():
            if spec["id"] in cfg["agents"]:
                agents[spec["id"]] = AGENT_CLASSES[spec["class"]](spec, ctx)
        for spec in ((run.get("plan") or {}).get("dynamic_agents") or {}).values():
            for s in spec:
                agents[s["id"]] = AGENT_CLASSES[s["class"]](s, ctx)
        if "peer_review" in agents:
            agents["peer_review"].challengers = [a for k, a in agents.items()  # type: ignore[attr-defined]
                                                 if k in ("contradiction_hunter", "devils_advocate", "negative_evidence",
                                                          "critical_review", "replication", "quality_controller")]
        return ctx, agents

    # ---------------------------------------------------------------- run
    async def run(self, run_id: str) -> dict[str, Any]:
        ctx, agents = self.build_context(run_id)
        run = self.repo.get_run(run_id) or {}
        cp = CheckpointManager(ctx.run_dir)
        prev = cp.load() or {}
        resumed = run["status"] not in ("created",)
        self._restore_budget(ctx, prev)
        self.repo.set_control(run_id, "run")
        self.repo.update_run(run_id, status="running")
        for a in agents.values():
            row = self.db.query_one("SELECT status FROM agent_states WHERE run_id=? AND agent_id=?", (run_id, a.id))
            if not row:
                a.register()
            elif row["status"] == "running":
                self.repo.upsert_agent_state(run_id, a.id, status="interrupted")
        self.bus.emit(run_id, "run", ("resuming" if resumed else "starting") + f" investigation: {ctx.topic[:200]}",
                      data={"resumed_from": prev.get("last_successful_operation"), "profile": ctx.resources.profile})
        await self._init_model(ctx)
        tm = TaskManager(self.repo)
        em = ExecutionManager(tm, max_concurrency=ctx.resources.max_concurrent_agents)
        # Start from the previous checkpoint so nothing it recorded (budget, wave history) is lost if this
        # session is interrupted before its first task finishes.
        state = {**prev, "run_id": run_id, "topic": ctx.topic, "mode": ctx.mode, "checkpoint_seq": prev.get("checkpoint_seq", 0),
                 "resumed_count": prev.get("resumed_count", 0) + (1 if resumed else 0), "status": "running",
                 "budget": ctx.budget.as_dict()}
        final_status = "interrupted"
        try:
            await self._run_waves(ctx, agents, tm, em, cp, state)
            final_status = "completed"
        except RunInterrupted as ri:
            final_status = "paused" if ri.control == "pause" else "stopped"
        finally:
            status = final_status
            self.repo.update_run(run_id, status=status, **({"finished_at": now_iso()} if status == "completed" else {}))
            state.update(status=status, budget=ctx.budget.as_dict(), counts=ctx.counts())
            cp.save(state, f"run {status}")
            self.bus.emit(run_id, "run", f"run {status}", data={"counts": ctx.counts()})
            self._sample_resources(ctx)
            await ctx.search.close()
            await ctx.fetcher.close()
        return {"run_id": run_id, "status": final_status, "counts": ctx.counts(), "run_dir": str(ctx.run_dir)}

    def _restore_budget(self, ctx: RunContext, prev: dict[str, Any]) -> None:
        rid = ctx.run_id
        ctx.budget.queries_used = self.db.scalar("SELECT COUNT(*) FROM searches WHERE run_id=?", (rid,)) or 0
        for row in self.db.query("SELECT agent_id, COUNT(*) n FROM searches WHERE run_id=? GROUP BY agent_id", (rid,)):
            ctx.budget.per_agent[row["agent_id"]] = row["n"]
        ctx.budget.documents_used = self.db.scalar("SELECT COUNT(*) FROM documents WHERE run_id=?", (rid,)) or 0
        ctx.budget.elapsed_offset = float((prev.get("budget") or {}).get("elapsed_minutes", 0)) * 60

    async def _init_model(self, ctx: RunContext) -> None:
        run = self.repo.get_run(ctx.run_id) or {}
        if not run["config"].get("local_llm"):
            await ctx.update_plan(local_model=None)
            return
        h = await ctx.gateway.health(force=True)
        if h["available"]:
            ctx.use_local_model = True
            name = ctx.gateway.registry.select(ctx.gateway.forced_model)
            self.bus.emit(ctx.run_id, "model", f"local model available: {name} via Ollama {h.get('version') or ''}".strip())
            await ctx.update_plan(local_model=name)
        else:
            reason = h.get("reason") or "unavailable"
            self.bus.emit(ctx.run_id, "model", f"local model requested but unavailable ({reason}); using deterministic fallback")
            await ctx.update_plan(local_model=None, local_model_unavailable=reason)

    def _sample_resources(self, ctx: RunContext) -> None:
        s = ctx.resources.sample()
        failed = self.db.scalar("SELECT COUNT(*) FROM searches WHERE run_id=? AND status NOT IN ('ok','empty')", (ctx.run_id,)) or 0
        self.db.execute(
            "INSERT INTO resource_samples(run_id, ts, cpu_percent, ram_percent, process_rss_mb, data_mb, model_seconds, searches, failed_requests)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (ctx.run_id, now_iso(), s["cpu_percent"], s["ram_percent"], s["process_rss_mb"], self.db.size_mb(),
             round(ctx.gateway.stats.seconds, 1), ctx.budget.queries_used, failed))

    # -------------------------------------------------------------- waves
    def _tasks_for(self, ctx: RunContext, agents: dict[str, AgentBase], wave: str, rnd: int) -> list[Task]:
        run = self.repo.get_run(ctx.run_id) or {}
        cfg = run["config"]
        deps = DEPENDENCIES.get(wave, {})
        tasks: list[Task] = []
        if wave == "follow_up":
            searchers = [a for a in SEARCH_AGENTS if a in agents] + \
                        [s["id"] for s in ((ctx.plan.get("dynamic_agents") or {}).get(str(rnd)) or [])]
            if "query_intelligence" in agents:
                tasks.append(Task(ctx.run_id, wave, "query_intelligence", rnd))
            for a in searchers:
                tasks.append(Task(ctx.run_id, wave, a, rnd, depends_on=["query_intelligence"]))
            for a, d in [("document_harvester", searchers), ("claim_extractor", ["document_harvester"])] + FOLLOW_UP_REFRESH:
                if a in agents:
                    tasks.append(Task(ctx.run_id, wave, a, rnd, depends_on=list(d)))
            return tasks
        for aid, agent in agents.items():
            if wave in agent.spec.get("waves", []):
                payload: dict[str, Any] = {}
                if aid == "research_strategy":
                    payload["extra_angles"] = cfg.get("extra_angles", [])
                if aid == "chief_orchestrator":
                    payload["enabled_agents"] = list(agents)
                if aid == "report_generator":
                    payload["formats"] = cfg.get("formats")
                tasks.append(Task(ctx.run_id, wave, aid, rnd, payload=payload, depends_on=deps.get(aid, [])))
        return tasks

    async def _prepare_followup(self, ctx: RunContext, task: Task) -> None:
        if task.wave != "follow_up" or task.agent_id in ("query_intelligence", "document_harvester", "claim_extractor") or \
                task.agent_id in {a for a, _ in FOLLOW_UP_REFRESH}:
            return
        gaps = [g for g in self.repo.gaps(ctx.run_id) if g.get("status") == "open" and g.get("followup_queries")]
        mine: list[tuple[str, str]] = []
        assigned = set(ctx.assignment(task.agent_id))
        spec_angle = None
        for s in ((ctx.plan.get("dynamic_agents") or {}).get(str(task.round)) or []):
            if s["id"] == task.agent_id:
                spec_angle = s.get("angle")
        searchers = [t for t in SEARCH_AGENTS]
        idx = searchers.index(task.agent_id) if task.agent_id in searchers else 0
        for gi, g in enumerate(gaps):
            angle = g.get("angle") or (ctx.angles[0] if ctx.angles else "")
            qs = g.get("followup_queries") or []
            if spec_angle is not None:
                if angle == spec_angle:
                    mine += [(q, angle) for q in qs]
            elif angle in assigned or (gi % len(searchers)) == idx:
                mine += [(q, angle) for q in qs[(idx % 2)::2] or qs[:1]]
        task.payload["followup_queries"] = mine[:4]

    def _create_dynamic_agents(self, ctx: RunContext, agents: dict[str, AgentBase], rnd: int) -> None:
        plan = ctx.plan
        dyn = plan.get("dynamic_agents") or {}
        if str(rnd) not in dyn:
            gaps = [g for g in self.repo.gaps(ctx.run_id) if g.get("status") == "open" and g.get("kind") == "insufficient_coverage"]
            specs = [specialist_spec(g["angle"], g["description"]) for g in gaps[:2] if g.get("angle")]
            dyn[str(rnd)] = specs
            plan["dynamic_agents"] = dyn
            ctx.save_plan(plan)
            for s in specs:
                self.bus.emit(ctx.run_id, "dynamic_agent", f"created temporary agent '{s['name']}' for gap on '{s['angle']}'",
                              agent_id=s["id"])
        for s in dyn[str(rnd)]:
            if s["id"] not in agents:
                agents[s["id"]] = AGENT_CLASSES[s["class"]](s, ctx)
                agents[s["id"]].register()

    def _decide(self, ctx: RunContext, rnd: int, waves_done: int) -> dict[str, Any]:
        plan = ctx.plan
        decisions = plan.get("decisions") or {}
        if str(rnd) in decisions:
            return decisions[str(rnd)]
        m = ctx.mode_cfg
        open_gaps = [g for g in self.repo.gaps(ctx.run_id) if g.get("status") == "open"]
        reason, go = "", True
        if rnd >= int(m.get("max_follow_up_rounds", 1)):
            go, reason = False, f"maximum follow-up rounds reached ({m.get('max_follow_up_rounds', 1)})"
        elif waves_done + 2 > int(m.get("max_waves", 11)):  # follow-up wave + final synthesis wave
            go, reason = False, f"maximum waves reached ({m.get('max_waves')})"
        elif not ctx.budget.time_left():
            go, reason = False, f"time limit reached ({m.get('max_minutes')} min)"
        elif ctx.budget.queries_used >= ctx.budget.max_queries:
            go, reason = False, f"query budget exhausted ({ctx.budget.max_queries})"
        elif not open_gaps:
            go, reason = False, "adequate coverage: all angles covered and no open research gaps"
        elif rnd >= 1:
            hist = plan.get("source_history") or {}
            before, after = hist.get(str(rnd - 1), 0), hist.get(str(rnd), 0)
            ratio = (after - before) / max(1, before)
            if ratio < float(m.get("diminishing_returns_ratio", 0.15)):
                go, reason = False, f"diminishing returns: last follow-up added {after - before} sources ({ratio:.0%})"
        if go:
            reason = f"{len(open_gaps)} open gaps; starting follow-up round {rnd + 1}"
        d = {"go": go, "reason": reason, "open_gaps": len(open_gaps), "at": now_iso()}
        decisions[str(rnd)] = d
        plan["decisions"] = decisions
        if not go:
            plan["stop_reason"] = reason
        ctx.save_plan(plan)
        self.bus.emit(ctx.run_id, "wave", f"follow-up decision after round {rnd}: {'continue' if go else 'stop'} — {reason}")
        return d

    async def _run_wave(self, ctx: RunContext, agents: dict[str, AgentBase], tm: TaskManager, em: ExecutionManager,
                        cp: CheckpointManager, state: dict[str, Any], wave: str, rnd: int) -> None:
        key = f"{wave}#{rnd}"
        executed = ctx.plan.get("waves_executed") or []
        tasks = tm.restore(self._tasks_for(ctx, agents, wave, rnd))
        if key in executed and all(t.status in (DONE, SKIPPED, FAILED) for t in tasks):
            return
        self.repo.update_run(ctx.run_id, current_wave=wave, wave_index=WAVES.index(wave))
        pending = [t for t in tasks if t.status == PENDING]
        self.bus.emit(ctx.run_id, "wave", f"wave '{wave}' (round {rnd}): {len(pending)} task(s) to run"
                      + (f", {len(tasks) - len(pending)} already done" if len(tasks) != len(pending) else ""),
                      data={"wave": wave, "round": rnd, "agents": [t.agent_id for t in tasks]})
        for t in tasks:
            if t.status == PENDING:
                tm.save(t)
        if not ctx.budget.time_left() and wave != "synthesis":
            for t in pending:
                t.status, t.error = SKIPPED, "time limit reached"
                tm.save(t)
            self.bus.emit(ctx.run_id, "wave", f"wave '{wave}' skipped: time limit reached")
        else:
            def on_done(t: Task) -> None:
                state.update(current_wave=wave, round=rnd, last_successful_operation=f"{t.id} {t.status}",
                             completed_tasks=[x.id for x in tasks if x.status == DONE],
                             pending_tasks=[x.id for x in tasks if x.status == PENDING],
                             failed_tasks=[x.id for x in tasks if x.status == FAILED],
                             budget=ctx.budget.as_dict(), counts=ctx.counts())
                cp.save(state, f"{t.id} {t.status}")

            async def prepare(t: Task) -> None:
                await self._prepare_followup(ctx, t)

            def remaining() -> float:
                left = (ctx.budget.max_minutes - ctx.budget.elapsed_minutes()) * 60
                return left if wave != "synthesis" else max(left, 600)

            await em.run_tasks(tasks, agents, check_control=lambda: self.repo.get_control(ctx.run_id), on_done=on_done,
                               prepare=prepare, timeout_for=remaining)
        plan = ctx.plan
        ex = plan.get("waves_executed") or []
        if key not in ex:
            ex.append(key)
        plan["waves_executed"] = ex
        if wave in ("discovery", "follow_up"):
            hist = plan.get("source_history") or {}
            hist[str(rnd)] = ctx.counts()["sources"]
            plan["source_history"] = hist
        ctx.save_plan(plan)
        self._sample_resources(ctx)
        state.update(wave_history=ex, last_successful_operation=f"wave {key} complete", budget=ctx.budget.as_dict(),
                     counts=ctx.counts())
        cp.save(state, f"wave {key} complete")

    async def _run_waves(self, ctx: RunContext, agents: dict[str, AgentBase], tm: TaskManager, em: ExecutionManager,
                         cp: CheckpointManager, state: dict[str, Any]) -> None:
        max_waves = int(ctx.mode_cfg.get("max_waves", 11))
        core = WAVES[: WAVES.index("gap_analysis")]
        done = 0
        stopped_early = None
        for wave in core:
            if done >= max_waves - 1:
                stopped_early = f"maximum waves reached ({max_waves}) before '{wave}'"
                break
            if not ctx.budget.time_left():
                stopped_early = f"time limit reached ({ctx.mode_cfg.get('max_minutes')} min) before '{wave}'"
                break
            await self._run_wave(ctx, agents, tm, em, cp, state, wave, 0)
            done += 1
        if stopped_early:
            plan = ctx.plan
            plan["stop_reason"] = stopped_early
            ctx.save_plan(plan)
            self.bus.emit(ctx.run_id, "wave", f"stopping early: {stopped_early}")
        else:
            rnd = 0
            while True:
                if done >= max_waves - 1:
                    plan = ctx.plan
                    plan.setdefault("stop_reason", f"maximum waves reached ({max_waves})")
                    ctx.save_plan(plan)
                    break
                await self._run_wave(ctx, agents, tm, em, cp, state, "gap_analysis", rnd)
                done += 1
                decision = self._decide(ctx, rnd, done)
                if not decision["go"]:
                    break
                self._create_dynamic_agents(ctx, agents, rnd + 1)
                await self._run_wave(ctx, agents, tm, em, cp, state, "follow_up", rnd + 1)
                done += 1
                rnd += 1
        await self._run_wave(ctx, agents, tm, em, cp, state, "synthesis", 0)

    # ----------------------------------------------------------- controls
    def pause(self, run_id: str) -> None:
        self.repo.set_control(run_id, "pause")
        self.bus.emit(run_id, "run", "pause requested: finishing in-flight tasks")

    def stop(self, run_id: str) -> None:
        self.repo.set_control(run_id, "stop")
        self.bus.emit(run_id, "run", "stop requested")

    def retry_failed(self, run_id: str) -> int:
        n = TaskManager(self.repo).reset_failed(run_id)
        # wave bookkeeping: re-open waves containing reset tasks
        plan = (self.repo.get_run(run_id) or {}).get("plan") or {}
        tasks = self.repo.tasks(run_id)
        reopened = {f"{t['wave']}#{t['round']}" for t in tasks if t["status"] == PENDING}
        plan["waves_executed"] = [w for w in plan.get("waves_executed", []) if w not in reopened]
        self.repo.update_run(run_id, plan=plan)
        self.bus.emit(run_id, "run", f"{n} failed task(s) reset for retry")
        return n

    def add_angle(self, run_id: str, angle: str) -> None:
        run = self.repo.get_run(run_id)
        if not run:
            raise KeyError(run_id)
        plan = run.get("plan") or {}
        if angle and angle not in [a["name"] for a in plan.get("angles", [])]:
            plan.setdefault("angles", []).append({"name": angle, "question": f"What does the evidence say about {angle}?",
                                                  "added_by": "user"})
            plan.setdefault("user_angles", []).append(angle)
            self.repo.update_run(run_id, plan=plan)
            self.bus.emit(run_id, "plan", f"user added research angle '{angle}' (covered by follow-up rounds)")


def run_sync(coro) -> Any:
    return asyncio.run(coro)


def report_dir(config: Config, run_id: str) -> Path:
    return config.runs_dir / run_id / "reports"


__all__ = ["Orchestrator", "WAVES", "FAILED", "report_dir"]
