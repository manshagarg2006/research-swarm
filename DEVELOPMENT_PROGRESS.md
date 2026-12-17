# Development progress

Status legend: **done** (implemented and tested), **partial** (works with stated limits), **not done**.
"Tested" means covered by the offline test suite unless a live check is named.

## Checkpoint log

| Phase | Scope | Status | Evidence |
|---|---|---|---|
| 1. Foundation | package layout, config (YAML + env overrides), SQLite schema and repository, logging with redaction, CLI skeleton, `doctor` | done | unit tests (storage, security); `research-swarm doctor` run on the target Mac |
| 2. Local model gateway | Ollama discovery/health, registry and preference order, JSON mode, timeouts, retries, second-model fallback, token estimates, streaming, guarded `pull`, deterministic fallbacks | done | `tests/unit/test_models.py`; live: gemma4:latest (8B Q4_K_M) via Ollama 0.40.22 |
| 3. Search | 18 providers (web, academic, reference, news, government), normalisation, publication types, abstract reconstruction, cache, client rate limits, session status, honest coverage | done (general web needs SearXNG) | `tests/unit/test_search.py`; live probe with `doctor --network` |
| 4. Ingestion | SSRF-safe fetcher (per-hop redirect validation, robots.txt, size/MIME), PDF (PyMuPDF in an isolated process; pypdf fallback; OCR hand-off), DOCX, DOC, XLSX, CSV, PPTX, HTML, TXT, MD, JSON, XML with page/section provenance | done (OCR needs tesseract) | `tests/unit/test_ingestion.py`, `tests/integration/test_fetcher.py` |
| 5. Intelligence engine | claims, entities, numbers, polarity, hedges, study design, source reliability, contradictions (8 categories), verification (8 statuses), temporal, quantitative, coverage, knowledge graph, research memory | done (lexical; see limitations) | unit tests; benchmarks |
| 6. Agents and orchestration | 36 configured agents + dynamic specialists, 11-wave loop with follow-up decisions, dependencies, retries, timeouts, pause/stop/resume, atomic checkpoints | done | `tests/integration/test_pipeline.py`; live pause, crash and resume (below) |
| 7. Synthesis and reports | executive report (16 sections), literature review, evidence dossier, disagreement matrix, datasets; MD/HTML/PDF/DOCX/CSV/JSON/XLSX; citation audit | done | pipeline tests; live run reports |
| 8. Dashboard | FastAPI REST + WebSocket, vanilla JS frontend: overview, new investigation, live agents, activity feed, sources, claims, contradictions/courtroom, graph explorer, search log, reports, system | done | `tests/integration/test_dashboard_cli.py`; checked in a browser during the live run |
| 9. Tests and benchmarks | 183 offline tests, labelled benchmark sets, CI workflows | done | `pytest -q`; `benchmarks/results/latest.json` |
| 10. Documentation and packaging | README, docs/, SECURITY, CONTRIBUTING, CHANGELOG, LICENSE/NOTICE, Makefile, install script, Docker files, ZIP builder | done (Docker files not built) | this repository |

## Problems found by validation and fixed

Each item was found by a test or a live run, not assumed.

