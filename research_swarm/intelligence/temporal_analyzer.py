"""Temporal analysis: recency, forecasts whose horizon has passed, date ordering."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from . import nlp


def claim_temporal_status(claim: dict[str, Any], published_year: int | None, now_year: int | None = None) -> dict[str, Any]:
    now_year = now_year or datetime.now(UTC).year
    fy = nlp.forecast_year(claim.get("text", ""))
    status = "current"
    reasons = []
    if fy and fy < now_year:
        status = "outdated"
        reasons.append(f"forecast horizon {fy} has passed; check actual outcome")
    if published_year and now_year - published_year >= 6:
        status = "dated" if status == "current" else status
        reasons.append(f"source published {published_year}")
    return {"status": status, "forecast_year": fy, "reasons": reasons}


def publication_timeline(sources: list[dict[str, Any]]) -> dict[int, int]:
    tl: dict[int, int] = {}
    for s in sources:
        if s.get("year"):
            tl[int(s["year"])] = tl.get(int(s["year"]), 0) + 1
    return dict(sorted(tl.items()))
