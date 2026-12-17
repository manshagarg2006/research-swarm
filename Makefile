PY ?= python3.11
VENV ?= .venv
BIN = $(VENV)/bin

.PHONY: install dev test lint bench doctor dashboard docs clean zip

install:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -U pip
	$(BIN)/pip install -e ".[pdf]"

dev:
	$(PY) -m venv $(VENV)
	$(BIN)/pip install -U pip
	$(BIN)/pip install -e ".[dev]"

test:
	$(BIN)/pytest -q

lint:
	$(BIN)/ruff check .

bench:
	$(BIN)/python benchmarks/run_benchmarks.py

doctor:
	$(BIN)/research-swarm doctor

dashboard:
	$(BIN)/research-swarm dashboard

docs:
	$(BIN)/python scripts/gen_docs.py

clean:
	rm -rf .pytest_cache .ruff_cache build dist *.egg-info
	find . -name __pycache__ -type d -prune -exec rm -rf {} +

zip: clean
	$(BIN)/python scripts/make_zip.py
