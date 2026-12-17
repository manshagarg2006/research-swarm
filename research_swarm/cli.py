"""Command-line interface: research-swarm <command>."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import get_config
from .utils.logging import setup_logging

MODES = ["quick", "deep", "comprehensive", "academic", "competitive", "due_diligence", "technology", "regulatory",
         "investigative", "custom"]
MODE_ALIASES = {"literature": "academic", "competitive-intelligence": "competitive", "due-diligence": "due_diligence",
                "investment": "due_diligence", "tech": "technology"}


def _orch(echo: bool = True):
    from .core.orchestrator import Orchestrator

    return Orchestrator(get_config(), echo=echo)


def _split(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _print_summary(res: dict[str, Any]) -> None:
    from .core.orchestrator import report_dir

    c = res["counts"]
    print(f"\nRun {res['run_id']}: {res['status']}")
    print(f"  sources {c['sources']} · documents {c['documents']} · claims {c['claims']} "
          f"(verified/strong {c['claims_verified']}) · disagreements {c['contradictions']} · searches {c['searches']}")
    rd = report_dir(get_config(), res["run_id"])
    if rd.exists():
        print(f"  reports: {rd}")
    if res["status"] in ("paused", "stopped", "interrupted"):
        print(f"  resume with: research-swarm resume {res['run_id']}")


def cmd_research(a: argparse.Namespace) -> int:
    mode = MODE_ALIASES.get(a.mode, a.mode)
    orch = _orch(not a.quiet)
    limits = {"max_waves": a.max_waves, "max_agents": a.max_agents, "max_queries": a.max_queries,
              "max_documents": a.max_documents, "max_minutes": a.max_minutes, "max_follow_up_rounds": a.follow_up_rounds}
    run_id = orch.create_run(a.topic, mode=mode, angles=_split(a.angles), enable=_split(a.agents) or None,
                             disable=_split(a.disable) or None, local_llm=a.local_llm, model=a.model, limits=limits,
                             profile=a.profile, formats=_split(a.formats) or None)
    print(f"run id: {run_id}")
    try:
        res = asyncio.run(orch.run(run_id))
    except KeyboardInterrupt:
        print(f"\ninterrupted; progress is checkpointed. Resume with: research-swarm resume {run_id}")
        return 130
    _print_summary(res)
    return 0


def cmd_resume(a: argparse.Namespace) -> int:
    orch = _orch(not a.quiet)
    run = orch.repo.get_run(a.run_id)
    if not run:
        print(f"unknown run {a.run_id}", file=sys.stderr)
        return 2
    if a.retry_failed:
        print(f"reset {orch.retry_failed(a.run_id)} failed task(s)")
    if run["status"] == "completed" and not a.retry_failed:
        print("run already completed (use --retry-failed to re-run failed tasks)")
        return 0
    try:
        res = asyncio.run(orch.run(a.run_id))
    except KeyboardInterrupt:
        print(f"\ninterrupted; resume again with: research-swarm resume {a.run_id}")
        return 130
    _print_summary(res)
    return 0


def cmd_status(a: argparse.Namespace) -> int:
    orch = _orch(False)
    run = orch.repo.get_run(a.run_id)
    if not run:
        print(f"unknown run {a.run_id}", file=sys.stderr)
        return 2
    counts = orch.repo.run_counts(a.run_id)
    tasks = orch.repo.tasks(a.run_id)
    plan = run.get("plan") or {}
    if a.json:
        print(json.dumps({"run": {k: run[k] for k in ("id", "topic", "mode", "status", "current_wave", "created_at", "updated_at")},
                          "counts": counts, "stop_reason": plan.get("stop_reason"), "quality": run.get("quality"),
                          "waves_executed": plan.get("waves_executed"),
                          "tasks": {s: sum(1 for t in tasks if t["status"] == s) for s in {t["status"] for t in tasks}}},
                         indent=2, default=str))
        return 0
    print(f"{run['id']}  [{run['status']}]  mode={run['mode']}  wave={run.get('current_wave')}")
    if run["status"] == "running" and run.get("updated_at"):
        from datetime import UTC, datetime

        idle = (datetime.now(UTC) - datetime.fromisoformat(run["updated_at"])).total_seconds() / 60
        last_event = orch.repo.recent_events(a.run_id, 1)
        if last_event:
            idle = min(idle, (datetime.now(UTC) - datetime.fromisoformat(last_event[-1]["ts"])).total_seconds() / 60)
        if idle > 10:
            print(f"note: no activity for {idle:.0f} min; if the process was killed or crashed, run: "
                  f"research-swarm resume {run['id']}")
    print(f"topic: {run['topic']}")
    print(f"waves executed: {', '.join(plan.get('waves_executed', []))}")
    print("counts: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    ts = {}
    for t in tasks:
        ts[t["status"]] = ts.get(t["status"], 0) + 1
    print("tasks: " + ", ".join(f"{k}={v}" for k, v in ts.items()))
    if plan.get("stop_reason"):
        print(f"stop reason: {plan['stop_reason']}")
    if run.get("quality"):
        print(f"research quality: {run['quality']['overall']}/100 ({run['quality']['tier']})")
    print("\nagents:")
    for s in orch.repo.agent_states(a.run_id):
        print(f"  {s['agent_id']:<28} {s['status']:<11} sources={s['sources_found']:<4} claims={s['claims_extracted']:<4} "
              f"errors={s['errors']}" + (f"  last error: {s['last_error'][:60]}" if s.get("last_error") else ""))
    return 0


def cmd_runs(a: argparse.Namespace) -> int:
    orch = _orch(False)
    for r in orch.repo.list_runs(a.limit):
        c = orch.repo.run_counts(r["id"])
        print(f"{r['id']:<60} {r['status']:<10} {r['mode']:<13} sources={c['sources']:<4} claims={c['claims']:<4} {r['topic'][:50]}")
    return 0


def cmd_export(a: argparse.Namespace) -> int:
    from .synthesis.report_builder import generate_reports

    orch = _orch(False)
    if not orch.repo.get_run(a.run_id):
        print(f"unknown run {a.run_id}", file=sys.stderr)
        return 2
    formats = _split(a.format) or ["md"]
    out = Path(a.out) if a.out else get_config().runs_dir / a.run_id / "reports"
    kinds = _split(a.reports) or ["executive", "literature", "dossier", "disagreements", "datasets"]
    written = generate_reports(orch.repo, a.run_id, out, kinds=kinds, formats=formats + (["md"] if "md" not in formats else []))
    failed = 0
    for k, v in sorted(written.items()):
        if k.endswith(".error"):
            failed += 1
            print(f"{k[:-6]:<34} FAILED: {v}", file=sys.stderr)
        elif not k.startswith("_"):
            print(f"{k:<34} {v}")
    return 1 if failed else 0


def cmd_dashboard(a: argparse.Namespace) -> int:
    import uvicorn

    cfg = get_config()
    host = a.host or cfg.get("dashboard.host", "127.0.0.1")
    port = a.port or int(cfg.get("dashboard.port", 8765))
    print(f"Research Swarm dashboard: http://{host}:{port}")
    uvicorn.run("research_swarm.dashboard.backend.app:app", host=host, port=port, log_level="warning")
    return 0


def cmd_pause(a: argparse.Namespace) -> int:
    _orch(False).pause(a.run_id)
    print("pause requested; the run checkpoints after in-flight tasks finish")
    return 0


def cmd_stop(a: argparse.Namespace) -> int:
    _orch(False).stop(a.run_id)
    print("stop requested")
    return 0


def cmd_doctor(a: argparse.Namespace) -> int:
    from .core.resource_manager import ResourceManager
    from .ingestion.ocr import tesseract_available
    from .intelligence.entity_extractor import spacy_available
    from .models.model_health import model_health_report
    from .models.ollama_gateway import OllamaGateway
    from .search.search_engine import PROVIDER_CLASSES
    from .storage.database import Database

    cfg = get_config()
    ok = True
    print(f"Research Swarm {__version__} — health check\n")
    print(f"python        {sys.version.split()[0]} ({'ok' if sys.version_info >= (3, 11) else 'needs 3.11+'})")
    rm = ResourceManager(cfg)
    hw = rm.hw
    print(f"hardware      {hw.get('cpu', hw['machine'])}, {hw['cpu_count']} cores, {hw['ram_gb']} GB RAM, GPU: {hw['gpu']}")
    print(f"profile       {rm.profile} (agents x{rm.max_concurrent_agents}, fetches x{rm.max_concurrent_fetches}, "
          f"local model processes x{rm.max_local_model_calls})")
    try:
        db = Database(cfg.db_path)
        print(f"database      {cfg.db_path} ({db.size_mb()} MB) ok")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"database      FAILED: {exc}")
    gw = OllamaGateway(cfg.get("ollama.base_url"), cfg.models, enabled=True)
    h = asyncio.run(model_health_report(gw))
    if h["available"]:
        print(f"ollama        available at {h['base_url']} (version {h.get('version')}); selected model: {h.get('selected')}")
        for m in h["models"]:
            print(f"              - {m['name']} ({m['parameter_size']}, {m['quantization']}) licence: {m['licence']}")
    else:
        print(f"ollama        not available ({h.get('reason')}) — deterministic fallback will be used")
    print("              functions improved by a local model: " + "; ".join(h["functions"]["improved_by_local_model"]))
    print("              functions that never need one: " + ", ".join(h["functions"]["never_uses_local_model"]))
    print(f"spaCy NER     {'available' if spacy_available() else 'not installed (rule-based NER in use)'}")
    print(f"tesseract OCR {'available' if tesseract_available() else 'not installed (scanned PDFs flagged ocr_unavailable; brew install tesseract)'}")
    import importlib.util as _iu

    print("PyMuPDF (optional, AGPL-3.0) " + ("installed: layout-aware PDF extraction and PDF export enabled"
          if _iu.find_spec("pymupdf") else "not installed: PDF text via pypdf, PDF export skipped "
          "(pip install 'research-swarm[pdf]')"))
    print(f"textutil      {'available (.doc support)' if shutil.which('textutil') else 'not available (.doc unsupported)'}")
    print("\nsearch providers:")
    for name, cls in PROVIDER_CLASSES.items():
        spec = cfg.provider(name)
        p = cls(None, cfg)  # type: ignore[arg-type]
        usable, reason = p.configured()
        print(f"  {name:<17} {'ready' if usable else 'needs setup':<12} {reason or spec.get('access', '')}")
    if a.network:
        print("\nlive provider probe (one query each):")
        asyncio.run(_probe(cfg))
    paid = [k for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "SERPAPI_KEY", "TAVILY_API_KEY")]
    print(f"\npaid APIs     none required; keys {paid} are never read by this application")
    return 0 if ok else 1


async def _probe(cfg) -> None:
    from .search.search_engine import SearchEngine
    from .storage.cache import Cache
    from .storage.database import Database
    from .storage.repositories import Repository

    db = Database(":memory:")
    repo = Repository(db)
    eng = SearchEngine(cfg, repo, Cache(db, 0))
    for name in eng.providers:
        if not eng.providers[name].configured()[0]:
            print(f"  {name:<17} skipped (not configured)")
            continue
        r = await eng.search(name, "artificial intelligence business models", limit=3)
        print(f"  {name:<17} {r.status:<13} {len(r.results)} results {(r.error or '')[:80]}")
    await eng.close()


def cmd_models(a: argparse.Namespace) -> int:
    from .models.ollama_gateway import OllamaGateway

    cfg = get_config()
    gw = OllamaGateway(cfg.get("ollama.base_url"), cfg.models, enabled=True)
    if a.action == "list":
        h = asyncio.run(gw.health(force=True))
        if not h["available"]:
            print(f"Ollama not available: {h.get('reason')}")
            return 1
        for m in h["models"]:
            print(f"{m['name']:<30} {m['parameter_size']:<8} {m['quantization']:<8} ctx={m['context_length']} {round(m['size_bytes'] / 1e9, 1)} GB")
        print(f"selected by preference order: {h.get('selected')}")
        return 0
    name = a.name or cfg.models.get("suggested_pulls", {}).get("balanced", "qwen2.5:7b")
    if not a.yes:
        ans = input(f"Download model '{name}' with Ollama? This can be several GB. [y/N] ").strip().lower()
        if ans not in ("y", "yes"):
            print("cancelled")
            return 1

    async def go() -> None:
        async for evt in gw.pull(name):
            if evt.get("total") and evt.get("completed"):
                print(f"\r{evt.get('status')}: {evt['completed'] / evt['total']:.0%}", end="", flush=True)
            elif evt.get("status"):
                print(f"\n{evt['status']}", end="", flush=True)
        print()

    asyncio.run(go())
    return 0


def cmd_memory(a: argparse.Namespace) -> int:
    from .storage.repositories import Repository
    from .storage.research_memory import ResearchMemory

    orch = _orch(False)
    mem = ResearchMemory(Repository(orch.db))
    for r in mem.related_runs(a.query):
        print(f"run {r['id']}  score={r['score']:.2f}  {r['text'][:80]}")
    for c in mem.search_claims(a.query, k=a.limit):
        print(f"[{c['verification']}] {c['text'][:140]}\n    {c.get('title') or ''} {c.get('url') or ''}  (run {c['run_id']})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="research-swarm", description="Autonomous multi-agent research system (local models, free sources).")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--log-level", default=None)
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("research", help="start a new investigation")
    r.add_argument("--topic", required=True)
    r.add_argument("--mode", default="deep", choices=MODES + list(MODE_ALIASES))
    r.add_argument("--angles", help="comma-separated extra research angles")
    r.add_argument("--agents", help="comma-separated agent ids to enable in addition to the mode's")
    r.add_argument("--disable", help="comma-separated agent ids to disable")
    r.add_argument("--max-waves", type=int)
    r.add_argument("--max-agents", type=int)
    r.add_argument("--max-queries", type=int)
    r.add_argument("--max-documents", type=int)
    r.add_argument("--max-minutes", type=float)
    r.add_argument("--follow-up-rounds", type=int)
    r.add_argument("--local-llm", action="store_true", help="use a local Ollama model where it helps")
    r.add_argument("--model", help="Ollama model tag, e.g. qwen2.5:7b")
    r.add_argument("--profile", choices=["lightweight", "balanced", "high_capacity"])
    r.add_argument("--formats", help="report formats, e.g. md,html,pdf,docx,csv,json,xlsx")
    r.add_argument("--quiet", action="store_true")
    r.set_defaults(func=cmd_research)

    s = sub.add_parser("resume", help="resume an interrupted, paused or failed run from its last checkpoint")
    s.add_argument("run_id")
    s.add_argument("--retry-failed", action="store_true")
    s.add_argument("--quiet", action="store_true")
    s.set_defaults(func=cmd_resume)

    s = sub.add_parser("status", help="show run status")
    s.add_argument("run_id")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("runs", help="list runs")
    s.add_argument("--limit", type=int, default=30)
    s.set_defaults(func=cmd_runs)

    s = sub.add_parser("export", help="(re)generate reports and datasets for a run")
    s.add_argument("run_id")
    s.add_argument("--formats", "--format", dest="format", default="md,html", help="md,html,pdf,docx,csv,json,xlsx")
    s.add_argument("--reports", help="executive,literature,dossier,disagreements,datasets")
    s.add_argument("--out")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("dashboard", help="launch the web dashboard")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    s.set_defaults(func=cmd_dashboard)

    for name, fn in (("pause", cmd_pause), ("stop", cmd_stop)):
        s = sub.add_parser(name, help=f"{name} a running investigation")
        s.add_argument("run_id")
        s.set_defaults(func=fn)

    s = sub.add_parser("doctor", help="check installation, hardware, Ollama and providers")
    s.add_argument("--network", action="store_true", help="also send one live query to each provider")
    s.set_defaults(func=cmd_doctor)

    s = sub.add_parser("models", help="list or pull local models")
    s.add_argument("action", choices=["list", "pull"])
    s.add_argument("name", nargs="?")
    s.add_argument("--yes", action="store_true", help="do not ask before downloading")
    s.set_defaults(func=cmd_models)

    s = sub.add_parser("memory", help="search persistent research memory")
    s.add_argument("query")
    s.add_argument("--limit", type=int, default=10)
    s.set_defaults(func=cmd_memory)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    setup_logging(args.log_level or get_config().get("app.log_level", "INFO"))
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
