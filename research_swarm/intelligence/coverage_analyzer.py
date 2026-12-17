"""Research-angle coverage and the transparent research quality score."""

from __future__ import annotations

from typing import Any

from ..utils.canonicalization import independence_key

STRONG = {"verified", "strongly_supported"}


def angle_coverage(angles: list[str], sources: list[dict[str, Any]], claims: list[dict[str, Any]],
                   hits: list[dict[str, Any]], min_sources: int = 3) -> dict[str, dict[str, Any]]:
    src_by_id = {s["id"]: s for s in sources}
    out: dict[str, dict[str, Any]] = {}
    for a in angles:
        a_hits = {h["source_id"] for h in hits if h.get("angle") == a}
        a_claims = [c for c in claims if c.get("angle") == a]
        claim_sources = {c["source_id"] for c in a_claims}
        full = {c["source_id"] for c in a_claims if c.get("evidence_basis") in ("full_text", "abstract")}
        academic = {sid for sid in claim_sources if (src_by_id.get(sid) or {}).get("result_type") == "academic"}
        critical = [c for c in a_claims if c.get("polarity") in ("critical", "mixed")]
        domains = {independence_key(src_by_id.get(s)) or s for s in claim_sources}
        covered = len(full) >= min_sources or (len(claim_sources) >= min_sources and len(domains) >= 2)
        out[a] = {"sources_found": len(a_hits), "sources_with_claims": len(claim_sources), "full_text_or_abstract": len(full),
                  "academic_sources": len(academic), "claims": len(a_claims), "critical_claims": len(critical),
                  "strong_claims": sum(1 for c in a_claims if c.get("verification") in STRONG),
                  "distinct_domains": len(domains), "covered": covered}
    return out


