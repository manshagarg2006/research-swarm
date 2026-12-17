"""Claim verification against retrieved source text and independent sources.

Status rules (applied in order; documented in docs/AGENTS.md):

* ``unsupported``   - the claim text cannot be found in the retrieved text it
                      was attributed to (grounding failure).
* ``outdated``      - a forecast whose horizon has passed, or reused evidence
                      that failed the freshness check.
* ``contradicted``  - a genuine conflict with a claim from a source of equal or
                      higher reliability and no independent corroboration.
* ``contested``     - genuine conflicts exist *and* independent corroboration
                      exists.
* ``verified``      - grounded in full text of a primary source and corroborated
                      by >=2 independent origins (see independence_key).
* ``strongly_supported`` - grounded (full text/abstract) and corroborated by >=1
                      independent source with reliability >= 0.6, or grounded in
                      a high-reliability primary full text.
* ``partially_supported`` - grounded in full text/abstract but single-source or
                      only weakly corroborated.
* ``unverified``    - only a search snippet was available, or nothing else
                      applies.

Agreement between agents is never counted: corroboration requires distinct
independent origins (DOI per paper; site domain for web pages).
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from ..utils.canonicalization import independence_key, origin_label
from . import nlp
from .temporal_analyzer import claim_temporal_status


def grounded(claim: dict[str, Any], passages_text: str) -> bool:
    if not passages_text:
        return False
    norm = lambda s: re.sub(r"\W+", " ", s.lower()).strip()  # noqa: E731
    body = norm(passages_text)
    text = norm(claim["text"])
    if text in body:
        return True
    # table-derived claims are prefixed with the section name
    tail = norm(claim["text"].split(": ", 1)[-1])
    if tail and tail in body:
        return True
    row = norm(claim["text"].split(" = ", 1)[-1]) if " = " in claim["text"] else ""
    if row and row in body:
        return True
    words = text.split()
    if len(words) >= 8:
        chunks = [" ".join(words[i:i + 6]) for i in range(0, len(words) - 5, 3)]
        return sum(1 for c in chunks if c in body) / max(1, len(chunks)) >= 0.7
    return False


def corroboration_matrix(claims: list[dict[str, Any]], threshold: float = 0.33) -> dict[str, list[tuple[str, float]]]:
    if len(claims) < 2:
        return {}
    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), sublinear_tf=True)
    m = vec.fit_transform([c["text"] for c in claims])
    sims = cosine_similarity(m)
    np.fill_diagonal(sims, 0)
    out: dict[str, list[tuple[str, float]]] = {}
    for i, c in enumerate(claims):
        idx = np.where(sims[i] >= threshold)[0]
        out[c["id"]] = [(claims[j]["id"], float(sims[i, j])) for j in idx]
    return out


def verify_claims(claims: list[dict[str, Any]], *, sources: dict[str, dict[str, Any]], passages_by_source: dict[str, str],
                  contradictions: list[dict[str, Any]], now_year: int | None = None) -> list[dict[str, Any]]:
    """Return a list of {claim_id, old, new, reason, assessment} for changed or assessed claims."""
    by_id = {c["id"]: c for c in claims}
    corr = corroboration_matrix(claims)
    conflicts: dict[str, list[str]] = {}
    for ct in contradictions:
        if ct.get("genuine") == "genuine":
            conflicts.setdefault(ct["claim_a"], []).append(ct["claim_b"])
            conflicts.setdefault(ct["claim_b"], []).append(ct["claim_a"])
    results = []
    for c in claims:
        src = sources.get(c["source_id"]) or {}
        rel = (src.get("reliability") or {})
        rel_score = rel.get("score", 0.4)
        domain = independence_key(src) or c["source_id"]
        basis = c.get("evidence_basis")
        reasons: list[str] = []
        if basis == "full_text":
            is_grounded = grounded(c, passages_by_source.get(c["source_id"], ""))
        elif basis == "abstract":
            is_grounded = grounded(c, src.get("abstract") or "")
        else:
            is_grounded = grounded(c, src.get("snippet") or "")
        # independent corroboration: same polarity (or neutral), different source and domain
        support, support_rel = [], []
        for oid, sim in corr.get(c["id"], []):
            o = by_id[oid]
            if o["source_id"] == c["source_id"]:
                continue
            if sim >= 0.95:
                continue  # verbatim copy (duplicate record, syndication or quotation): not independent evidence
            osrc = sources.get(o["source_id"]) or {}
            if independence_key(osrc) == domain:
                continue
            if {o.get("polarity"), c.get("polarity")} == {"supportive", "critical"}:
                continue
            if o.get("evidence_basis") == "snippet" and basis != "snippet":
                continue
            support.append(oid)
            support_rel.append((osrc.get("reliability") or {}).get("score", 0.4))
        indep_domains = {independence_key(sources.get(by_id[s]["source_id"])) or by_id[s]["source_id"] for s in support}
        indep_labels = sorted({origin_label(sources.get(by_id[s]["source_id"])) for s in support})
        conflicting = conflicts.get(c["id"], [])
        stronger_conflict = [x for x in conflicting if ((sources.get(by_id[x]["source_id"]) or {}).get("reliability") or {})
                             .get("score", 0.4) >= rel_score] if conflicting else []
        temporal = claim_temporal_status(c, src.get("year"), now_year)
        old = c.get("verification") or "unverified"
        if old == "outdated" and any(str(f).startswith("freshness:") for f in (c.get("flags") or [])):
            new = "outdated"
            reasons.append("reused evidence failed freshness check")
        elif not is_grounded and basis in ("full_text", "abstract"):
            new = "unsupported"
            reasons.append("claim text not found in the retrieved source text")
        elif temporal["status"] == "outdated":
            new = "outdated"
            reasons.extend(temporal["reasons"])
        elif stronger_conflict and not support:
            new = "contradicted"
            reasons.append(f"conflicts with {len(stronger_conflict)} claim(s) from equally or more reliable sources")
        elif conflicting and support:
            new = "contested"
            reasons.append(f"{len(support)} corroborating and {len(conflicting)} conflicting claim(s)")
        elif basis == "snippet":
            new = "unverified"
            reasons.append("only a search snippet was available; full text not retrieved")
        elif basis == "full_text" and rel.get("primary") and len(indep_domains) >= 2:
            new = "verified"
            reasons.append(f"grounded in primary full text; corroborated by {len(indep_domains)} independent origins")
        elif len(indep_domains) >= 1 and max(support_rel or [0]) >= 0.6:
            new = "strongly_supported"
            reasons.append(f"grounded; corroborated by {len(indep_domains)} independent origin(s)")
        elif basis == "full_text" and rel.get("primary") and rel_score >= 0.75:
            new = "strongly_supported"
            reasons.append("grounded in a high-reliability primary source (single source)")
        else:
            new = "partially_supported"
            reasons.append("grounded in the source, but single-source or weakly corroborated")
        assessment = {
            "source_reliability": rel_score, "evidence_directness": {"full_text": "direct", "abstract": "abstract only",
                                                                     "snippet": "snippet only"}.get(basis, basis),
            "relevance": src.get("relevance"), "methodological_quality": c.get("study_design") or "not stated",
            "independent_corroboration": indep_labels, "corroborating_claims": support[:10],
            "conflicting_claims": conflicting[:10], "recency": temporal, "grounded": is_grounded,
            "hedges": nlp.hedges(c["text"]),
        }
        results.append({"claim_id": c["id"], "old": old, "new": new, "reason": "; ".join(reasons), "assessment": assessment})
    return results
