"""SQLite database: schema, connection management and transactions.

One database file holds every run so that research memory can be reused
across investigations. WAL mode lets the dashboard read while a CLI run
writes. All statements are parameterised.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, topic TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL,
  config_json TEXT NOT NULL, plan_json TEXT, current_wave TEXT, wave_index INTEGER DEFAULT 0,
  stop_reason TEXT, quality_json TEXT, control TEXT DEFAULT 'run',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, finished_at TEXT
);

CREATE TABLE IF NOT EXISTS agent_states (
  run_id TEXT NOT NULL, agent_id TEXT NOT NULL, name TEXT, department TEXT, dynamic INTEGER DEFAULT 0,
  status TEXT DEFAULT 'idle', current_task TEXT, objective TEXT, current_query TEXT,
  sources_found INTEGER DEFAULT 0, claims_extracted INTEGER DEFAULT 0, errors INTEGER DEFAULT 0,
  last_error TEXT, progress REAL DEFAULT 0, last_activity TEXT, memory_json TEXT DEFAULT '[]',
  elapsed_seconds REAL DEFAULT 0,
  PRIMARY KEY (run_id, agent_id)
);

CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, run_id TEXT NOT NULL, wave TEXT NOT NULL, round INTEGER DEFAULT 0,
  agent_id TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER DEFAULT 0, error TEXT,
  payload_json TEXT, result_json TEXT, started_at TEXT, finished_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_tasks_run ON tasks(run_id, wave);

CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT NOT NULL, type TEXT NOT NULL,
  agent_id TEXT, message TEXT, data_json TEXT
);
CREATE INDEX IF NOT EXISTS ix_events_run ON events(run_id, id);

CREATE TABLE IF NOT EXISTS searches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, agent_id TEXT, provider TEXT, query TEXT,
  angle TEXT, query_type TEXT, status TEXT, n_results INTEGER DEFAULT 0, new_sources INTEGER DEFAULT 0,
  error TEXT, cached INTEGER DEFAULT 0, elapsed_ms INTEGER, ts TEXT
);
CREATE INDEX IF NOT EXISTS ix_searches_run ON searches(run_id);

CREATE TABLE IF NOT EXISTS sources (
  run_id TEXT NOT NULL, id TEXT NOT NULL, canonical_url TEXT, url TEXT, title TEXT, domain TEXT,
  snippet TEXT, abstract TEXT, published TEXT, year INTEGER, authors_json TEXT, doi TEXT, venue TEXT,
  result_type TEXT, pub_type TEXT, citations INTEGER, oa_url TEXT, institutions_json TEXT,
  full_text_status TEXT DEFAULT 'not_attempted', relevance REAL DEFAULT 0,
  reliability_json TEXT, methodology_json TEXT, metadata_json TEXT, first_seen TEXT, reused_from TEXT,
  PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS source_hits (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, source_id TEXT NOT NULL, provider TEXT,
  query TEXT, rank INTEGER, agent_id TEXT, angle TEXT, ts TEXT
);
CREATE INDEX IF NOT EXISTS ix_hits ON source_hits(run_id, source_id);

CREATE TABLE IF NOT EXISTS documents (
  id TEXT NOT NULL, run_id TEXT NOT NULL, source_id TEXT, url TEXT, final_url TEXT, mime TEXT,
  size_bytes INTEGER, pages INTEGER, sha256 TEXT, status TEXT, error TEXT, extractor TEXT,
  title TEXT, metadata_json TEXT, injection_flags_json TEXT, duplicate_of TEXT, fetched_at TEXT,
  PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS passages (
  run_id TEXT NOT NULL, doc_id TEXT NOT NULL, source_id TEXT, idx INTEGER, page INTEGER,
  section TEXT, kind TEXT DEFAULT 'text', text TEXT,
  PRIMARY KEY (run_id, doc_id, idx)
);

CREATE TABLE IF NOT EXISTS claims (
  run_id TEXT NOT NULL, id TEXT NOT NULL, source_id TEXT NOT NULL, doc_id TEXT, text TEXT NOT NULL,
  excerpt TEXT, page INTEGER, section TEXT, paragraph INTEGER, agent_id TEXT, angle TEXT,
  polarity TEXT, hedged INTEGER DEFAULT 0, confidence REAL, verification TEXT DEFAULT 'unverified',
  evidence_basis TEXT, metrics_json TEXT, study_design TEXT, population TEXT, geography TEXT,
  time_period TEXT, qualifiers_json TEXT, method_cues_json TEXT, flags_json TEXT, importance REAL DEFAULT 0,
  assessment_json TEXT, created_at TEXT,
  PRIMARY KEY (run_id, id)
);
CREATE INDEX IF NOT EXISTS ix_claims_source ON claims(run_id, source_id);

CREATE TABLE IF NOT EXISTS entities (
  run_id TEXT NOT NULL, id TEXT NOT NULL, name TEXT, type TEXT, mentions INTEGER DEFAULT 0,
  PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS entity_mentions (
  run_id TEXT NOT NULL, entity_id TEXT NOT NULL, source_id TEXT, claim_id TEXT,
  PRIMARY KEY (run_id, entity_id, source_id, claim_id)
);

CREATE TABLE IF NOT EXISTS relations (
  run_id TEXT NOT NULL, id TEXT NOT NULL, src TEXT, src_type TEXT, dst TEXT, dst_type TEXT, type TEXT,
  source_id TEXT, claim_id TEXT, weight REAL DEFAULT 1,
  PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS contradictions (
  run_id TEXT NOT NULL, id TEXT NOT NULL, claim_a TEXT, claim_b TEXT, category TEXT, severity TEXT,
  similarity REAL, genuine TEXT, resolution TEXT, debate_json TEXT, followup TEXT, detected_by TEXT,
  created_at TEXT,
  PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS gaps (
  run_id TEXT NOT NULL, id TEXT NOT NULL, angle TEXT, description TEXT, kind TEXT, status TEXT,
  priority REAL DEFAULT 0, wave TEXT, round INTEGER DEFAULT 0, followup_queries_json TEXT,
  PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS debates (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, stage INTEGER, stage_name TEXT,
  agent_id TEXT, subject TEXT, position TEXT, content_json TEXT, ts TEXT
);

CREATE TABLE IF NOT EXISTS verification_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, claim_id TEXT, agent_id TEXT,
  old_status TEXT, new_status TEXT, reason TEXT, ts TEXT
);

CREATE TABLE IF NOT EXISTS findings (
  run_id TEXT NOT NULL, id TEXT NOT NULL, agent_id TEXT, angle TEXT, statement TEXT, kind TEXT,
  claim_ids_json TEXT, confidence TEXT, challenged INTEGER DEFAULT 0, status TEXT, created_at TEXT,
  PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, kind TEXT, format TEXT, path TEXT, created_at TEXT
);

CREATE TABLE IF NOT EXISTS resource_samples (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts TEXT, cpu_percent REAL, ram_percent REAL,
  process_rss_mb REAL, data_mb REAL, model_seconds REAL, searches INTEGER, failed_requests INTEGER
);

CREATE TABLE IF NOT EXISTS http_cache (
  key TEXT PRIMARY KEY, value TEXT, created_at REAL, expires_at REAL
);

CREATE TABLE IF NOT EXISTS provider_status (
  provider TEXT PRIMARY KEY, status TEXT, last_ok TEXT, last_error TEXT, last_error_at TEXT,
  ok_count INTEGER DEFAULT 0, error_count INTEGER DEFAULT 0
);
"""


def _json_default(obj: Any) -> Any:
    if isinstance(obj, set):
        return sorted(obj)
    if isinstance(obj, Path):
        return str(obj)
    return str(obj)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=_json_default)


def loads(text: str | None, default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default


class Database:
    """Thread-safe SQLite wrapper (one shared connection guarded by a lock)."""

    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=30000")
        self._tx_depth = 0
        self.init_schema()

    def init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),)
            )

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            outer = self._tx_depth == 0
            if outer:
                self._conn.execute("BEGIN IMMEDIATE")
            self._tx_depth += 1
            try:
                yield self._conn
            except BaseException:
                self._tx_depth -= 1
                if outer:
                    self._conn.execute("ROLLBACK")
                raise
            else:
                self._tx_depth -= 1
                if outer:
                    self._conn.execute("COMMIT")

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._conn.execute(sql, tuple(params))

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self.transaction() as conn:
            conn.executemany(sql, [tuple(r) for r in rows])

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def query_one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
            return row[0] if row else None

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def size_mb(self) -> float:
        if self.path == ":memory:":
            return 0.0
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = Path(self.path + suffix)
            if p.exists():
                total += p.stat().st_size
        return round(total / 1e6, 2)
