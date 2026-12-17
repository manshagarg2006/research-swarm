"""Evidence dossier (Output C): atomic claims with support, opposition, status and provenance."""

from __future__ import annotations

from typing import Any

CLAIM_COLUMNS = ["id", "text", "angle", "polarity", "verification", "evidence_basis", "confidence", "hedged", "source_id",
                 "source_title", "source_url", "doi", "published", "page", "section", "paragraph", "excerpt", "agent_id",
                 "discovered_by", "study_design", "population", "geography", "time_period", "metrics", "flags",
                 "corroborated_by_domains", "conflicts_with"]


def dossier_rows(claims: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for c in claims:
        s = sources.get(c["source_id"]) or {}
        a = c.get("assessment") or {}
        rows.append({
            "id": c["id"], "text": c["text"], "angle": c.get("angle"), "polarity": c.get("polarity"),
            "verification": c.get("verification"), "evidence_basis": c.get("evidence_basis"), "confidence": c.get("confidence"),
            "hedged": bool(c.get("hedged")), "source_id": c["source_id"], "source_title": s.get("title"),
            "source_url": s.get("url"), "doi": s.get("doi"), "published": s.get("published") or s.get("year"),
            "page": c.get("page"), "section": c.get("section"), "paragraph": c.get("paragraph"),
            "excerpt": (c.get("excerpt") or "")[:600], "agent_id": c.get("agent_id"),
            "discovered_by": ", ".join(f.split(":", 1)[1] for f in (c.get("flags") or []) if f.startswith("source_discovered_by:")),
            "study_design": c.get("study_design"), "population": c.get("population"), "geography": c.get("geography"),
            "time_period": c.get("time_period"), "metrics": "; ".join(m["raw"] for m in (c.get("metrics") or [])),
            "flags": "; ".join(f for f in (c.get("flags") or []) if not f.startswith("source_discovered_by:")),
            "corroborated_by_domains": ", ".join(a.get("independent_corroboration") or []),
            "conflicts_with": ", ".join(a.get("conflicting_claims") or []),
        })
    return rows
