import json
import os
import threading

from research_swarm.core.checkpoint_manager import CheckpointManager, atomic_write_json
from research_swarm.core.task_manager import Task, TaskManager


def test_atomic_write_never_leaves_partial_file(tmp_path, monkeypatch):
    path = tmp_path / "state.json"
    atomic_write_json(path, {"v": 1})

    def crash(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", crash)
    try:
        atomic_write_json(path, {"v": 2, "big": "x" * 100000})
    except OSError:
        pass
    assert json.loads(path.read_text()) == {"v": 1}, "old checkpoint intact after a failed write"
    assert not [p for p in tmp_path.iterdir() if p.name.startswith(".") or p.suffix == ".tmp"], "temp files cleaned"


def test_checkpoint_sequence_and_history(tmp_path):
    cm = CheckpointManager(tmp_path)
    cm.save({"current_wave": "planning"}, "a")
    st = cm.load()
    cm.save({**st, "current_wave": "discovery"}, "b")
    st2 = cm.load()
    assert st2["checkpoint_seq"] == 2 and st2["current_wave"] == "discovery" and st2["saved_at"]
    assert len((tmp_path / "checkpoints.log").read_text().strip().splitlines()) == 2


def test_checkpoint_sequence_increases_when_same_state_is_saved_repeatedly(tmp_path):
    cm = CheckpointManager(tmp_path)
    state = {"current_wave": "discovery"}
    for _ in range(3):
        cm.save(state, "task done")
    assert cm.load()["checkpoint_seq"] == 3
    seqs = [line.split("\t")[1] for line in (tmp_path / "checkpoints.log").read_text().splitlines()]
    assert seqs == ["1", "2", "3"]


def test_concurrent_checkpoint_writes_stay_valid_json(tmp_path):
    path = tmp_path / "state.json"

    def writer(n):
        for i in range(30):
            atomic_write_json(path, {"writer": n, "i": i, "pad": "y" * 5000})

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert json.loads(path.read_text())["i"] == 29


def test_task_restore_skips_done_and_resets_running(repo):
    repo.create_run("r1", "t", "deep", {})
    tm = TaskManager(repo)
    t1, t2, t3 = Task("r1", "discovery", "a"), Task("r1", "discovery", "b"), Task("r1", "discovery", "c")
    t1.status, t2.status, t3.status = "done", "running", "failed"
    for t in (t1, t2, t3):
        tm.save(t)
    fresh = [Task("r1", "discovery", x) for x in ("a", "b", "c")]
    restored = {t.agent_id: t for t in tm.restore(fresh)}
    assert restored["a"].status == "done"
    assert restored["b"].status == "pending", "a task interrupted mid-run is retried"
    assert restored["c"].status in ("failed", "pending")
    assert tm.reset_failed("r1") >= (1 if restored["c"].status == "failed" else 0)


def test_repository_is_idempotent_for_claims(repo):
    repo.create_run("r1", "t", "deep", {})
    c = {"id": "clm_1", "source_id": "src_1", "text": "AI revenue grew 10% in 2024.", "verification": "unverified"}
    assert repo.upsert_claim("r1", c) is True
    assert repo.upsert_claim("r1", c) is False
    assert len(repo.claims("r1")) == 1


def test_run_control_round_trip(repo):
    repo.create_run("r1", "t", "deep", {})
    repo.set_control("r1", "pause")
    assert repo.get_control("r1") == "pause"
