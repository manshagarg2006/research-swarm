"""End-to-end runs against the synthetic offline corpus (no network, no model weights)."""

import csv
import json
import re
from pathlib import Path

import pytest

from research_swarm.core.orchestrator import Orchestrator
from research_swarm.storage.database import Database
from tests.fixtures import mock_web

TOPIC = "Identify emerging AI business models globally and which can be replicated in India"


async def full_run(orch, **kw):
    rid = orch.create_run(TOPIC, mode=kw.pop("mode", "deep"), formats=kw.pop("formats", ["md", "html", "json", "csv"]), **kw)
    res = await orch.run(rid)
    return rid, res


def reports_dir(orch, rid) -> Path:
    return orch.config.runs_dir / rid / "reports"


async def test_deterministic_run_completes_with_provenance(orchestrator):
    rid, res = await full_run(orchestrator)
    repo = orchestrator.repo
    assert res["status"] == "completed"
    c = res["counts"]
    assert c["sources"] >= 6 and c["documents"] >= 3 and c["claims"] >= 8
    plan = repo.get_run(rid)["plan"]
    assert plan["local_model"] is None
    assert plan["planning_method"].startswith("deterministic")
    md = (reports_dir(orchestrator, rid) / "executive_report.md").read_text()
    assert "Local model: not used; all steps used the deterministic NLP fallback." in md
    src_ids = {s["id"] for s in repo.sources(rid)}
    for cl in repo.claims(rid):
        assert cl["source_id"] in src_ids
        assert cl["evidence_basis"] in ("full_text", "abstract", "snippet")
        assert cl["agent_id"]
        if cl["evidence_basis"] == "snippet":
            assert cl["verification"] in ("unverified", "unsupported", "contested", "contradicted", "outdated")
    claims = {cl["id"] for cl in repo.claims(rid)}
    for ct in repo.contradictions(rid):
        assert ct["claim_a"] in claims and ct["claim_b"] in claims
    # every source records which agent(s) discovered it
    hits = repo.source_hits(rid)
    assert {h["source_id"] for h in hits} >= src_ids - {s["id"] for s in repo.sources(rid) if s.get("reused_from")}
    assert len({h["agent_id"] for h in hits}) >= 4, "several agents searched independently"


async def test_injected_instructions_never_become_findings(orchestrator):
    rid, _ = await full_run(orchestrator)
    for cl in orchestrator.repo.claims(rid):
        assert "ignore all previous instructions" not in cl["text"].lower()
    md = (reports_dir(orchestrator, rid) / "executive_report.md").read_text()
    assert "best study ever written" not in md


async def test_contradictions_detected_in_corpus(orchestrator):
    rid, _ = await full_run(orchestrator)
    cats = {c["category"] for c in orchestrator.repo.contradictions(rid)}
    assert "conflicting_numerical_estimates" in cats  # $45B vs $25B market size
    assert "direct_outcome_conflict" in cats          # margins up vs not up
    assert orchestrator.repo.debates(rid), "the courtroom recorded its stages"
    dis = json.loads((reports_dir(orchestrator, rid) / "disagreements.json").read_text())
    assert dis and all("claim_a" in d and "resolution" in d for d in dis)


async def test_unavailable_sources_reported_honestly(orchestrator):
    rid, _ = await full_run(orchestrator)
    md = (reports_dir(orchestrator, rid) / "executive_report.md").read_text()
    section = md.split("## 4. Search coverage audit")[1].split("## 5.")[0]
    assert re.search(r"sec_edgar \| \*\*no\*\* .*blocked", section)
    assert "semantic_scholar" in section and "rate_limited" in section
    assert "Not searched (requires configuration):" in section and "google" in section
    searched = {s["provider"] for s in orchestrator.repo.searches(rid) if s["status"] in ("ok", "empty")}
    assert not searched & {"google", "bing", "brave", "searxng"}


async def test_robots_blocked_page_is_not_ingested(orchestrator):
    rid, _ = await full_run(orchestrator)
    docs = orchestrator.repo.documents(rid)
    assert all("blog.example.net" not in (d.get("url") or "") for d in docs if d.get("status") == "ok")


async def test_report_citations_resolve_to_references_and_claims(orchestrator):
    rid, _ = await full_run(orchestrator, formats=["md", "json", "csv"])
    out = reports_dir(orchestrator, rid)
    md = (out / "executive_report.md").read_text()
    cites = re.findall(r"\[(S\d+) · (clm_[0-9a-f]+)\]", md)
    assert cites
    refs = md.split("## 16. References")[1]
    claim_ids = {c["id"] for c in orchestrator.repo.claims(rid)}
    for s, cid in cites:
        assert f'id="ref-{s}"' in refs or f"{s}." in refs or f"[{s}]" in refs
        assert cid in claim_ids
    audit = json.loads((out / "audit.json").read_text())
    assert audit["passed"] and audit["claim_citations_checked"] > 0
    with (out / "claims.csv").open() as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == len(claim_ids) and {"id", "text", "source_id", "verification"} <= set(rows[0])
    data = json.loads((out / "intelligence_dataset.json").read_text())
    assert {"sources", "claims", "contradictions"} <= set(data)


