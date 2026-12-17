# Installation (macOS)

Research Swarm is a Python 3.11+ application. It runs on Apple Silicon (M1–M4) and Intel Macs.
No API keys and no paid services are needed. A local model (Ollama) is optional.

## 1. Python

```bash
brew install python@3.11        # or 3.12
```

## 2. Install Research Swarm

```bash
cd research_swarm
scripts/install_macos.sh        # creates .venv, installs the package, runs `research-swarm doctor`
source .venv/bin/activate
```

Equivalent manual steps:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -e ".[pdf]"     # drop [pdf] to avoid PyMuPDF (AGPL-3.0); PDF text then uses pypdf
```

Optional extras: `.[ocr]` (pytesseract wrapper; also `brew install tesseract`), `.[nlp]` (spaCy NER),
`.[vector]` (Chroma vector store, `RS_VECTOR__BACKEND=chroma`), `.[graph]` (Neo4j driver), `.[dev]` (tests, lint).

## 3. Optional: local model with Ollama

Without a model every step runs on deterministic algorithms. A model improves planning, query
expansion, alternative hypotheses, contradiction classification and narrative synthesis.

```bash
brew install ollama              # or download from ollama.com
ollama serve                     # if the menu-bar app is not running
research-swarm models list       # shows installed models and which one will be used
```

Model downloads are large (4–20 GB) and are **never started automatically**.
`research-swarm models pull <name>` asks before downloading. Suggestions by memory:

| Unified memory | Suggested models | Notes |
|---|---|---|
| 8 GB | `qwen2.5:3b`, `gemma3:4b`, `phi4-mini` | use profile `lightweight` |
| 16 GB | `qwen2.5:7b`, `llama3.1:8b`, `gemma3:12b` (Q4) | profile `balanced` |
| 24–36 GB | `qwen2.5:14b`, `gemma3:27b` (Q4), `mistral-small` | profile `balanced`/`high_capacity` |
| 64 GB+ | `qwen2.5:32b`, `llama3.3:70b` (Q4) | profile `high_capacity` |

Check each model's licence (shown by `research-swarm models list`) before commercial use.
Apple Silicon runs models on the GPU through Metal automatically. On Intel Macs, models run on the
CPU: prefer 3B–8B models.

## 4. Optional: general web search through SearXNG

General web engines (Google, Bing, Brave) have no free keyless API. A private SearXNG instance is
the free route:

```bash
docker compose --profile searxng up -d searxng    # needs Docker Desktop; pulls searxng/searxng
export RS_SEARCH__SEARXNG_URL=http://127.0.0.1:8888
research-swarm doctor --network
```

The `searxng/settings.yml` in this repository enables the JSON API. Without SearXNG these providers
report `unconfigured`; the academic, reference, news and government providers still work.

## 5. Verify

```bash
research-swarm doctor             # hardware, profile, Ollama, models, OCR, providers
research-swarm doctor --network   # also sends one live query to each provider
pytest -q                         # offline test suite (requires .[dev])
```

## Hardware profiles

`performance.profile: auto` picks a profile from CPU count and memory:

| Profile | Concurrent agents | Concurrent fetches | Local model calls | Picked when |
|---|---|---|---|---|
| lightweight | 2 | 2 | 1 | < 16 GB RAM or < 8 cores |
| balanced | 4 | 4 | 1 | ≥ 16 GB RAM and ≥ 8 cores |
| high_capacity | 8 | 8 | 2 | ≥ 32 GB RAM and ≥ 10 cores |

Local model concurrency is also capped by memory: none below 8 GB, one from 8 GB, then one per 16 GB.
Pass `--profile` to override the automatic choice.

## Docker (optional)

```bash
docker compose up -d              # dashboard on http://127.0.0.1:8765
```

The container reaches Ollama on the host at `host.docker.internal:11434`. The native install is the
primary, tested path; the Docker files are provided but were not built during this release's
validation (see CHANGELOG).

## Uninstall

Delete the folder. Research data lives in `data/` (SQLite database and cache) and `runs/` (checkpoints
and reports) inside it. Ollama models are managed separately (`ollama rm <model>`).
