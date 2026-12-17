"""SQLite-backed response cache with TTL (search results, metadata lookups)."""

from __future__ import annotations

import hashlib
import time
from typing import Any

from .database import Database, dumps, loads


class Cache:
    def __init__(self, db: Database, default_ttl_seconds: float = 72 * 3600):
        self.db = db
        self.default_ttl = default_ttl_seconds

    @staticmethod
    def make_key(*parts: Any) -> str:
        return hashlib.sha256(dumps(parts).encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any | None:
        row = self.db.query_one("SELECT value, expires_at FROM http_cache WHERE key=?", (key,))
        if not row:
            return None
        if row["expires_at"] and row["expires_at"] < time.time():
            self.db.execute("DELETE FROM http_cache WHERE key=?", (key,))
            return None
        return loads(row["value"])

    def set(self, key: str, value: Any, ttl: float | None = None) -> None:
        now = time.time()
        self.db.execute(
            "INSERT OR REPLACE INTO http_cache(key, value, created_at, expires_at) VALUES (?,?,?,?)",
            (key, dumps(value), now, now + (ttl if ttl is not None else self.default_ttl)),
        )

    def purge_expired(self) -> int:
        cur = self.db.execute("DELETE FROM http_cache WHERE expires_at < ?", (time.time(),))
        return cur.rowcount

    def stats(self) -> dict[str, Any]:
        n = self.db.scalar("SELECT COUNT(*) FROM http_cache") or 0
        size = self.db.scalar("SELECT COALESCE(SUM(LENGTH(value)),0) FROM http_cache") or 0
        return {"entries": n, "size_mb": round(size / 1e6, 2)}
