"""Contradiction detection between claims from independent sources.

Candidate pairs: TF-IDF cosine similarity above a threshold, from different
sources (and different domains when ``require_independent``), sharing at least
two content terms. A pair is reported only if a concrete conflict signal is
present (opposite polarity, negation asymmetry, diverging numbers for the same
unit, opposing causal explanations or definitions). Context differences
(geography, period, study design) re-classify a conflict as contextual instead
of creating one. Similar claims without a conflict signal are *not* reported:
the detector never manufactures disagreement.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..utils.canonicalization import stable_id
from . import nlp

CATEGORIES = {
    "direct_outcome_conflict": "Direct outcome conflict",
    "methodological_divergence": "Methodological divergence",
    "scope_or_context_split": "Scope or context split",
    "temporal_shift": "Temporal shift",
    "conflicting_definitions": "Conflicting definitions",
    "conflicting_numerical_estimates": "Conflicting numerical estimates",
    "different_causal_explanations": "Different causal explanations",
    "conflicting_expert_interpretations": "Conflicting expert interpretations",
}


def _metric_context(claim_text: str, raw: str) -> set[str]:
    idx = claim_text.find(raw)
    window = claim_text[max(0, idx - 60): idx + len(raw) + 40] if idx >= 0 else claim_text
    return set(nlp.content_terms(window))


def numeric_conflict(a: dict[str, Any], b: dict[str, Any], tolerance: float = 0.25) -> dict[str, Any] | None:
    """Same-unit metrics with overlapping context whose values differ by more than ``tolerance``."""
    for ma in a.get("metrics") or []:
        for mb in b.get("metrics") or []:
            if ma.get("kind") != mb.get("kind") or ma.get("unit") != mb.get("unit") or ma["kind"] == "number":
                continue
            ctx = _metric_context(a["text"], ma["raw"]) & _metric_context(b["text"], mb["raw"])
            if len(ctx) < 2:
                continue
            va, vb = ma["normalized"], mb["normalized"]
            hi = max(abs(va), abs(vb))
            if hi == 0:
                continue
            rel = abs(va - vb) / hi
            if rel > tolerance:
                return {"a": ma["raw"], "b": mb["raw"], "relative_difference": round(rel, 3), "shared_context": sorted(ctx)[:8]}
    return None


def _negation_asymmetry(a: str, b: str) -> bool:
    return nlp.has_negation(a) != nlp.has_negation(b) and bool(nlp.NULL_RESULT.search(a) or nlp.NULL_RESULT.search(b)
                                                              or re.search(r"\b(not|no|never)\b", a + " " + b, re.I))


def classify_pair(a: dict[str, Any], b: dict[str, Any], sim: float) -> dict[str, Any] | None:
    pa, pb = a.get("polarity"), b.get("polarity")
    signals: list[str] = []
    opposite = {pa, pb} == {"supportive", "critical"}
    if opposite:
        signals.append("opposite_polarity")
    same_direction = pa == pb and pa in ("supportive", "critical")
    if _negation_asymmetry(a["text"], b["text"]) and sim >= 0.3 and not same_direction:
        signals.append("negation_asymmetry")
    num = numeric_conflict(a, b)
    if num:
        signals.append("numeric_divergence")
    ca, cb = set(nlp.causal_explanations(a["text"])), set(nlp.causal_explanations(b["text"]))
    causal = bool(ca and cb and not (ca & cb))
    if causal:
        signals.append("different_causes")
    definitional = bool(nlp.DEFINITION_RE.search(a["text"]) and nlp.DEFINITION_RE.search(b["text"]))
    if definitional:
        signals.append("competing_definitions")
    if not signals:
        return None
    geo_a, geo_b = set(filter(None, (a.get("geography") or "").split(", "))), set(filter(None, (b.get("geography") or "").split(", ")))
    geo_diff = bool(geo_a and geo_b and not (geo_a & geo_b))
    ya, yb = nlp.years(a.get("time_period") or ""), nlp.years(b.get("time_period") or "")
    yr_diff = bool(ya and yb and abs(max(ya) - max(yb)) >= 3)
    pub_a, pub_b = a.get("_year"), b.get("_year")
    if not yr_diff and pub_a and pub_b and abs(pub_a - pub_b) >= 4 and opposite:
        yr_diff = True
    design_diff = bool(a.get("study_design") and b.get("study_design") and a["study_design"] != b["study_design"])
    hedged_both = a.get("hedged") and b.get("hedged")

    if num:
        category = "conflicting_numerical_estimates"
    elif definitional:
        category = "conflicting_definitions"
    elif causal and not opposite:
        category = "different_causal_explanations"
    elif geo_diff:
        category = "scope_or_context_split"
    elif yr_diff:
        category = "temporal_shift"
    elif design_diff:
        category = "methodological_divergence"
    elif hedged_both:
        category = "conflicting_expert_interpretations"
    else:
        category = "direct_outcome_conflict"
    contextual = geo_diff or yr_diff or design_diff
    strong_signal = num or definitional or (opposite and ("negation_asymmetry" in signals or sim >= 0.35))
    genuine = "contextual" if contextual else ("genuine" if strong_signal and sim >= 0.25 else "unclear")
    basis_rank = {"full_text": 2, "abstract": 1, "snippet": 0}
    access = min(basis_rank.get(a.get("evidence_basis"), 0), basis_rank.get(b.get("evidence_basis"), 0))
    strength = len(signals) + (1 if sim >= 0.5 else 0) + access
    severity = "high" if strength >= 4 and genuine == "genuine" else "medium" if strength >= 2 else "low"
    return {"category": category, "signals": signals, "numeric": num, "genuine": genuine, "severity": severity,
            "context": {"geography_differs": geo_diff, "period_differs": yr_diff, "design_differs": design_diff,
                        "geo_a": sorted(geo_a), "geo_b": sorted(geo_b)}}


def detect_contradictions(claims: list[dict[str, Any]], *, source_domains: dict[str, str] | None = None,
                          source_years: dict[str, int] | None = None, threshold: float = 0.3,
                          require_independent: bool = True, max_pairs: int = 200) -> list[dict[str, Any]]:
    claims = [c for c in claims if c.get("text")]
    if len(claims) < 2:
        return []
    source_domains = source_domains or {}
    source_years = source_years or {}
    for c in claims:
        c["_year"] = source_years.get(c["source_id"])
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True, min_df=1)
    m = vec.fit_transform([c["text"] for c in claims])
    sims = cosine_similarity(m)
    np.fill_diagonal(sims, 0)
    idx_a, idx_b = np.where(np.triu(sims) >= threshold)
    order = np.argsort(-sims[idx_a, idx_b])
    out: list[dict[str, Any]] = []
    for k in order:
        i, j = int(idx_a[k]), int(idx_b[k])
        a, b = claims[i], claims[j]
        if a["source_id"] == b["source_id"]:
            continue
        if require_independent and source_domains.get(a["source_id"]) and \
                source_domains.get(a["source_id"]) == source_domains.get(b["source_id"]):
            continue
        shared = set(nlp.content_terms(a["text"])) & set(nlp.content_terms(b["text"]))
        if len(shared) < 2:
            continue
        cls = classify_pair(a, b, float(sims[i, j]))
        if not cls:
            continue
        pair = sorted([a["id"], b["id"]])
        out.append({"id": stable_id(*pair, prefix="ctr_"), "claim_a": pair[0], "claim_b": pair[1],
                    "similarity": round(float(sims[i, j]), 3), "shared_terms": sorted(shared)[:12], **cls})
        if len(out) >= max_pairs:
            break
    for c in claims:
        c.pop("_year", None)
    return out