| Found by | Problem | Fix |
|---|---|---|
| offline smoke run | follow-up round never ran (off-by-one in wave limit) | corrected the limit check |
| offline smoke run | two agreeing claims were flagged as a contradiction (negation wording) | negation asymmetry only counts when the claims do not point the same direction |
| unit test | "Compute costs rose, reducing margins" scored as favourable | direction verbs now bind to the nearest cost/benefit noun |
| unit test | near-duplicate detection missed "18%" vs "18 %" | normaliser separates "%" and drops sentence full stops |
| unit test | an injected instruction in a page became a claim | instruction-like sentences are excluded from claim extraction |
| unit test | HTML section headings lost (trafilatura precision mode) | sections restored from the original HTML |
| unit test | corrupt PDF crashed the pypdf fallback | errors caught; warning recorded |
| unit test | bearer tokens were not redacted from logs | redaction patterns fixed and tested |
| live run | local-model planning output truncated at 1,024 tokens → silent fallback | larger limit, concise prompt, failure reason recorded in events |
| live run | **segmentation fault in MuPDF** while parsing a web PDF (thread-unsafe native code) | every PDF parsed in an isolated child process with CPU limit and timeout |
| live run | checkpoint sequence number never advanced within a session | `save()` advances the caller's state |
| live run | elapsed time lost after a crash-resume (time budget under-counted) | checkpoints carry the budget from the first save of a session |
| live run | **229 of 462 sources share the domain `doi.org`** → different papers treated as one source, suppressing contradiction pairing and corroboration | independence keyed by DOI / record / site (`independence_key`) |
| live run | the same abstract stored under two records counted as corroboration | verbatim copies (cosine ≥ 0.95) are not independent evidence |
| live run | an illegal control character from a PDF caption failed XLSX export and the whole report task | cells sanitised; each export format now fails independently |
| live run | a failed export was logged as "wrote … .error" | export failures are error events; `export` exits non-zero |
| live run (second run on the same topic reused 0 items) | **research memory never reused anything**: the vector store let a row's own `id` overwrite its composite key, so every lookup failed; no test covered reuse | key fixed; end-to-end reuse test added |
| new test | reused full-text claims were marked "unsupported" because their passages live in the earlier run | verifier reads passages from the run a source was reused from |
| live run report review | **key findings were sources describing their own methods** ("The search strategy was developed…"), with PDF section headings glued on ("CONCLUSION …", "3.2.3 …") | headings stripped from sentence starts; self-descriptive methodology statements tagged `kind:methodology`, kept in the dossier, never shown as findings |
| live run | 24 of 25 "unmatched" in-text citations came from documents with no parsed reference list; they were scored as failures and flagged on claims | reported as "not checkable"; quality score counts only real checks and explains the rest |
| live run | DOCX export failed on the same control characters | XML-illegal characters stripped for DOCX too |
| live run | `export` used `--format` while `research` used `--formats` | both spellings accepted |
| review | hypothesis template repeated the whole topic ("…India..") and the report did not say hypotheses were templated | concise template; report states whether hypotheses came from the model or the template |
| live run report review | a bibliography entry and figure captions/titles without a verb were extracted as claims | reference sections skipped; reference entries, captions and verb-less titles rejected |
| review | memory cap made local models unusable on 8 GB Macs | one model call allowed from 8 GB |
| review | PyMuPDF (AGPL-3.0) was a hard dependency of an Apache-2.0 project | moved to the optional `pdf` extra; pypdf fallback |

## Live validation on the target machine (2026-12-16)

Machine: Apple M4 Pro, 12 cores, 25.8 GB RAM, macOS; Ollama 0.40.22 with gemma4:latest and gemma:latest.

**Run 1** (`20261216-163252-…-35aa`, deep, `--local-llm`): pause, crash and resume demonstration.
* Paused from a second process (`research-swarm pause`) during discovery; checkpointed after in-flight tasks.
* Resumed (`research-swarm resume`); during collection the process **crashed with SIGSEGV in MuPDF**
  (see above). The run stayed at status `running`.
* Resumed again with the fixed code: finished tasks were not repeated; the run completed with 462
  sources, 16 full-text documents, 745 claims (127 verified/strongly supported), quality 58/100.
  One task (report generator) failed on the XLSX bug above.
* Planning fell back to deterministic angles because of the truncation bug (recorded in its events).

**Runs 2 and 3** (`…-469c`, `…-d2e9`): completed. Their reports exposed the citation scoring, DOCX,
methodology-as-finding and heading problems in the table above.

**Run 4** (`…-b024`, final code): paused from a second process during discovery, resumed and
completed (51/51 tasks). Reports were re-exported after the reference-entry filter was added.
See the README "Acceptance run" section and `examples/sample_reports/`.

## Known limitations

See README → *Known limitations*.
