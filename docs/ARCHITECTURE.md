# Architecture

```
            CLI (research_swarm/cli.py)          Dashboard (FastAPI + static JS)
                       │                                   │  REST + WebSocket (reads DB)
                       ▼                                   ▼
               ┌──────────────────── Orchestrator (core/orchestrator.py) ─────────────────────┐
               │ RunContext · TaskManager · ExecutionManager · CheckpointManager · EventBus  │
               │ ResourceManager (profiles, budgets)                                          │
               └───────┬──────────────────────┬─────────────────────┬────────────────────────┘
                       │                      │                     │
              36 agents + dynamic      SearchEngine (18          SafeFetcher → DocumentParser
              specialists (agents/)    providers, cache,          (PDF/OCR, DOCX, DOC, XLSX, CSV,
                       │               rate limits)               PPTX, HTML, TXT, MD, JSON, XML)
                       │                      │                     │
                       ▼                      ▼                     ▼
              Intelligence engine (intelligence/): NLP, claims, entities, reliability,
              contradictions, verification, temporal, quantitative, coverage, knowledge graph
                       │
                       ▼
              Synthesis (synthesis/): themes, literature review, debate matrix, dossier, reports
                       │
                       ▼
              SQLite (storage/): runs, tasks, events, searches, sources, source_hits, documents,
              passages, claims, entities, relations, contradictions, gaps, debates, verification_log,
              findings, reports, provider_status, http_cache  ·  runs/<id>/state.json checkpoints
                       ▲
              OllamaGateway (models/): optional local model, deterministic fallback everywhere
```

## Packages

| Package | Responsibility |
|---|---|
| `core/` | orchestrator and wave loop, run context, task/execution managers (dependencies, retries, timeouts, pause/stop), checkpoints, event bus, resource manager |
| `agents/` | one class per agent role (34 classes for 36 configured agents; some classes serve several configured agents with different query styles) plus dynamic specialists |
| `search/` | provider adapters, result normalisation, publication-type classification, search engine with cache, rate limits and session status |
| `ingestion/` | SSRF-safe fetcher (per-hop redirect validation, robots.txt, size/MIME limits, magic-byte sniffing), parsers with page/section provenance, OCR hand-off, metadata/reference extraction, tables |
| `intelligence/` | deterministic NLP and the analysis engines |
| `models/` | Ollama gateway (discovery, health, JSON mode, streaming, timeouts, retries, fallback model, token estimates), registry, deterministic fallbacks |
| `synthesis/` | thematic synthesis, literature review, debate matrix, evidence dossier, report builder and exporters |
| `storage/` | SQLite schema and repository, HTTP/search cache, TF-IDF vector store (optional Chroma), cross-run research memory |
| `dashboard/` | FastAPI app and the single-page frontend |
| `utils/` | canonicalisation, de-duplication, security, rate limiting, retries, logging with secret redaction |

## A run, step by step

1. `create_run` resolves the mode (agents, limits, formats), applies CLI overrides and stores the run.
2. `run` builds a `RunContext` (budget, search engine, fetcher, model gateway, resource profile),
   restores a checkpoint if one exists, checks Ollama when `--local-llm` is set, then runs the waves:
   `planning → discovery → collection → extraction → analysis → counter_research → debate →
   verification → gap_analysis ⇄ follow_up (n rounds) → synthesis`.
3. Each wave creates one task per participating agent (`run:wave:round:agent`). The execution
   manager starts ready tasks up to the profile's concurrency, honours dependencies inside the wave,
   applies a per-task timeout (bounded by the time budget), retries once and records the result.
4. After every task the checkpoint (`runs/<id>/state.json`) is rewritten atomically (temp file +
   fsync + rename) and a line is appended to `checkpoints.log`.
5. After gap analysis the orchestrator decides whether to run a follow-up round: open gaps vs
   remaining waves, query budget, time budget, and diminishing returns (new sources per round
   below `diminishing_returns_ratio`). Each decision and its reason are stored and shown.
6. Synthesis writes reports and datasets; the auditor re-checks every citation.

## Interruption and resume

Pause/stop are requested by writing `runs.control` in SQLite (from the CLI, the dashboard or
another process). The execution manager polls it between task completions, lets in-flight tasks
finish, saves the checkpoint and raises `RunInterrupted`. A crash or `Ctrl-C` leaves the last
checkpoint plus task rows. `research-swarm resume <run>` rebuilds the context: finished tasks are
skipped, tasks that were running are retried, budgets are restored from the database, and waves
already completed are not repeated. All writes are idempotent upserts keyed by deterministic ids
(`sha1` of content/URL/DOI), so redoing a task never duplicates sources, claims or relations.

## Data model highlights

* `sources` + `source_hits`: one row per unique source (DOI → canonical URL → title key), one hit
  per (provider, query, rank, agent, angle). This keeps the discovering agent per source.
* `passages`: text units with page, section and paragraph numbers. Claims point to their passage.
* `claims`: atomic sentence-level claims with polarity, hedges, numbers (normalised), study
  design, sample size, population, geography, time period, flags, verification status, assessment.
* `contradictions` + `debates`: pairwise conflicts with category, severity, genuineness, debate
  record (A–L protocol) and resolution; courtroom stages.
* `events`: every user-visible event. The dashboard only shows these, so it never invents activity.

## Local model use

`OllamaGateway` talks to `http://127.0.0.1:11434` (`/api/tags`, `/api/version`, `/api/generate`,
`/api/pull`). It chooses a model by the preference list in `config/models.yaml` (or `--model`),
uses JSON mode for structured output, disables "thinking" output, trims prompts to the model's
context, retries once, falls back to a second installed model, and records calls, failures, tokens
and time. Retrieved text is passed inside `<data>` delimiters with a note that it is untrusted.
Anything the model returns is validated: unknown claim ids, invalid JSON or empty output cause the
deterministic path to be used instead.

## Deviations from the original specification

* **Frontend:** plain JavaScript + CSS (no build step) instead of React/TypeScript/Tailwind, so the
  dashboard ships inside the Python package and works offline with no Node toolchain.
* **Vector store:** TF-IDF in SQLite by default; Chroma is optional. FAISS is not integrated.
* **Graph:** relationships are stored in SQLite and shown in the dashboard; Neo4j export is optional
  via the driver extra but there is no Neo4j sync job.
* **NER:** rule-based entity extraction by default; spaCy is optional.
