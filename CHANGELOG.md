# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/),
and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-16

First public release.

### Added
- 36 configured agents in six departments, plus dynamic specialist agents created from coverage gaps.
- 11-wave orchestration (planning to synthesis) with follow-up rounds, dependencies, retries,
  timeouts, budgets, and pause/stop/resume from any process. Atomic checkpoints.
- 18 free search providers (web, academic, reference, news, government) with honest per-provider
  status reporting; optional SearXNG for general web search.
- Safe fetcher (SSRF checks on every redirect, robots.txt, size/MIME limits) and parsers for PDF,
  DOCX, DOC, XLSX, CSV, PPTX, HTML, TXT, MD, JSON and XML with page/section provenance. PDFs are
  parsed in an isolated process.
- Atomic claim extraction, 8 verification statuses, 8 contradiction categories with a 12-step debate
  protocol, 8-stage courtroom review, knowledge graph, research memory with freshness checks, and a
  transparent quality score.
- Reports (executive, literature review, evidence dossier, disagreement matrix, datasets) in
  MD/HTML/PDF/DOCX/CSV/JSON/XLSX with a citation audit.
- FastAPI + WebSocket dashboard showing only recorded events.
- Optional Ollama gateway with deterministic fallbacks for every model-assisted step.
- CLI: `research`, `resume`, `status`, `runs`, `export`, `dashboard`, `pause`, `stop`, `doctor`,
  `models`, `memory`.
- Offline test suite (183 tests), labelled benchmarks, GitHub Actions for macOS and Linux.

### Fixed before release (found by validation; see DEVELOPMENT_PROGRESS.md)
- MuPDF segmentation fault on an untrusted PDF crashed the run → isolated PDF worker.
- Papers reached via `doi.org` were treated as one source → independence by DOI/record/site.
- Research memory never reused evidence (key collision in the vector store).
- Local-model planning silently fell back after output truncation.
- XLSX/DOCX export failed on control characters and took down the other report formats with it.
- Sources' descriptions of their own methods were presented as key findings.
- Un-checkable in-text citations were scored as citation failures.
