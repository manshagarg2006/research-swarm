"""Dashboard API (FastAPI) and static frontend.

Everything shown comes from the database: runs started from the CLI in another
process appear too, and the live feed only relays recorded events. Binds to
127.0.0.1 by default; there is no authentication, so do not expose it publicly.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ... import __version__
from ...config import get_config
from ...core.orchestrator import Orchestrator
from ...core.resource_manager import ResourceManager
from ...intelligence.knowledge_graph import graph_payload
from ...models.model_health import model_health_report
from ...models.ollama_gateway import OllamaGateway
from ...search.search_engine import PROVIDER_CLASSES
from ...storage.cache import Cache
from ...synthesis.report_builder import generate_reports
from ...utils.logging import setup_logging

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
setup_logging(get_config().get("app.log_level", "INFO"))
app = FastAPI(title="Research Swarm", version=__version__)
ORCH = Orchestrator(get_config(), echo=False)
ACTIVE: dict[str, asyncio.Task] = {}


class NewRun(BaseModel):
    topic: str = Field(min_length=3, max_length=2000)
    mode: str = "deep"
    angles: list[str] = []
    disable: list[str] = []
    enable: list[str] = []
    local_llm: bool = False
    model: str | None = None
    max_waves: int | None = Field(default=None, ge=3, le=30)
    max_queries: int | None = Field(default=None, ge=5, le=2000)
    max_documents: int | None = Field(default=None, ge=0, le=500)
    max_minutes: float | None = Field(default=None, gt=0, le=1440)
    follow_up_rounds: int | None = Field(default=None, ge=0, le=5)
    profile: str | None = None
    formats: list[str] | None = None


class AngleIn(BaseModel):
    angle: str = Field(min_length=2, max_length=120)


class ExportIn(BaseModel):
    formats: list[str] = ["md", "html", "pdf", "docx", "csv", "json", "xlsx"]


def _run_or_404(run_id: str) -> dict[str, Any]:
    run = ORCH.repo.get_run(run_id)
    if not run:
        raise HTTPException(404, "unknown run")
    return run


def _launch(run_id: str) -> None:
    if run_id in ACTIVE and not ACTIVE[run_id].done():
        raise HTTPException(409, "run is already executing in this dashboard")

    async def go() -> None:
        try:
            await ORCH.run(run_id)
        except Exception as exc:  # noqa: BLE001
            ORCH.bus.emit(run_id, "error", f"run crashed: {exc.__class__.__name__}: {exc}")
            ORCH.repo.update_run(run_id, status="failed")

    ACTIVE[run_id] = asyncio.create_task(go())


# ------------------------------------------------------------------ system
@app.get("/api/health")
async def health() -> dict[str, Any]:
    cfg = get_config()
    gw = OllamaGateway(cfg.get("ollama.base_url"), cfg.models, enabled=bool(cfg.get("ollama.enabled", True)))
    model = await model_health_report(gw)
    rm = ResourceManager(cfg)
    providers = {}
    for name, cls in PROVIDER_CLASSES.items():
        ok, reason = cls(None, cfg).configured()  # type: ignore[arg-type]
        providers[name] = {"configured": ok, "reason": reason, "kind": cfg.provider(name).get("kind"),
                           "access": cfg.provider(name).get("access")}
    for row in ORCH.repo.provider_statuses():
        if row["provider"] in providers:
            providers[row["provider"]].update(last_status=row["status"], last_ok=row["last_ok"], last_error=row["last_error"],
                                              ok_count=row["ok_count"], error_count=row["error_count"])
    return {"version": __version__, "model": model, "resources": {**rm.describe(), "sample": rm.sample()},
            "providers": providers, "db_mb": ORCH.db.size_mb(), "cache": Cache(ORCH.db).stats(),
            "active_in_dashboard": [k for k, t in ACTIVE.items() if not t.done()]}


@app.get("/api/stats")
def stats() -> dict[str, Any]:
    s = ORCH.repo.global_stats()
    qs = [r["quality"]["overall"] for r in ORCH.repo.list_runs(200) if r.get("quality")]
    s["avg_quality"] = round(sum(qs) / len(qs)) if qs else None
    s["total_agents"] = len(get_config().agent_specs())
    return s


@app.get("/api/agents")
def agent_roster() -> dict[str, Any]:
    cfg = get_config()
    return {"departments": cfg.agents.get("departments", {}),
            "agents": [{k: a.get(k) for k in ("id", "number", "name", "department", "waves", "tools", "instruction")}
                       for a in cfg.agent_specs()],
            "modes": {k: {"description": v.get("description"), "agents": v.get("agents"), "disable": v.get("disable"),
                          "max_queries": v.get("max_queries"), "max_documents": v.get("max_documents")}
                      for k, v in cfg.modes.get("modes", {}).items()}}


# -------------------------------------------------------------------- runs
@app.get("/api/runs")
def list_runs() -> list[dict[str, Any]]:
    out = []
    for r in ORCH.repo.list_runs(200):
        out.append({k: r.get(k) for k in ("id", "topic", "mode", "status", "current_wave", "created_at", "updated_at")}
                   | {"counts": ORCH.repo.run_counts(r["id"]), "quality": (r.get("quality") or {}).get("overall")})
    return out


@app.post("/api/runs")
async def create_run(body: NewRun) -> dict[str, Any]:
    try:
        run_id = ORCH.create_run(body.topic, mode=body.mode, angles=body.angles, enable=body.enable or None,
                                 disable=body.disable or None, local_llm=body.local_llm, model=body.model,
                                 limits={"max_waves": body.max_waves, "max_queries": body.max_queries,
                                         "max_documents": body.max_documents, "max_minutes": body.max_minutes,
                                         "max_follow_up_rounds": body.follow_up_rounds},
                                 profile=body.profile, formats=body.formats)
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc
    _launch(run_id)
    return {"run_id": run_id}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    run = _run_or_404(run_id)
    plan = run.get("plan") or {}
    tasks = ORCH.repo.tasks(run_id)
    tstat: dict[str, int] = {}
    for t in tasks:
        tstat[t["status"]] = tstat.get(t["status"], 0) + 1
    from ...core.checkpoint_manager import CheckpointManager

    cp = CheckpointManager(get_config().runs_dir / run_id).load() or {}
    providers: dict[str, dict[str, int]] = {}
    for row in ORCH.db.query("SELECT provider, status, COUNT(*) n FROM searches WHERE run_id=? GROUP BY provider, status",
                             (run_id,)):
        providers.setdefault(row["provider"], {})[row["status"]] = row["n"]
    return {"run": {k: run.get(k) for k in ("id", "topic", "mode", "status", "current_wave", "created_at", "updated_at",
                                             "finished_at", "control")},
            "config": run.get("config"), "counts": ORCH.repo.run_counts(run_id), "quality": run.get("quality"),
            "tasks": tstat, "plan": {k: plan.get(k) for k in ("angles", "hypotheses", "assignments", "waves_executed", "decisions",
                                                              "stop_reason", "local_model", "local_model_unavailable",
                                                              "planning_method", "coverage", "peer_review", "audit",
                                                              "provider_availability", "dynamic_agents", "memory_reuse",
                                                              "citation_network", "quantitative_summary", "alternative_hypotheses")},
            "checkpoint": {k: cp.get(k) for k in ("saved_at", "checkpoint_seq", "last_successful_operation", "budget",
                                                  "resumed_count", "current_wave")},
            "providers": providers, "executing_here": run_id in ACTIVE and not ACTIVE[run_id].done()}


@app.get("/api/runs/{run_id}/agents")
def run_agents(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    cfg = {a["id"]: a for a in get_config().agent_specs()}
    out = []
    for s in ORCH.repo.agent_states(run_id):
        spec = cfg.get(s["agent_id"], {})
        out.append({**{k: v for k, v in s.items() if k != "memory"}, "number": spec.get("number"),
                    "memory_tail": (s.get("memory") or [])[-3:]})
    return out


@app.get("/api/runs/{run_id}/events")
def run_events(run_id: str, after: int = 0, limit: int = 300) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    return ORCH.repo.events(run_id, after, min(limit, 1000)) if after else ORCH.repo.recent_events(run_id, min(limit, 1000))


@app.get("/api/runs/{run_id}/sources")
def run_sources(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    hits: dict[str, list[dict[str, Any]]] = {}
    for h in ORCH.repo.source_hits(run_id):
        hits.setdefault(h["source_id"], []).append({k: h[k] for k in ("provider", "query", "rank", "agent_id", "angle")})
    return [{**{k: s.get(k) for k in ("id", "title", "url", "domain", "year", "doi", "venue", "result_type", "pub_type",
                                       "citations", "full_text_status", "relevance", "authors", "reused_from")},
             "reliability": (s.get("reliability") or {}), "methodology": s.get("methodology"),
             "hits": hits.get(s["id"], [])} for s in ORCH.repo.sources(run_id)]


@app.get("/api/runs/{run_id}/claims")
def run_claims(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    return ORCH.repo.claims(run_id)


@app.get("/api/runs/{run_id}/contradictions")
def run_contradictions(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    claims = {c["id"]: c for c in ORCH.repo.claims(run_id)}
    out = []
    for ct in ORCH.repo.contradictions(run_id):
        out.append({**ct, "text_a": (claims.get(ct["claim_a"]) or {}).get("text"), "text_b": (claims.get(ct["claim_b"]) or {}).get("text")})
    return out


@app.get("/api/runs/{run_id}/gaps")
def run_gaps(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    return ORCH.repo.gaps(run_id)


@app.get("/api/runs/{run_id}/debates")
def run_debates(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    return ORCH.repo.debates(run_id)


@app.get("/api/runs/{run_id}/searches")
def run_searches(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    return ORCH.repo.searches(run_id)


@app.get("/api/runs/{run_id}/graph")
def run_graph(run_id: str, limit: int = 250) -> dict[str, Any]:
    _run_or_404(run_id)
    return graph_payload(run_id, ORCH.repo, min(limit, 800))


@app.get("/api/runs/{run_id}/entities/{entity_id}")
def entity_profile(run_id: str, entity_id: str) -> dict[str, Any]:
    _run_or_404(run_id)
    ent = ORCH.db.query_one("SELECT * FROM entities WHERE run_id=? AND id=?", (run_id, entity_id))
    if not ent:
        raise HTTPException(404, "unknown entity")
    mentions = ORCH.db.query("SELECT * FROM entity_mentions WHERE run_id=? AND entity_id=?", (run_id, entity_id))
    claims = {c["id"]: c for c in ORCH.repo.claims(run_id)}
    rels = [r for r in ORCH.repo.relations(run_id) if entity_id in (r["src"], r["dst"])]
    return {"entity": ent, "claims": [claims[m["claim_id"]] for m in mentions if m["claim_id"] in claims][:50],
            "sources": sorted({m["source_id"] for m in mentions}), "relations": rels[:100]}


@app.get("/api/runs/{run_id}/reports")
def run_reports(run_id: str) -> list[dict[str, Any]]:
    _run_or_404(run_id)
    return [{**r, "name": Path(r["path"]).name, "exists": Path(r["path"]).exists()} for r in ORCH.repo.reports(run_id)]


@app.get("/api/runs/{run_id}/reports/{name}")
def download_report(run_id: str, name: str) -> FileResponse:
    _run_or_404(run_id)
    base = (get_config().runs_dir / run_id / "reports").resolve()
    target = (base / name).resolve()
    if base not in target.parents or not target.is_file():
        raise HTTPException(404, "report not found")
    return FileResponse(target, filename=name)


@app.post("/api/runs/{run_id}/export")
async def export(run_id: str, body: ExportIn) -> dict[str, Any]:
    _run_or_404(run_id)
    allowed = {"md", "html", "pdf", "docx", "csv", "json", "xlsx"}
    fmts = [f for f in body.formats if f in allowed]
    written = await asyncio.to_thread(generate_reports, ORCH.repo, run_id, get_config().runs_dir / run_id / "reports",
                                      formats=fmts)
    return {"files": sorted(Path(v).name for k, v in written.items() if not k.startswith("_") and not k.endswith(".error"))}


@app.post("/api/runs/{run_id}/{action}")
async def control(run_id: str, action: str, body: AngleIn | None = None) -> dict[str, Any]:
    run = _run_or_404(run_id)
    if action == "pause":
        ORCH.pause(run_id)
    elif action == "stop":
        ORCH.stop(run_id)
    elif action == "resume":
        if run["status"] == "completed":
            raise HTTPException(400, "run already completed")
        _launch(run_id)
    elif action == "retry":
        n = ORCH.retry_failed(run_id)
        _launch(run_id)
        return {"reset": n}
    elif action == "angles":
        if not body:
            raise HTTPException(400, "angle required")
        ORCH.add_angle(run_id, body.angle.strip())
    else:
        raise HTTPException(404, "unknown action")
    return {"ok": True}


@app.websocket("/ws/runs/{run_id}")
async def ws_run(ws: WebSocket, run_id: str) -> None:
    await ws.accept()
    last = 0
    try:
        recent = ORCH.repo.recent_events(run_id, 150)
        if recent:
            last = recent[-1]["id"]
        await ws.send_json({"type": "snapshot", "events": recent, "counts": ORCH.repo.run_counts(run_id)})
        while True:
            await asyncio.sleep(1.0)
            new = ORCH.repo.events(run_id, last, 300)
            if new:
                last = new[-1]["id"]
            run = ORCH.repo.get_run(run_id) or {}
            await ws.send_json({"type": "update", "events": new, "counts": ORCH.repo.run_counts(run_id),
                                "status": run.get("status"), "wave": run.get("current_wave")})
    except (WebSocketDisconnect, RuntimeError):
        return


@app.exception_handler(KeyError)
async def key_error(_, exc: KeyError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=404)


app.mount("/", StaticFiles(directory=str(FRONTEND), html=True), name="frontend")
