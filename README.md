# Research Swarm

**An autonomous, multi-agent research system that runs on your Mac with local models and free
sources.** Give it a question; 36 specialised agents (plus specialists created for the topic) plan
the investigation, search 18 free sources, read papers and documents, extract atomic claims with
page-level provenance, hunt for counter-evidence, debate contradictions, verify every claim and write
cited reports in seven formats. A live dashboard shows exactly what each agent is doing.

* **No paid APIs, no mandatory keys.** No OpenAI, Anthropic, Gemini, Perplexity, SerpAPI, Tavily,
  Exa, etc. Nothing is silently used as a fallback. `research-swarm doctor` lists every provider used.
* **Local models are optional.** With [Ollama](https://ollama.com) it uses a local model for planning,
  query expansion and debate; without it, every step has a deterministic implementation.
* **Honest by construction.** Unavailable or blocked sources are reported as such, claims are graded
  by what the retrieved text actually supports, agent agreement is never counted as evidence, and
  the dashboard shows only recorded events.

> Status: v0.1.0. Built and validated on an Apple M4 Pro (macOS, Python 3.11). See
> [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for what was tested and the bugs validation found,
> and *Known limitations* below before relying on results.

## Quick start (macOS)

```bash
git clone <your fork url> research_swarm && cd research_swarm
./scripts/install_macos.sh            # creates .venv, installs, runs `doctor`
source .venv/bin/activate
research-swarm research --mode quick --topic "Evidence on AI copilots and developer productivity"
research-swarm dashboard              # http://127.0.0.1:8765
```

Optional, recommended:

```bash
brew install ollama && ollama serve &   # local model gateway
ollama pull qwen2.5:7b                  # ~4.7 GB; you choose the model, nothing is pulled automatically
pip install -e ".[pdf]"                 # PyMuPDF: better PDF extraction + PDF reports (AGPL-3.0, see NOTICE)
brew install tesseract                  # OCR for scanned PDFs
```

For general web search, run a local [SearXNG](https://docs.searxng.org) (`docker compose --profile
searxng up -d`, see [docs/SEARCH_SOURCES.md](docs/SEARCH_SOURCES.md)). Without it, web coverage is
limited to DuckDuckGo's HTML endpoint, which often answers automated clients with a challenge page.
Research Swarm reports that as `blocked` and does not try to bypass it.

Full instructions: [docs/INSTALLATION.md](docs/INSTALLATION.md).

## What a run does

```
planning → discovery → collection → extraction → analysis → counter-research → debate
        → verification → gap analysis ⇄ follow-up (up to N rounds) → synthesis
```

| Wave | What happens |
|---|---|
| Planning | Strategy planner splits the topic into angles and hypotheses (local model or templates); query agent builds query variants; research memory finds evidence from earlier runs |
| Discovery | Web, academic, news, government and reference scouts search their permitted providers; every search is logged with its status |
| Collection | Safe fetcher downloads full text (robots.txt, SSRF and size checks); PDFs are parsed in an isolated process |
| Extraction | Atomic claims, numbers, entities, study design and hedges with page/section provenance |
| Analysis | Source reliability, temporal, quantitative and thematic analysis; knowledge graph |
| Counter-research | Agents search specifically for negative evidence, failed replications and opposing views |
| Debate | Contradictions are classified (8 categories) and debated through a 12-step protocol; a courtroom review challenges key findings in 8 stages |
| Verification | Each claim gets one of 8 statuses (`verified`, `strongly_supported`, … `unsupported`, `unverified`) based on grounding, source reliability and independent corroboration |
| Gap analysis / follow-up | Under-covered angles and open questions spawn targeted follow-up rounds and dynamic specialist agents |
| Synthesis | Reports, datasets, a citation audit and a transparent quality score |

Every step is checkpointed. `research-swarm pause|stop|resume <run-id>` works from another
terminal, and a run interrupted by a crash or power loss resumes without repeating finished tasks.

## Modes

| Mode | Use it for | Budget (queries / documents / minutes) |
|---|---|---|
| `quick` | a focused answer in a few minutes | 30 / 8 / 10 |
| `deep` | multi-angle investigation with academic research and verification | 120 / 25 / 30 |
| `comprehensive` | every agent, broad discovery, extensive follow-up | 260 / 60 / 90 |
| `academic` | literature review, methodology and research gaps | 120 / 25 / 30 |
| `competitive` | markets, companies, competitors, products | 120 / 25 / 30 |
| `due_diligence` | a company: founders, financial evidence, risks | 120 / 25 / 30 |
| `technology` | technical maturity, implementation and limitations | 120 / 25 / 30 |
| `regulatory` | laws, guidance and jurisdictional differences | 120 / 25 / 30 |
| `investigative` | organisations, events and relationships from lawful public information | 120 / 25 / 30 |
| `custom` | your own agents, angles and limits | 120 / 25 / 30 |

Every limit can be overridden (`--max-queries`, `--max-documents`, `--max-minutes`,
`--follow-up-rounds`, `--agents`, `--disable`, `--angles`). Resource profiles (`lightweight`,
`balanced`, `high_capacity`) are chosen from your hardware automatically.

## Outputs

Each run writes to `runs/<run-id>/reports/`:

| Report | Contents |
|---|---|
| Executive report | answer, key findings with confidence, evidence strength, contradictions, uncertainties, methodology, source coverage (including sources that failed), quality score, numbered references |
| Literature review | studies by theme with design, sample, findings and limitations |
| Evidence dossier | every claim with source, page/section, verification status and reasoning |
| Disagreement matrix | `disagreements.json` and `debate_matrix.csv` with each debate's 12 steps |
| Datasets | sources, claims, entities, contradictions and searches as CSV/JSON/XLSX, plus the knowledge graph |

Formats: Markdown, HTML, PDF (needs the `pdf` extra), DOCX, CSV, JSON, XLSX.
See [examples/sample_reports](examples/sample_reports) for output from a real run.

## Dashboard

`research-swarm dashboard` serves a local web app on `127.0.0.1:8765`: start and control
investigations, watch each agent's task and progress, follow the live activity feed (WebSocket), and
explore sources, claims, contradictions and debates, the knowledge graph, the search log with every
provider's status, and the reports. It reads the same database as the CLI and displays only
recorded events; when nothing is running, it says so.

## Measured results

All numbers below were measured, not estimated. Reproduce them with `make test` and `make bench`.

* **Tests:** 183 offline tests pass (unit, integration and benchmark; no network, keys or models).
* **Benchmarks** (`benchmarks/`, small hand-labelled sets; see the caveat below):

  | Task | n | Result |
  |---|---|---|
  | Claim polarity | 30 | accuracy 0.967 |
  | Claim detection | 28 | precision 1.00, recall 0.87, F1 0.93 |
  | Contradiction detection | 20 | precision 1.00, recall 0.90, F1 0.95 |
  | Offline pipeline (fixture corpus) | — | 0.7 s end to end |

  Caveat: these sets are small and were used while tuning the rules, so they are **not held-out
  test sets** and overstate real-world accuracy.

## Acceptance run

The acceptance task was run live on 2026-12-16 on an Apple M4 Pro (12 cores, 25.8 GB RAM) with
Ollama 0.40.22 and `gemma4:latest`, without SearXNG:

```bash
research-swarm research --mode deep --local-llm --formats md,html,pdf,docx,csv,json,xlsx --topic \
  "Identify emerging AI business models globally, determine which are commercially sustainable, investigate their economics and competitive advantages, and identify which can be replicated in India."
```

Final run `20261216-170454-…-b024` (reports in [examples/sample_reports/ai_business_models_india](examples/sample_reports/ai_business_models_india)):

| | Result |
|---|---|
| Interruption | paused from a second terminal during discovery (`research-swarm pause`); checkpoint 13 written after in-flight tasks; `research-swarm resume` continued without repeating the 11 finished tasks; 64 checkpoints in total |
| Run | completed, 51/51 tasks, 11 waves including one follow-up round with a dynamically created specialist; 4.4 min of active time |
| Local model | planned the 8 angles and 4 competing hypotheses, expanded queries and classified debates; all output checked against stored claims |
| Research memory | found 3 earlier runs on the topic; reused 10 sources and 10 claims with provenance, re-verified them, and marked 1 outdated |
| Sources | 396 discovered; 19 documents read in full, 61 abstracts; 4 blocked by robots.txt, 2 timeouts, 2 empty (all listed in the report) |
| Claims | 714 extracted with page/section provenance: 198 strongly supported, 513 partially supported, 3 outdated |
| Contradictions | 0 genuine contradictions between independent sources (see limitations) |
| Citation audit | passed: 441 claim citations and 179 references checked, no problems |
| Quality score | 73/100 (strong). The components show the weak points: source relevance 30, source diversity 12, counter-evidence coverage 48 |

**Coverage, as the report states it:** OpenAlex, Crossref, DOAJ, Europe PMC (1 error), PubMed,
arXiv, Federal Register, World Bank and Wikipedia returned results. DuckDuckGo answered with a
challenge page (5 × `blocked`), SEC EDGAR refused access (403), Semantic Scholar and GDELT
rate-limited (429), and Wikidata returned nothing. SearXNG, Google, Bing and Brave were **not
searched** because they need configuration.

**Honest assessment of the output.** The pipeline worked as designed, but on this topic the answer
quality is limited. Without a general web engine, the evidence comes almost entirely from scholarly
indexes, and their lexical search returns many papers on general AI adoption and governance, not
on the economics of specific AI business models. The key findings are therefore well grounded but
only loosely answer the question; the report says this through its relevance score and gaps. For
this kind of commercial question, configure SearXNG and expect to review the evidence dossier.

Earlier live runs on the same day are documented in [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md).
They found and fixed a MuPDF segmentation fault (the run recovered with `resume`), the `doi.org`
independence bug, broken research memory, methodology statements and headings shown as findings,
and export failures.

## Known limitations

* **General web search needs SearXNG.** Without it, DuckDuckGo's HTML endpoint is the only general
  engine, and it usually serves automated clients a challenge page (reported as `blocked`). Google and
  Bing are reachable only through your own SearXNG instance; Brave and Google CSE need your own
  free-tier keys.
* **Free APIs rate-limit.** Semantic Scholar's shared pool and GDELT often return HTTP 429, and SEC
  EDGAR returns 403 unless you set a contact e-mail. These failures are logged and reported, and
  coverage is reduced.
* **Mostly abstracts.** Many papers are paywalled, so most academic claims rest on abstracts.
  Claims are labelled with their evidence basis (`full_text`, `abstract` or `snippet`) and
  abstract-only claims cannot be fully verified.
* **Lexical NLP.** Claim extraction, polarity, contradiction pairing and entity recognition are
  rule-based plus TF-IDF. They miss paraphrased contradictions and sarcasm, and the benchmarks are
  not held out. Local-model checks are optional, and a model's output is treated as untrusted.
* **Contradictions need overlap.** Two claims are compared only when they share vocabulary; on broad
  topics a run may honestly report zero contradictions.
* **No CAPTCHA or paywall bypass, by design.** Sources behind them stay unread.
* **OCR** needs `tesseract`; PDF report export and the better PDF parser need the AGPL-licensed
  PyMuPDF extra.
* **Single machine.** SQLite and a TF-IDF vector store; no FAISS or Neo4j sync (optional ChromaDB
  hook only). The frontend is plain JavaScript (no React build step).
* **Docker files are provided but were not built during validation.**
* **This is not professional advice.** Reports are research aids. Review key findings and sources
  before acting, especially on people or legal, medical or financial questions.

## Roadmap

* Held-out evaluation sets and an optional local-model claim classifier.
* Embedding-based contradiction pairing (local sentence-transformers) to catch paraphrases.
* More free sources: CORE, OECD, UN data, national registries, patents (EPO/USPTO bulk).
* Smarter full-text discovery (Unpaywall, publisher OA links).
* Multi-user dashboard with authentication; optional Neo4j export.
* Packaged macOS app.

## Documentation

[Installation](docs/INSTALLATION.md) · [Architecture](docs/ARCHITECTURE.md) ·
[Agents](docs/AGENTS.md) · [Search sources](docs/SEARCH_SOURCES.md) ·
[API and CLI](docs/API_REFERENCE.md) · [Security](docs/SECURITY.md) ·
[Troubleshooting](docs/TROUBLESHOOTING.md) · [Contributing](CONTRIBUTING.md) ·
[Changelog](CHANGELOG.md)

## Licence

Apache-2.0 ([LICENSE](LICENSE)). Optional components have their own licences ([NOTICE](NOTICE)).
