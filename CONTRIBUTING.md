# Contributing

Thank you for helping. Ground rules for this project:

1. **No paid services.** Do not add a dependency on a paid LLM, search or research API, and never add
   one as a silent fallback. Optional free-tier keys must stay optional.
2. **Never fabricate.** No invented sources, DOIs, page numbers, quotes or activity. If data is
   unavailable, record and report that.
3. **Untrusted input.** Treat everything retrieved (pages, documents, search results, model output)
   as data. Keep SSRF checks, size/type limits, robots.txt handling and prompt-injection defences intact.
4. **Tests run offline.** No network, keys or model weights in tests; use the mocks in
   `tests/fixtures/mock_web.py`.

## Development setup

```bash
python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q          # offline test suite
.venv/bin/ruff check .       # lint
.venv/bin/python benchmarks/run_benchmarks.py
```

## Adding a search provider

1. Subclass `SearchProvider` in `research_swarm/search/<name>.py`; implement `search()` returning
   normalised `SearchResult`s and `configured()` when setup is needed. Use `self._get/_post` so
   status codes map to `rate_limited`/`blocked`/`error`.
2. Register it in `search/search_engine.py` (`PROVIDER_CLASSES`) and `config/search_sources.yaml`
   (access, rate limit, terms).
3. Grant it to agents through `tools` in `config/agents.yaml`.
4. Add a mock response in `tests/fixtures/mock_web.py` and a normalisation test.
5. Run `python scripts/gen_docs.py` to refresh the docs tables.

## Adding an agent

Add a class in `research_swarm/agents/`, export it in `agents/__init__.py`, add an entry to
`config/agents.yaml` (id, number, department, class, waves, tools, instruction) and, if needed,
a dependency in `core/orchestrator.py` (`DEPENDENCIES`). Return results through `result()`.

## Pull requests

Keep changes focused, include tests, update `CHANGELOG.md` and the docs, and make sure
`pytest -q` and `ruff check .` pass. CI runs both on macOS and Linux.
