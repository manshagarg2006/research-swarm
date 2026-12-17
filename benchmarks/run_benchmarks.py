"""Measured benchmarks for the deterministic NLP engine and an offline end-to-end run.

Usage:  python benchmarks/run_benchmarks.py [--out benchmarks/results/latest.json]

The labelled sets in benchmarks/data are small (tens of items), hand-written for
this domain, and are a regression check, not a claim of general accuracy.
All numbers printed here are measured on this machine at run time.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from research_swarm.intelligence import nlp  # noqa: E402
from research_swarm.intelligence.claim_extractor import (  # noqa: E402
    build_claim,
    factual_score,
    is_candidate,
    topic_vocabulary,
)
from research_swarm.intelligence.contradiction_detector import detect_contradictions  # noqa: E402

DATA = ROOT / "benchmarks" / "data"


def load(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3), "tp": tp, "fp": fp, "fn": fn}


def bench_polarity() -> dict:
    rows = load("polarity.jsonl")
    errors = []
    correct = 0
    for r in rows:
        got = nlp.polarity(r["text"])[0]
        if got == r["label"]:
            correct += 1
        else:
            errors.append({"text": r["text"], "expected": r["label"], "got": got})
    return {"n": len(rows), "accuracy": round(correct / len(rows), 3), "errors": errors}


def bench_claims() -> dict:
    rows = load("claims.jsonl")
    terms = topic_vocabulary("AI business models economics India pricing adoption", "economics")
    tp = fp = fn = 0
    errors = []
    for r in rows:
        pred = is_candidate(r["text"]) and factual_score(r["text"], terms) >= 0.15
        if pred and r["is_claim"]:
            tp += 1
        elif pred:
            fp += 1
            errors.append({"text": r["text"], "expected": False})
        elif r["is_claim"]:
            fn += 1
            errors.append({"text": r["text"], "expected": True})
    return {"n": len(rows), **prf(tp, fp, fn), "errors": errors}


def bench_contradictions() -> dict:
    rows = load("contradictions.jsonl")
    terms = {"ai", "pricing", "margins", "revenue", "costs"}
    tp = fp = fn = 0
    errors = []
    for i, r in enumerate(rows):
        a = build_claim(r["a"], source={"id": f"a{i}", "url": f"https://a{i}.org", "domain": f"a{i}.org", "year": 2024},
                        passage=None, basis="full_text", agent_id="b", angle="x", topic_terms=terms)
        b = build_claim(r["b"], source={"id": f"b{i}", "url": f"https://b{i}.org", "domain": f"b{i}.org", "year": 2024},
                        passage=None, basis="full_text", agent_id="b", angle="x", topic_terms=terms)
        found = detect_contradictions([a, b], source_domains={f"a{i}": f"a{i}.org", f"b{i}": f"b{i}.org"})
        pred = any(c["genuine"] in ("genuine", "possible") for c in found)
        if pred and r["contradiction"]:
            tp += 1
        elif pred:
            fp += 1
            errors.append({"a": r["a"], "b": r["b"], "expected": False, "category": found[0]["category"]})
        elif r["contradiction"]:
            fn += 1
            errors.append({"a": r["a"], "b": r["b"], "expected": True})
    return {"n": len(rows), **prf(tp, fp, fn), "errors": errors}


def bench_pipeline() -> dict:
    from research_swarm.config import load_config
    from research_swarm.core.orchestrator import Orchestrator
    from research_swarm.storage.database import Database
    from research_swarm.utils.logging import setup_logging
    from tests.fixtures import mock_web

    setup_logging("ERROR")
    tmp = Path(tempfile.mkdtemp(prefix="rs-bench-"))
    cfg = load_config(home=tmp)
    cfg.settings["search"]["rate_limit_multiplier"] = 10000.0
    cfg.settings["ollama"]["base_url"] = "http://127.0.0.1:9"
    orch = Orchestrator(cfg, db=Database(cfg.db_path), search_transport=mock_web.search_transport(),
                        fetch_transport=mock_web.fetch_transport(), resolver=mock_web.public_resolver)
    rid = orch.create_run("Identify emerging AI business models globally and which can be replicated in India",
                          mode="deep", formats=["md", "html", "json", "csv"])
    t = time.perf_counter()
    res = asyncio.run(orch.run(rid))
    return {"corpus": "synthetic offline fixture (tests/fixtures/mock_web.py), deterministic mode",
            "seconds": round(time.perf_counter() - t, 2), "status": res["status"], "counts": res["counts"]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "benchmarks" / "results" / "latest.json"))
    a = ap.parse_args()
    t0 = time.perf_counter()
    out = {"measured_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "machine": platform.platform(), "python": platform.python_version(),
           "polarity": bench_polarity(), "claim_detection": bench_claims(), "contradiction_detection": bench_contradictions(),
           "offline_pipeline": bench_pipeline()}
    out["total_seconds"] = round(time.perf_counter() - t0, 2)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=2))
    print(f"polarity accuracy        {out['polarity']['accuracy']:.3f}  (n={out['polarity']['n']})")
    for k in ("claim_detection", "contradiction_detection"):
        r = out[k]
        print(f"{k:<24} P={r['precision']:.3f} R={r['recall']:.3f} F1={r['f1']:.3f}  (n={r['n']})")
    p = out["offline_pipeline"]
    print(f"offline pipeline         {p['status']} in {p['seconds']}s: {p['counts']}")
    print(f"written to {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