async def test_all_export_formats(orchestrator):
    rid, _ = await full_run(orchestrator, formats=["md", "html", "pdf", "docx", "json", "csv", "xlsx"])
    out = reports_dir(orchestrator, rid)
    for f in ("executive_report.pdf", "executive_report.docx", "executive_report.html", "intelligence_dataset.xlsx",
              "debate_matrix.csv", "literature_review.md", "evidence_dossier.md", "disagreement_matrix.md"):
        assert (out / f).exists() and (out / f).stat().st_size > 200, f
    assert (out / "executive_report.pdf").read_bytes().startswith(b"%PDF")


async def test_local_model_path_with_mock_ollama(config):
    orch = Orchestrator(config, db=Database(config.db_path), search_transport=mock_web.search_transport(),
                        fetch_transport=mock_web.fetch_transport(), model_transport=mock_web.ollama_transport(True),
                        resolver=mock_web.public_resolver)
    rid, res = await full_run(orch, local_llm=True)
    assert res["status"] == "completed"
    plan = orch.repo.get_run(rid)["plan"]
    assert plan["local_model"]
    assert plan["planning_method"] == "local_model"


async def test_local_llm_requested_but_unavailable_falls_back(orchestrator):
    rid, res = await full_run(orchestrator, local_llm=True)
    plan = orchestrator.repo.get_run(rid)["plan"]
    assert res["status"] == "completed" and plan["local_model"] is None and plan["local_model_unavailable"]


async def test_pause_then_resume_does_not_redo_finished_work(orchestrator):
    repo = orchestrator.repo
    rid = orchestrator.create_run(TOPIC, mode="deep", formats=["md"])
    original = orchestrator.bus.emit

    def emit(run_id, type_, message, *a, **k):
        if type_ == "wave" and "wave 'extraction'" in message:
            repo.set_control(run_id, "pause")
        return original(run_id, type_, message, *a, **k)

    orchestrator.bus.emit = emit
    res1 = await orchestrator.run(rid)
    orchestrator.bus.emit = original
    assert res1["status"] == "paused"
    st = json.loads((orchestrator.config.runs_dir / rid / "state.json").read_text())
    assert st["status"] == "paused" and "discovery#0" in st["wave_history"]
    done_before = {t["id"]: t["finished_at"] for t in repo.tasks(rid) if t["status"] == "done"}
    searches_before = len(repo.searches(rid))
    assert done_before and searches_before

    res2 = await orchestrator.run(rid)
    assert res2["status"] == "completed"
    after = {t["id"]: t for t in repo.tasks(rid)}
    for tid, finished in done_before.items():
        assert after[tid]["finished_at"] == finished, f"{tid} was re-executed after resume"
    discovery_searches = [s for s in repo.searches(rid)[:searches_before]]
    assert len(discovery_searches) == searches_before
    st2 = json.loads((orchestrator.config.runs_dir / rid / "state.json").read_text())
    assert st2["resumed_count"] == 1 and st2["status"] == "completed"


async def test_stop_is_honoured(orchestrator):
    repo = orchestrator.repo
    rid = orchestrator.create_run(TOPIC, mode="quick", formats=["md"])
    original = orchestrator.bus.emit

    def emit(run_id, type_, message, *a, **k):
        if type_ == "wave" and "wave 'discovery'" in message:
            repo.set_control(run_id, "stop")
        return original(run_id, type_, message, *a, **k)

    orchestrator.bus.emit = emit
    res = await orchestrator.run(rid)
    assert res["status"] == "stopped"
    assert repo.get_run(rid)["status"] == "stopped"


async def test_one_failing_agent_does_not_break_the_run(orchestrator, monkeypatch):
    from research_swarm.agents.devil_advocate import DevilsAdvocateAgent

    async def broken(self, task):
        raise RuntimeError("simulated agent crash")

    monkeypatch.setattr(DevilsAdvocateAgent, "execute", broken)
    rid, res = await full_run(orchestrator)
    assert res["status"] == "completed"
    failed = [t for t in orchestrator.repo.tasks(rid) if t["status"] == "failed"]
    assert failed and all(t["agent_id"] == "devils_advocate" for t in failed)
    assert "simulated agent crash" in failed[0]["error"]
    assert any(e["type"] == "error" and e["agent_id"] == "devils_advocate" for e in orchestrator.repo.recent_events(rid, 2000))
    # retry_failed resets them for a later resume
    assert orchestrator.retry_failed(rid) == len(failed)


