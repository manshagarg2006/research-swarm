"""Disagreement matrix rows (Output D) and disagreements.json payload."""

from __future__ import annotations

from typing import Any

from ..intelligence.contradiction_detector import CATEGORIES

COLUMNS = ["id", "category", "severity", "genuine", "similarity", "claim_a_id", "claim_a", "source_a", "url_a", "method_a",
           "date_a", "context_a", "claim_b_id", "claim_b", "source_b", "url_b", "method_b", "date_b", "context_b",
           "resolution", "followup"]


def matrix_rows(contradictions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for ct in contradictions:
        sides = (ct.get("debate") or {}).get("sides") or {}
        A, B = sides.get("A", {}), sides.get("B", {})

        def ctx(s: dict[str, Any]) -> str:
            return "; ".join(f"{k}={s.get(k)}" for k in ("geography", "population", "sample_size") if s.get(k)) or ""

        rows.append({
            "id": ct["id"], "category": CATEGORIES.get(ct["category"], ct["category"]), "severity": ct["severity"],
            "genuine": ct.get("genuine"), "similarity": ct.get("similarity"),
            "claim_a_id": ct["claim_a"], "claim_a": A.get("text"), "source_a": A.get("title"), "url_a": A.get("url"),
            "method_a": A.get("methodology"), "date_a": A.get("published"), "context_a": ctx(A),
            "claim_b_id": ct["claim_b"], "claim_b": B.get("text"), "source_b": B.get("title"), "url_b": B.get("url"),
            "method_b": B.get("methodology"), "date_b": B.get("published"), "context_b": ctx(B),
            "resolution": ct.get("resolution"), "followup": ct.get("followup"),
        })
    return rows