def quality_score(*, sources: list[dict[str, Any]], claims: list[dict[str, Any]], contradictions: list[dict[str, Any]],
                  coverage: dict[str, dict[str, Any]], citation_checks: dict[str, int], providers_searched: int) -> dict[str, Any]:
    """Component scores 0-100 with explanations. Not a measure of truth."""
    n_src = max(1, len(sources))
    rel = [s.get("reliability") or {} for s in sources]
    primary = sum(1 for r in rel if r.get("primary"))
    academic = sum(1 for s in sources if s.get("result_type") == "academic")
    domains = {s.get("domain") for s in sources if s.get("domain")}
    used = {c["source_id"] for c in claims}
    used_domains = {independence_key(s) for s in sources if s["id"] in used}
    direct = sum(1 for c in claims if c.get("evidence_basis") == "full_text")
    n_claims = max(1, len(claims))
    critical = sum(1 for c in claims if c.get("polarity") in ("critical", "mixed"))
    verified = sum(1 for c in claims if c.get("verification") in STRONG)
    classified = sum(1 for c in claims if c.get("verification") not in (None, "unverified"))
    n_angles = max(1, len(coverage))
    covered = sum(1 for v in coverage.values() if v.get("covered"))
    recent = sum(1 for s in sources if s.get("year") and s["year"] >= 2022)
    method_known = sum(1 for s in sources if s.get("result_type") == "academic" and (s.get("methodology") or {}).get("design"))
    # Only outcomes of an actual check count; "not checked"/"not checkable" are reported, not scored.
    checked = ("doi_matches", "doi_partial_match", "doi_title_mismatch", "retracted", "doi_not_found",
               "citation_matched", "citation_unmatched")
    cit_total = sum(citation_checks.get(k, 0) for k in checked)
    cit_ok = citation_checks.get("doi_matches", 0) + citation_checks.get("citation_matched", 0)
    cit_unchecked = sum(v for k, v in citation_checks.items() if k not in checked)
    cit_notes = []
    if citation_checks.get("doi_not_found"):
        cit_notes.append(f"{citation_checks['doi_not_found']} DOI(s) not in Crossref (may use another registration agency)")
    if cit_unchecked:
        cit_notes.append(f"{cit_unchecked} not checkable (no parsed reference list, or lookup skipped)")
    used_rel = [((s.get("reliability") or {}).get("score") or 0) for s in sources if s["id"] in used]

    def pct(x: float) -> int:
        return int(round(max(0.0, min(1.0, x)) * 100))

    comps = {
        "primary_source_coverage": (pct(primary / n_src / 0.5), f"{primary}/{len(sources)} sources are primary (target 50%)"),
        "academic_coverage": (pct(academic / n_src / 0.4), f"{academic} academic sources (target 40% of sources)"),
        "source_diversity": (pct(len(domains) / max(1, n_src * 0.6)), f"{len(domains)} distinct domains across {len(sources)} sources"),
        "source_independence": (pct(len(used_domains) / max(1, len(used))), f"claims come from {len(used_domains)} independent origins across {len(used)} sources"),
        "source_relevance": (pct(sum(s.get("relevance") or 0 for s in sources) / n_src / 0.6), "mean lexical relevance of sources (target 0.6)"),
        "evidence_directness": (pct(direct / n_claims / 0.6), f"{direct}/{len(claims)} claims read from full text (target 60%)"),
        "methodological_rigor": (pct((method_known / max(1, academic)) * 0.5 + (sum(used_rel) / max(1, len(used_rel))) * 0.5),
                                 f"study design known for {method_known}/{academic} academic sources; mean reliability of cited sources {sum(used_rel) / max(1, len(used_rel)):.2f}"),
        "citation_accuracy": (pct(cit_ok / cit_total) if cit_total else 0,
                              (f"{cit_ok}/{cit_total} checked citations confirmed" + (f"; {'; '.join(cit_notes)}" if cit_notes else ""))
                              if cit_total else "no citations could be checked"),
        "counter_evidence_coverage": (pct(critical / n_claims / 0.25), f"{critical} critical/mixed claims (target 25% of claims); {len(contradictions)} disagreements analysed"),
        "recency": (pct(recent / n_src / 0.5), f"{recent} sources from 2022 or later"),
        "claim_verification": (pct(verified / n_claims / 0.3) * 0.7 + pct(classified / n_claims) * 0.3,
                               f"{verified} claims verified/strongly supported; {classified}/{len(claims)} classified"),
        "research_angle_coverage": (pct(covered / n_angles), f"{covered}/{len(coverage)} angles meet the coverage threshold"),
    }
    if providers_searched < 3:
        comps["source_diversity"] = (min(comps["source_diversity"][0], 50), comps["source_diversity"][1] + f"; only {providers_searched} providers returned results")
    overall = round(sum(v for v, _ in comps.values()) / len(comps))
    notes = []
    if len(used) < 10:
        # Ratios computed on a tiny evidence base are unstable: cap the score instead of rewarding it.
        overall = min(overall, 60)
        notes.append(f"score capped at 60: only {len(used)} sources contributed claims (minimum 10 for an uncapped score)")
    tier = "strong" if overall >= 70 else "adequate" if overall >= 50 else "limited"
    return {"overall": overall, "tier": tier, "notes": notes,
            "components": {k: {"score": int(v), "explanation": e} for k, (v, e) in comps.items()},
            "disclaimer": "This score measures the breadth and traceability of the research process, not whether any conclusion is true."}


def evidence_bands(claims: list[dict[str, Any]]) -> dict[str, int]:
    bands = {"high_quality": 0, "moderate_quality": 0, "weak": 0, "unverified": 0, "conflicting": 0}
    for c in claims:
        v = c.get("verification")
        if v in STRONG:
            bands["high_quality"] += 1
        elif v == "partially_supported":
            bands["moderate_quality"] += 1
        elif v in ("contested", "contradicted"):
            bands["conflicting"] += 1
        elif v in ("unsupported", "outdated"):
            bands["weak"] += 1
        else:
            bands["unverified"] += 1
    return bands
