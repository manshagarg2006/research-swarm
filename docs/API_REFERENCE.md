# API reference

## CLI (`research-swarm`)

| Command | Purpose |
|---|---|
| `research --topic TEXT [--mode MODE] [--angles a,b] [--agents ids] [--disable ids] [--max-waves N] [--max-agents N] [--max-queries N] [--max-documents N] [--max-minutes M] [--follow-up-rounds N] [--local-llm] [--model TAG] [--profile P] [--formats md,html,pdf,docx,csv,json,xlsx] [--quiet]` | start an investigation and run it to completion (Ctrl-C checkpoints) |
| `resume RUN_ID [--retry-failed]` | continue a paused, stopped, interrupted or crashed run from its checkpoint |
| `status RUN_ID [--json]` | progress, counts, tasks and agents |
| `runs [--limit N]` | list runs |
| `pause RUN_ID` / `stop RUN_ID` | request pause/stop of a run executing in any process |
| `export RUN_ID [--formats …] [--reports executive,literature,dossier,disagreements,datasets] [--out DIR]` | regenerate reports and datasets |
| `dashboard [--host H] [--port P]` | web dashboard (default http://127.0.0.1:8765) |
| `doctor [--network]` | installation, hardware, Ollama, models, OCR, providers (and one live query per provider) |
| `models list` / `models pull NAME [--yes]` | local models (pull asks before downloading) |
| `memory QUERY [--limit N]` | search claims from earlier investigations |

Modes: `quick`, `deep` (default), `comprehensive`, `academic`, `competitive`, `due_diligence`,
`technology`, `regulatory`, `investigative`, `custom` (see `config/research_modes.yaml`).

## REST API (dashboard backend)

All endpoints read from the database, so runs started from the CLI appear too. JSON unless noted.

| Method & path | Description |
|---|---|
| `GET /api/health` | version, Ollama status and models, resource profile and live sample, provider configuration and last status, DB size, cache stats |
| `GET /api/stats` | totals across runs |
| `GET /api/agents` | departments, agent roster (instructions, waves, tools), mode summaries |
| `GET /api/runs` | runs with counts and quality |
| `POST /api/runs` | start a run. Body: `{topic, mode?, angles?, disable?, enable?, local_llm?, model?, max_waves?, max_queries?, max_documents?, max_minutes?, follow_up_rounds?, profile?, formats?}` → `{run_id}` |
| `GET /api/runs/{id}` | run, config, counts, quality, task status counts, plan (angles, hypotheses, waves, decisions, stop reason, coverage, provider availability, dynamic agents, audit), checkpoint summary, per-provider search status counts |
| `GET /api/runs/{id}/agents` | agent states (status, current task, last query, counts, errors, progress, recent memory) |
| `GET /api/runs/{id}/events?after=ID&limit=N` | recorded events (the activity feed) |
| `GET /api/runs/{id}/sources` | sources with reliability, methodology and every discovery hit |
| `GET /api/runs/{id}/claims` | claims with provenance and verification |
| `GET /api/runs/{id}/contradictions` | disagreements with both claim texts |
| `GET /api/runs/{id}/debates` | courtroom and debate statements |
| `GET /api/runs/{id}/gaps` | research gaps |
| `GET /api/runs/{id}/searches` | search log |
| `GET /api/runs/{id}/graph?limit=N` | knowledge-graph nodes and edges with provenance |
| `GET /api/runs/{id}/entities/{entity_id}` | entity profile: claims, sources, relations |
| `GET /api/runs/{id}/reports` | report files |
| `GET /api/runs/{id}/reports/{name}` | download a report file |
| `POST /api/runs/{id}/export` | regenerate reports. Body `{formats: [...]}` |
| `POST /api/runs/{id}/pause` · `/stop` · `/resume` · `/retry` | run controls |
| `POST /api/runs/{id}/angles` | add a research angle (`{angle}`), used by the next follow-up round |
| `WS /ws/runs/{id}` | `snapshot` (last 150 events + counts), then `update` messages each second with new events, counts, status and wave |

## Python API

```python
import asyncio
from research_swarm.config import load_config
from research_swarm.core.orchestrator import Orchestrator

orch = Orchestrator(load_config())
run_id = orch.create_run("How sustainable are AI agent marketplaces?", mode="quick", local_llm=False)
result = asyncio.run(orch.run(run_id))        # {"run_id", "status", "counts", "run_dir"}
claims = orch.repo.claims(run_id)             # every claim with provenance and verification
```

Useful building blocks: `research_swarm.search.search_engine.SearchEngine`,
`research_swarm.ingestion.fetcher.SafeFetcher`, `research_swarm.ingestion.document_parser.parse_document`,
`research_swarm.intelligence.claim_extractor.extract_from_passages`,
`research_swarm.intelligence.contradiction_detector.detect_contradictions`,
`research_swarm.intelligence.evidence_verifier.verify_claims`,
`research_swarm.synthesis.report_builder.generate_reports`.

## Output files (`runs/<run_id>/`)

| File | Content |
|---|---|
| `state.json`, `checkpoints.log` | checkpoint and its history |
| `reports/executive_report.*` | executive report (16 sections) in md/html/pdf/docx |
| `reports/literature_review.*` | literature review grouped by theme and publication type |
| `reports/evidence_dossier.*` | every claim with its evidence, status and assessment |
| `reports/disagreement_matrix.*`, `disagreements.json`, `debate_matrix.csv` | disagreements and debate records |
| `reports/sources.csv/json`, `claims.csv`, `entities.csv`, `relationships.csv`, `metrics.csv`, `citations.csv`, `searches.csv`, `verification_history.csv`, `agent_activity.csv` | datasets |
| `reports/intelligence_dataset.json/.xlsx` | combined dataset |
| `reports/themes.json`, `audit.json` | synthesis themes; citation audit |
