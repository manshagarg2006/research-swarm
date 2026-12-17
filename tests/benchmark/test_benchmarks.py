"""Regression floors for the measured benchmarks in benchmarks/run_benchmarks.py.

Floors sit below the measured values recorded in benchmarks/results/latest.json so
that a real regression fails CI; they are not accuracy claims.
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("run_benchmarks", ROOT / "benchmarks" / "run_benchmarks.py")
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)


def test_polarity_accuracy_floor():
    assert rb.bench_polarity()["accuracy"] >= 0.85


def test_claim_detection_floor():
    r = rb.bench_claims()
    assert r["precision"] >= 0.9 and r["f1"] >= 0.85


def test_contradiction_detection_floor():
    r = rb.bench_contradictions()
    assert r["precision"] >= 0.9 and r["recall"] >= 0.8


def test_offline_pipeline_benchmark():
    r = rb.bench_pipeline()
    assert r["status"] == "completed" and r["counts"]["claims"] >= 8
