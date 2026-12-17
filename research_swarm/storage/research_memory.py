"""Persistent research memory: reuse evidence from earlier investigations.

Before a new run starts, memory is searched for earlier runs on related topics.
Reusable claims are only those whose source was actually retrieved earlier;
each is copied with its original provenance (``reused_from`` = original run)
and a freshness check: claims older than ``max_age_days`` or describing a
period that has passed are marked ``outdated`` rather than reused as current.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from .repositories import Repository
from .vector_store import TfidfVectorStore


class ResearchMemory:
    def __init__(self, repo: Repository):
        self.repo = repo

    def related_runs(self, topic: str, exclude_run: str | None = None, k: int = 5) -> list[dict[str, Any]]:
        runs = [r for r in self.repo.list_runs(500) if r["id"] != exclude_run]
        if not runs:
            return []
        store = TfidfVectorStore()
        store.add([r["id"] for r in runs], [r["topic"] for r in runs], [{"mode": r["mode"], "status": r["status"]} for r in runs])
        return store.search(topic, k=k, min_score=0.15)

    def search_claims(self, query: str, k: int = 20, exclude_run: str | None = None) -> list[dict[str, Any]]:
        rows = self.repo.db.query(
            """SELECT c.run_id, c.id, c.text, c.verification, c.created_at, c.source_id, s.title, s.url, s.published
               FROM claims c JOIN sources s ON s.run_id=c.run_id AND s.id=c.source_id
               WHERE c.run_id != ? LIMIT 20000""", (exclude_run or "",))
        if not rows:
            return []
        store = TfidfVectorStore()
        store.add([f"{r['run_id']}:{r['id']}" for r in rows], [r["text"] for r in rows], rows)
        return store.search(query, k=k, min_score=0.12)

    @staticmethod
    def freshness(claim: dict[str, Any], max_age_days: int = 365) -> str:
        created = claim.get("created_at")
        try:
            created_dt = datetime.fromisoformat(created) if created else None
        except ValueError:
            created_dt = None
        if created_dt and datetime.now(UTC) - created_dt > timedelta(days=max_age_days):
            return "stale"
        published = (claim.get("published") or "")[:4]
        if published.isdigit() and datetime.now(UTC).year - int(published) > 5:
            return "old_source"
        return "fresh"

    def reuse_into(self, run_id: str, topic: str, max_claims: int = 40) -> dict[str, Any]:
        """Copy relevant earlier sources and claims into ``run_id`` with provenance."""
        related = self.related_runs(topic, exclude_run=run_id)
        reused_sources, reused_claims, outdated = 0, 0, 0
        for rel in related:
            prev = rel["id"]
            for hit in self.search_claims(topic, k=max_claims, exclude_run=run_id):
                if hit["run_id"] != prev:
                    continue
                src = self.repo.source(prev, hit["source_id"])
                claim = self.repo.claim(prev, hit["id"].split(":", 1)[-1]) if ":" in hit["id"] else None
                if not src or not claim:
                    continue
                if src.get("full_text_status") not in ("ok", "abstract"):
                    continue  # never reuse snippet-only evidence
                fresh = self.freshness({**claim, "published": src.get("published")})
                src_copy = {k: src.get(k) for k in Repository.SOURCE_COLS}
                src_copy.update(id=src["id"], authors=src.get("authors"), metadata={**(src.get("metadata") or {}),
                                "reused": True}, reused_from=prev, relevance=src.get("relevance", 0))
                if self.repo.upsert_source(run_id, src_copy):
                    reused_sources += 1
                    self.repo.update_source(run_id, src["id"], full_text_status=src.get("full_text_status"))
                claim_copy = dict(claim)
                claim_copy["metrics"] = claim.get("metrics")
                claim_copy["qualifiers"] = claim.get("qualifiers")
                claim_copy["flags"] = (claim.get("flags") or []) + [f"reused_from:{prev}", f"freshness:{fresh}"]
                claim_copy["agent_id"] = claim.get("agent_id")
                if fresh != "fresh":
                    claim_copy["verification"] = "outdated"
                    outdated += 1
                else:
                    claim_copy["verification"] = "unverified"  # must be re-verified in this run
                if self.repo.upsert_claim(run_id, claim_copy):
                    reused_claims += 1
        return {"related_runs": [r["id"] for r in related], "reused_sources": reused_sources,
                "reused_claims": reused_claims, "outdated": outdated}
