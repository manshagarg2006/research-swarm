"""Thematic synthesis: per-angle themes built only from stored claims.

Every statement in a theme is either a verbatim claim (with its claim ID) or a
count/summary computed from claims. Optional local-model paragraphs are kept
only if every citation they contain refers to a claim that was provided.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from ..utils.canonicalization import independence_key, stable_id

RANK = {"verified": 6, "strongly_supported": 5, "partially_supported": 4, "contested": 3, "unverified": 2,
        "outdated": 1, "contradicted": 1, "unsupported": 0}
BASIS_RANK = {"full_text": 2, "abstract": 1, "snippet": 0}


def is_methodology(c: dict[str, Any]) -> bool:
    return "kind:methodology" in (c.get("flags") or [])


def reportable(c: dict[str, Any]) -> bool:
    """Guard for headline findings (also applied to claims stored before extraction filters existed)."""
    from ..intelligence import nlp

    t = c.get("text") or ""
    return nlp.is_statement(t) and not nlp.is_garbled_table_row(t)


def claim_rank(c: dict[str, Any]) -> tuple:
    # A source describing its own methods is never ranked above a substantive finding.
    return (0 if is_methodology(c) else 1, RANK.get(c.get("verification") or "unverified", 2),
            BASIS_RANK.get(c.get("evidence_basis"), 0), c.get("importance") or 0)


def select_claims(claims: list[dict[str, Any]], k: int, polarity: set[str] | None = None,
                  exclude_status: set[str] | None = None) -> list[dict[str, Any]]:
    exclude_status = exclude_status or {"unsupported"}
    pool = [c for c in claims if (polarity is None or c.get("polarity") in polarity) and c.get("verification") not in exclude_status]
    pool.sort(key=claim_rank, reverse=True)
    out, seen_src = [], Counter()
    for c in pool:
        if seen_src[c["source_id"]] >= 2:  # diversity: at most 2 claims per source per list
            continue
        seen_src[c["source_id"]] += 1
        out.append(c)
        if len(out) >= k:
            break
    return out


def evidence_strength(claims: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> str:
    strong = sum(1 for c in claims if c.get("verification") in ("verified", "strongly_supported"))
    domains = {independence_key(sources.get(c["source_id"])) or c["source_id"] for c in claims}
    if strong >= 3 and len(domains) >= 3:
        return "strong"
    if strong >= 1 or (len(claims) >= 4 and len(domains) >= 3):
        return "moderate"
    if claims:
        return "weak"
    return "none"


def build_themes(angles: list[str], claims: list[dict[str, Any]], sources: dict[str, dict[str, Any]],
                 contradictions: list[dict[str, Any]], model_paragraphs: dict[str, str] | None = None) -> list[dict[str, Any]]:
    themes = []
    by_angle: dict[str, list[dict[str, Any]]] = {a: [] for a in angles}
    for c in claims:
        by_angle.setdefault(c.get("angle") or "general", []).append(c)
    ctr_claims = {x for ct in contradictions for x in (ct["claim_a"], ct["claim_b"])}
    for angle, cl in by_angle.items():
        if not cl and angle not in angles:
            continue
        pol = Counter(c.get("polarity") for c in cl)
        ver = Counter(c.get("verification") for c in cl)
        support = select_claims(cl, 6, {"supportive", "neutral"})
        oppose = select_claims(cl, 5, {"critical", "mixed"})
        quant = select_claims([c for c in cl if c.get("metrics")], 5)
        strength = evidence_strength(cl, sources)
        n_src = len({c["source_id"] for c in cl})
        disputed = [ct for ct in contradictions if ct["claim_a"] in {c["id"] for c in cl} or ct["claim_b"] in {c["id"] for c in cl}]
        if not cl:
            summary = f"No source-grounded evidence was found for '{angle}'. This is a research gap, not a finding."
        else:
            direction = ("predominantly favourable" if pol.get("supportive", 0) > 1.5 * (pol.get("critical", 0) + pol.get("mixed", 0))
                         else "predominantly unfavourable" if pol.get("critical", 0) > 1.5 * pol.get("supportive", 0) else "mixed")
            summary = (f"{len(cl)} claims from {n_src} sources address '{angle}'. The evidence is {direction} "
                       f"({pol.get('supportive', 0)} supportive, {pol.get('critical', 0)} critical, {pol.get('mixed', 0)} mixed, "
                       f"{pol.get('neutral', 0)} neutral). Evidence strength: {strength}; "
                       f"{ver.get('verified', 0) + ver.get('strongly_supported', 0)} claims verified or strongly supported, "
                       f"{ver.get('unverified', 0)} unverified. {len(disputed)} disagreement(s) involve this angle.")
        uncertainty = []
        if ver.get("unverified", 0) > len(cl) / 2:
            uncertainty.append("most claims rest on snippets or unread sources")
        if n_src < 3:
            uncertainty.append("fewer than three independent sources")
        if disputed:
            uncertainty.append("sources disagree (see disagreement analysis)")
        if not oppose and cl:
            uncertainty.append("no counter-evidence was found, which may reflect search limits rather than consensus")
        themes.append({
            "id": stable_id("theme", angle, prefix="thm_"), "angle": angle, "summary": summary, "strength": strength,
            "paragraph": (model_paragraphs or {}).get(angle), "supporting": [c["id"] for c in support],
            "opposing": [c["id"] for c in oppose], "quantitative": [c["id"] for c in quant],
            "disputed": [ct["id"] for ct in disputed], "uncertainty": uncertainty, "n_claims": len(cl), "n_sources": n_src,
            "in_contradiction": sorted(ctr_claims & {c["id"] for c in cl}),
        })
    return themes


def key_findings(themes: list[dict[str, Any]], claims_by_id: dict[str, dict[str, Any]], k: int = 10) -> list[dict[str, Any]]:
    """Top claims across themes, labelled fact / interpretation / uncertain."""
    picks = []
    for t in themes:
        for cid in t["supporting"][:2] + t["opposing"][:1]:
            c = claims_by_id.get(cid)
            if not c or is_methodology(c) or not reportable(c):
                continue
            v = c.get("verification")
            label = ("established (verified)" if v == "verified" else "well supported" if v == "strongly_supported"
                     else "contested" if v in ("contested", "contradicted") else "single-source / partial" if v == "partially_supported"
                     else "unverified lead")
            picks.append({"claim_id": cid, "angle": t["angle"], "label": label, "text": c["text"], "verification": v,
                          "polarity": c.get("polarity")})
    picks.sort(key=lambda p: claim_rank(claims_by_id[p["claim_id"]]), reverse=True)
    out, seen = [], set()
    for p in picks:
        if p["claim_id"] not in seen:
            seen.add(p["claim_id"])
            out.append(p)
    return out[:k]