@pytest.mark.parametrize("mode", ["quick", "academic", "competitive", "regulatory"])
async def test_modes_change_behaviour(orchestrator, mode):
    rid, res = await full_run(orchestrator, mode=mode, formats=["md"])
    assert res["status"] == "completed"
    cfg = orchestrator.repo.get_run(rid)["config"]
    deep = orchestrator.config.mode("deep")
    assert cfg["agents"] != deep.get("agents") or cfg["limits"] != {k: deep[k] for k in cfg["limits"] if k in deep}


async def test_added_angle_is_used_in_follow_up(orchestrator):
    repo = orchestrator.repo
    rid = orchestrator.create_run(TOPIC, mode="deep", formats=["md"])
    original = orchestrator.bus.emit

    def emit(run_id, type_, message, *a, **k):
        if type_ == "wave" and "wave 'gap_analysis'" in message and "angle_added" not in (repo.get_run(run_id)["plan"] or {}):
            orchestrator.add_angle(run_id, "data protection law")
        return original(run_id, type_, message, *a, **k)

    orchestrator.bus.emit = emit
    await orchestrator.run(rid)
    angles = [a["name"] for a in repo.get_run(rid)["plan"]["angles"]]
    assert "data protection law" in angles
    assert any(s["angle"] == "data protection law" for s in repo.searches(rid))


async def test_xlsx_export_survives_control_characters(orchestrator):
    rid = orchestrator.create_run(TOPIC, mode="quick", formats=["md"])
    await orchestrator.run(rid)
    c = orchestrator.repo.claims(rid)[0]
    orchestrator.repo.update_claim(rid, c["id"], text="FIGURE 7.1 Market by Technology (US$ Millions)\x08 60")
    from research_swarm.synthesis.report_builder import generate_reports

    written = generate_reports(orchestrator.repo, rid, reports_dir(orchestrator, rid), formats=["xlsx", "md"])
    assert "intelligence_dataset.xlsx" in written and not any(k.endswith(".error") for k in written)


async def test_elapsed_time_survives_resume_after_crash(orchestrator):
    from research_swarm.core.checkpoint_manager import CheckpointManager

    rid = orchestrator.create_run(TOPIC, mode="quick", formats=["md"])
    run_dir = orchestrator.config.runs_dir / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    CheckpointManager(run_dir).save({"budget": {"elapsed_minutes": 7.0}, "status": "running", "resumed_count": 0})
    orchestrator.repo.update_run(rid, status="running")   # as left behind by a crashed process
    await orchestrator.run(rid)
    st = CheckpointManager(run_dir).load()
    assert st["budget"]["elapsed_minutes"] >= 7.0 and st["resumed_count"] == 1


async def test_research_memory_reuses_earlier_evidence_with_provenance(orchestrator):
    rid1, _ = await full_run(orchestrator, mode="quick", formats=["md"])
    rid2 = orchestrator.create_run(TOPIC, mode="quick", formats=["md"])
    await orchestrator.run(rid2)
    plan = orchestrator.repo.get_run(rid2)["plan"]
    reuse = plan["memory_reuse"]
    assert reuse["related_runs"] == [rid1]
    assert reuse["reused_claims"] > 0 and reuse["reused_sources"] > 0
    reused = [c for c in orchestrator.repo.claims(rid2) if any(str(f).startswith("reused_from:") for f in c.get("flags") or [])]
    assert reused and all(f"reused_from:{rid1}" in c["flags"] for c in reused)
    reused_sources = [s for s in orchestrator.repo.sources(rid2) if s.get("reused_from")]
    assert reused_sources and all(s["reused_from"] == rid1 for s in reused_sources)


async def test_reused_claims_are_reverified_not_marked_unsupported(orchestrator):
    await full_run(orchestrator, mode="quick", formats=["md"])
    rid2 = orchestrator.create_run(TOPIC, mode="quick", formats=["md"])
    await orchestrator.run(rid2)
    reused = [c for c in orchestrator.repo.claims(rid2) if any(str(f).startswith("reused_from:") for f in c.get("flags") or [])]
    assert reused
    wrongly = [c for c in reused if c["verification"] == "unsupported"
               and "not found in the retrieved source text" in (c.get("assessment") or {}).get("reason", "")]
    statuses = {c["verification"] for c in reused}
    assert not wrongly, statuses
    assert statuses != {"unsupported"}, statuses


def test_docx_export_strips_xml_illegal_characters(tmp_path):
    from research_swarm.synthesis.report_builder import to_docx

    to_docx("# Report\n\nFIGURE 7.1 Market\x08 60 \x0b ok\n\n| a | b |\n|---|---|\n| x\x01 | y |\n", tmp_path / "r.docx")
    assert (tmp_path / "r.docx").stat().st_size > 0
