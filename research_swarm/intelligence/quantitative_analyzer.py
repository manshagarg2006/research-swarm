"""Quantitative evidence analysis: group comparable metrics and measure their spread."""

from __future__ import annotations

from statistics import median
from typing import Any

from . import nlp


def metric_records(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for c in claims:
        for m in c.get("metrics") or []:
            if m.get("kind") == "number":
                continue
            idx = c["text"].find(m["raw"])
            ctx = c["text"][max(0, idx - 70): idx + len(m["raw"]) + 50] if idx >= 0 else c["text"]
            rows.append({"claim_id": c["id"], "source_id": c["source_id"], "kind": m["kind"], "unit": m.get("unit"),
                         "value": m["value"], "normalized": m["normalized"], "raw": m["raw"], "context": ctx.strip(),
                         "terms": set(nlp.content_terms(ctx)), "time_period": c.get("time_period"),
                         "geography": c.get("geography")})
    return rows


def group_comparable(rows: list[dict[str, Any]], min_shared: int = 2) -> list[dict[str, Any]]:
    """Greedy grouping of metrics with the same kind/unit and overlapping context terms."""
    groups: list[dict[str, Any]] = []
    for r in rows:
        placed = False
        for g in groups:
            if g["kind"] == r["kind"] and g["unit"] == r["unit"] and len(g["terms"] & r["terms"]) >= min_shared:
                g["items"].append(r)
                g["terms"] &= r["terms"] if len(g["terms"] & r["terms"]) >= min_shared else g["terms"]
                placed = True
                break
        if not placed:
            groups.append({"kind": r["kind"], "unit": r["unit"], "terms": set(r["terms"]), "items": [r]})
    out = []
    for g in groups:
        vals = [i["normalized"] for i in g["items"]]
        srcs = {i["source_id"] for i in g["items"]}
        lo, hi = min(vals), max(vals)
        spread = (hi - lo) / hi if hi else 0.0
        out.append({"metric": " ".join(sorted(g["terms"])[:6]), "kind": g["kind"], "unit": g["unit"], "n": len(vals),
                    "independent_sources": len(srcs), "min": lo, "max": hi, "median": median(vals),
                    "relative_spread": round(spread, 3), "divergent": len(srcs) > 1 and spread > 0.25,
                    "items": [{k: v for k, v in i.items() if k != "terms"} for i in g["items"]]})
    out.sort(key=lambda g: (-g["independent_sources"], -g["n"]))
    return out
