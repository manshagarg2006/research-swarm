"""Module entry point: ``python -m research_swarm.main`` (same as the ``research-swarm`` CLI)."""

from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
