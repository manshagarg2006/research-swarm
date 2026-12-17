"""Shared fixtures. Tests never touch the network, API keys or model weights."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research_swarm.config import load_config  # noqa: E402
from research_swarm.storage.database import Database  # noqa: E402
from research_swarm.storage.repositories import Repository  # noqa: E402
from tests.fixtures import mock_web  # noqa: E402


@pytest.fixture(autouse=True)
def _no_paid_keys(monkeypatch):
    for k in list(os.environ):
        if k.endswith("_API_KEY") or k.startswith(("GOOGLE_CSE", "RS_")):
            monkeypatch.delenv(k, raising=False)


@pytest.fixture
def config(tmp_path):
    cfg = load_config(home=tmp_path)
    cfg.settings.setdefault("ollama", {})["base_url"] = "http://127.0.0.1:9"
    cfg.settings.setdefault("search", {})["rate_limit_multiplier"] = 10000.0
    return cfg


@pytest.fixture
def repo():
    return Repository(Database(":memory:"))


@pytest.fixture
def orchestrator(config):
    from research_swarm.core.orchestrator import Orchestrator

    return Orchestrator(config, db=Database(config.db_path), search_transport=mock_web.search_transport(),
                        fetch_transport=mock_web.fetch_transport(), model_transport=mock_web.ollama_transport(False),
                        resolver=mock_web.public_resolver)
