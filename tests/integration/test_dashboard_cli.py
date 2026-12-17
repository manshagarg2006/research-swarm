"""Dashboard API and CLI, against runs made from the offline corpus."""

import importlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from research_swarm import config as config_mod

ROOT = Path(__file__).resolve().parents[2]
TOPIC = "Identify emerging AI business models globally and which can be replicated in India"


@pytest.fixture
def dashboard(config, orchestrator, monkeypatch):
    monkeypatch.setenv("RS_HOME", str(config.home))
    original = config_mod.get_config
    original.cache_clear()
    monkeypatch.setattr(config_mod, "get_config", lambda: config)
    import research_swarm.dashboard.backend.app as app_mod

    app_mod = importlib.reload(app_mod)
    app_mod.get_config = lambda: config
    app_mod.ORCH = orchestrator
    with TestClient(app_mod.app) as client:
        yield client, orchestrator
    original.cache_clear()


async def _completed_run(orch):
    rid = orch.create_run(TOPIC, mode="quick", formats=["md", "json"])
    await orch.run(rid)
    return rid


async def test_dashboard_reads_real_run_data(dashboard):
    client, orch = dashboard
    rid = await _completed_run(orch)
    runs = client.get("/api/runs").json()
    assert runs[0]["id"] == rid and runs[0]["status"] == "completed"
    d = client.get(f"/api/runs/{rid}").json()
    assert d["counts"]["claims"] == len(orch.repo.claims(rid))
    logged = {}
    for srch in orch.repo.searches(rid):
        logged.setdefault(srch["provider"], {}).setdefault(srch["status"], 0)
        logged[srch["provider"]][srch["status"]] += 1
    assert d["providers"] == logged, "per-provider status comes straight from the search log"
    assert len(client.get(f"/api/runs/{rid}/agents").json()) == len(orch.repo.agent_states(rid))
    ev = client.get(f"/api/runs/{rid}/events?limit=1000").json()
    db_ids = [e["id"] for e in orch.repo.recent_events(rid, 1000)]
    assert [e["id"] for e in ev] == db_ids, "the activity feed is exactly the recorded events"
    g = client.get(f"/api/runs/{rid}/graph").json()
    assert g["nodes"] and all({"source", "target", "type"} <= set(e) for e in g["edges"])
    reps = client.get(f"/api/runs/{rid}/reports").json()
    name = next(r["name"] for r in reps if r["name"] == "executive_report.md")
    r = client.get(f"/api/runs/{rid}/reports/{name}")
    assert r.status_code == 200 and b"## 1. Executive summary" in r.content
    with client.websocket_connect(f"/ws/runs/{rid}") as ws:
        snap = ws.receive_json()
        assert snap["type"] == "snapshot" and snap["counts"]["claims"] == d["counts"]["claims"]


async def test_report_download_rejects_path_traversal(dashboard):
    client, orch = dashboard
    rid = await _completed_run(orch)
    for bad in ("..%2F..%2Fdata%2Fresearch_swarm.db", "..%2Fstate.json", "%2Fetc%2Fpasswd"):
        assert client.get(f"/api/runs/{rid}/reports/{bad}").status_code == 404


def test_dashboard_controls_and_validation(dashboard):
    client, orch = dashboard
    assert client.post("/api/runs", json={"topic": "x"}).status_code == 422
    assert client.post("/api/runs", json={"topic": "valid topic", "mode": "nonexistent"}).status_code == 400
    rid = orch.create_run(TOPIC, mode="quick")
    assert client.post(f"/api/runs/{rid}/pause").json() == {"ok": True}
    assert orch.repo.get_control(rid) == "pause"
    assert client.post(f"/api/runs/{rid}/angles", json={"angle": "pricing in India"}).status_code == 200
    assert client.post(f"/api/runs/{rid}/explode").status_code == 404
    assert client.get("/api/runs/does-not-exist").status_code == 404
    assert client.get("/").status_code == 200 and b"Research Swarm" in client.get("/").content


def cli(*args, home):
    env = {"RS_HOME": str(home), "PATH": "/usr/bin:/bin", "HOME": str(home), "RS_OLLAMA__BASE_URL": "http://127.0.0.1:9"}
    return subprocess.run([sys.executable, "-m", "research_swarm", *args], capture_output=True, text=True, env=env,
                          cwd=ROOT, timeout=120)


async def test_cli_status_runs_export_memory(orchestrator, config):
    rid = await _completed_run(orchestrator)
    out = cli("runs", home=config.home)
    assert out.returncode == 0 and rid in out.stdout
    st = cli("status", rid, "--json", home=config.home)
    assert st.returncode == 0 and json.loads(st.stdout)["run"]["status"] == "completed"
    ex = cli("export", rid, "--format", "csv,json", home=config.home)
    assert ex.returncode == 0 and (config.runs_dir / rid / "reports" / "claims.csv").exists()
    mem = cli("memory", "margins", home=config.home)
    assert mem.returncode == 0
    bad = cli("status", "no-such-run", home=config.home)
    assert bad.returncode != 0


def test_cli_help_and_doctor_offline(config):
    h = cli("--help", home=config.home)
    assert h.returncode == 0 and all(c in h.stdout for c in ("research", "resume", "status", "export", "dashboard", "doctor"))
    d = cli("doctor", home=config.home)
    assert d.returncode == 0, d.stderr
    assert "ollama" in d.stdout.lower()
    assert "api key" not in d.stdout.lower() or "optional" in d.stdout.lower()


def test_cli_model_pull_asks_before_downloading(config):
    out = subprocess.run([sys.executable, "-m", "research_swarm", "models", "pull", "qwen2.5:7b"], input="n\n",
                         capture_output=True, text=True, cwd=ROOT, timeout=60,
                         env={"RS_HOME": str(config.home), "PATH": "/usr/bin:/bin", "HOME": str(config.home),
                              "RS_OLLAMA__BASE_URL": "http://127.0.0.1:9"})
    assert "download" in (out.stdout + out.stderr).lower()
    assert "pulling" not in out.stdout.lower()
