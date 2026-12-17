"""Typed data-access helpers over :class:`Database`.

Every write that the orchestrator relies on for recovery is idempotent
(INSERT OR REPLACE / upsert keyed by deterministic ids), so a task that is
re-run after a crash cannot duplicate data.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from .database import Database, dumps, loads


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


JSON_FIELDS = {
    "authors_json", "institutions_json", "reliability_json", "methodology_json", "metadata_json",
    "metrics_json", "qualifiers_json", "method_cues_json", "flags_json", "assessment_json",
    "config_json", "plan_json", "quality_json", "memory_json", "payload_json", "result_json",
    "data_json", "debate_json", "followup_queries_json", "content_json", "claim_ids_json",
    "injection_flags_json",
}


def decode(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    out = {}
    for k, v in row.items():
        if k in JSON_FIELDS:
            out[k[:-5]] = loads(v, None)
        else:
            out[k] = v
    return out


class Repository:
    def __init__(self, db: Database):
        self.db = db

    # ---------------------------------------------------------------- runs
    def create_run(self, run_id: str, topic: str, mode: str, config: dict[str, Any]) -> None:
        ts = now_iso()
        self.db.execute(
            "INSERT INTO runs(id, topic, mode, status, config_json, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (run_id, topic, mode, "created", dumps(config), ts, ts),
        )

    def update_run(self, run_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols, vals = [], []
        for k, v in fields.items():
            if k in ("config", "plan", "quality"):
                k, v = f"{k}_json", dumps(v)
            cols.append(f"{k}=?")
            vals.append(v)
        cols.append("updated_at=?")
        vals.append(now_iso())
        self.db.execute(f"UPDATE runs SET {', '.join(cols)} WHERE id=?", (*vals, run_id))

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return decode(self.db.query_one("SELECT * FROM runs WHERE id=?", (run_id,)))

    def list_runs(self, limit: int = 100) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,))]

    def get_control(self, run_id: str) -> str:
        return self.db.scalar("SELECT control FROM runs WHERE id=?", (run_id,)) or "run"

    def set_control(self, run_id: str, control: str) -> None:
        self.db.execute("UPDATE runs SET control=?, updated_at=? WHERE id=?", (control, now_iso(), run_id))

    # -------------------------------------------------------------- agents
    def upsert_agent_state(self, run_id: str, agent_id: str, **fields: Any) -> None:
        existing = self.db.query_one("SELECT agent_id FROM agent_states WHERE run_id=? AND agent_id=?", (run_id, agent_id))
        fields["last_activity"] = now_iso()
        if "memory" in fields:
            fields["memory_json"] = dumps(fields.pop("memory"))
        if existing:
            cols = ", ".join(f"{k}=?" for k in fields)
            self.db.execute(f"UPDATE agent_states SET {cols} WHERE run_id=? AND agent_id=?", (*fields.values(), run_id, agent_id))
        else:
            keys = ["run_id", "agent_id", *fields.keys()]
            self.db.execute(
                f"INSERT INTO agent_states({', '.join(keys)}) VALUES ({', '.join('?' * len(keys))})",
                (run_id, agent_id, *fields.values()),
            )

    def incr_agent(self, run_id: str, agent_id: str, **deltas: int) -> None:
        sets = ", ".join(f"{k}={k}+?" for k in deltas)
        self.db.execute(f"UPDATE agent_states SET {sets}, last_activity=? WHERE run_id=? AND agent_id=?",
                        (*deltas.values(), now_iso(), run_id, agent_id))

    def agent_states(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM agent_states WHERE run_id=? ORDER BY dynamic, rowid", (run_id,))]

    def append_agent_memory(self, run_id: str, agent_id: str, entry: dict[str, Any], keep: int = 50) -> None:
        row = self.db.query_one("SELECT memory_json FROM agent_states WHERE run_id=? AND agent_id=?", (run_id, agent_id))
        mem = loads(row["memory_json"], []) if row else []
        mem.append({"ts": now_iso(), **entry})
        self.db.execute("UPDATE agent_states SET memory_json=? WHERE run_id=? AND agent_id=?",
                        (dumps(mem[-keep:]), run_id, agent_id))

    # --------------------------------------------------------------- tasks
    def upsert_task(self, task: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT INTO tasks(id, run_id, wave, round, agent_id, status, attempts, error, payload_json, result_json, started_at, finished_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET status=excluded.status, attempts=excluded.attempts, error=excluded.error,
               result_json=excluded.result_json, started_at=excluded.started_at, finished_at=excluded.finished_at""",
            (task["id"], task["run_id"], task["wave"], task.get("round", 0), task["agent_id"], task["status"],
             task.get("attempts", 0), task.get("error"), dumps(task.get("payload", {})), dumps(task.get("result")),
             task.get("started_at"), task.get("finished_at")),
        )

    def tasks(self, run_id: str, wave: str | None = None) -> list[dict[str, Any]]:
        if wave:
            rows = self.db.query("SELECT * FROM tasks WHERE run_id=? AND wave=? ORDER BY rowid", (run_id, wave))
        else:
            rows = self.db.query("SELECT * FROM tasks WHERE run_id=? ORDER BY rowid", (run_id,))
        return [decode(r) for r in rows]

    # -------------------------------------------------------------- events
    def add_event(self, run_id: str | None, type_: str, message: str, agent_id: str | None = None,
                  data: dict[str, Any] | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO events(run_id, ts, type, agent_id, message, data_json) VALUES (?,?,?,?,?,?)",
            (run_id, now_iso(), type_, agent_id, message[:2000], dumps(data or {})),
        )
        return int(cur.lastrowid or 0)

    def events(self, run_id: str, after_id: int = 0, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM events WHERE run_id=? AND id>? ORDER BY id LIMIT ?", (run_id, after_id, limit))
        return [decode(r) for r in rows]

    def recent_events(self, run_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM events WHERE run_id=? ORDER BY id DESC LIMIT ?", (run_id, limit))
        return [decode(r) for r in reversed(rows)]

    # ------------------------------------------------------------ searches
    def log_search(self, run_id: str, **f: Any) -> None:
        self.db.execute(
            """INSERT INTO searches(run_id, agent_id, provider, query, angle, query_type, status, n_results, new_sources,
               error, cached, elapsed_ms, ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, f.get("agent_id"), f.get("provider"), f.get("query"), f.get("angle"), f.get("query_type"),
             f.get("status"), f.get("n_results", 0), f.get("new_sources", 0), f.get("error"), int(f.get("cached", False)),
             f.get("elapsed_ms"), now_iso()),
        )

    def searches(self, run_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM searches WHERE run_id=? ORDER BY id", (run_id,))

    def search_done(self, run_id: str, provider: str, query: str) -> bool:
        return bool(self.db.scalar(
            "SELECT 1 FROM searches WHERE run_id=? AND provider=? AND query=? AND status IN ('ok','empty') LIMIT 1",
            (run_id, provider, query)))

    # ------------------------------------------------------------- sources
    SOURCE_COLS = ("canonical_url", "url", "title", "domain", "snippet", "abstract", "published", "year", "doi",
                   "venue", "result_type", "pub_type", "citations", "oa_url")

    def upsert_source(self, run_id: str, src: dict[str, Any]) -> bool:
        """Insert or merge a source. Returns True if it is new for this run.

        Merging keeps the richest value for each field (never overwrites a known
        value with an empty one), so duplicates add information rather than
        replacing it.
        """
        existing = self.db.query_one("SELECT * FROM sources WHERE run_id=? AND id=?", (run_id, src["id"]))
        if existing is None:
            cols = ["run_id", "id", *self.SOURCE_COLS, "authors_json", "institutions_json", "metadata_json",
                    "first_seen", "relevance", "reused_from"]
            vals = [run_id, src["id"], *(src.get(c) for c in self.SOURCE_COLS), dumps(src.get("authors") or []),
                    dumps(src.get("institutions") or []), dumps(src.get("metadata") or {}), now_iso(),
                    src.get("relevance", 0.0), src.get("reused_from")]
            self.db.execute(f"INSERT INTO sources({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
            return True
        updates: dict[str, Any] = {}
        for c in self.SOURCE_COLS:
            new, old = src.get(c), existing.get(c)
            if new in (None, "", 0):
                continue
            if old in (None, "", 0) or (isinstance(new, str) and isinstance(old, str) and c in ("snippet", "abstract") and len(new) > len(old)):
                updates[c] = new
        if src.get("authors") and not loads(existing.get("authors_json"), []):
            updates["authors_json"] = dumps(src["authors"])
        meta = loads(existing.get("metadata_json"), {}) or {}
        if src.get("metadata"):
            merged = {**src["metadata"], **meta}
            if merged != meta:
                updates["metadata_json"] = dumps(merged)
        if src.get("relevance", 0) > (existing.get("relevance") or 0):
            updates["relevance"] = src["relevance"]
        if updates:
            sets = ", ".join(f"{k}=?" for k in updates)
            self.db.execute(f"UPDATE sources SET {sets} WHERE run_id=? AND id=?", (*updates.values(), run_id, src["id"]))
        return False

    def update_source(self, run_id: str, source_id: str, **fields: Any) -> None:
        for k in list(fields):
            if k in ("reliability", "methodology", "metadata"):
                fields[f"{k}_json"] = dumps(fields.pop(k))
        sets = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE sources SET {sets} WHERE run_id=? AND id=?", (*fields.values(), run_id, source_id))

    def add_source_hit(self, run_id: str, source_id: str, provider: str, query: str, rank: int,
                       agent_id: str, angle: str) -> None:
        self.db.execute(
            "INSERT INTO source_hits(run_id, source_id, provider, query, rank, agent_id, angle, ts) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, source_id, provider, query, rank, agent_id, angle, now_iso()),
        )

    def sources(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM sources WHERE run_id=? ORDER BY relevance DESC, first_seen", (run_id,))]

    def source(self, run_id: str, source_id: str) -> dict[str, Any] | None:
        return decode(self.db.query_one("SELECT * FROM sources WHERE run_id=? AND id=?", (run_id, source_id)))

    def source_hits(self, run_id: str, source_id: str | None = None) -> list[dict[str, Any]]:
        if source_id:
            return self.db.query("SELECT * FROM source_hits WHERE run_id=? AND source_id=? ORDER BY id", (run_id, source_id))
        return self.db.query("SELECT * FROM source_hits WHERE run_id=? ORDER BY id", (run_id,))

    # ----------------------------------------------------------- documents
    def upsert_document(self, run_id: str, doc: dict[str, Any]) -> None:
        cols = ["id", "run_id", "source_id", "url", "final_url", "mime", "size_bytes", "pages", "sha256", "status",
                "error", "extractor", "title", "metadata_json", "injection_flags_json", "duplicate_of", "fetched_at"]
        vals = [doc["id"], run_id, doc.get("source_id"), doc.get("url"), doc.get("final_url"), doc.get("mime"),
                doc.get("size_bytes"), doc.get("pages"), doc.get("sha256"), doc.get("status"), doc.get("error"),
                doc.get("extractor"), doc.get("title"), dumps(doc.get("metadata") or {}),
                dumps(doc.get("injection_flags") or []), doc.get("duplicate_of"), now_iso()]
        self.db.execute(f"INSERT OR REPLACE INTO documents({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)

    def documents(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM documents WHERE run_id=? ORDER BY fetched_at", (run_id,))]

    def replace_passages(self, run_id: str, doc_id: str, source_id: str, passages: list[dict[str, Any]]) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM passages WHERE run_id=? AND doc_id=?", (run_id, doc_id))
            conn.executemany(
                "INSERT INTO passages(run_id, doc_id, source_id, idx, page, section, kind, text) VALUES (?,?,?,?,?,?,?,?)",
                [(run_id, doc_id, source_id, i, p.get("page"), p.get("section"), p.get("kind", "text"), p["text"])
                 for i, p in enumerate(passages)],
            )

    def passages(self, run_id: str, source_id: str | None = None) -> list[dict[str, Any]]:
        if source_id:
            return self.db.query("SELECT * FROM passages WHERE run_id=? AND source_id=? ORDER BY doc_id, idx", (run_id, source_id))
        return self.db.query("SELECT * FROM passages WHERE run_id=? ORDER BY doc_id, idx", (run_id,))

    # -------------------------------------------------------------- claims
    def upsert_claim(self, run_id: str, c: dict[str, Any]) -> bool:
        exists = self.db.scalar("SELECT 1 FROM claims WHERE run_id=? AND id=?", (run_id, c["id"]))
        cols = ["run_id", "id", "source_id", "doc_id", "text", "excerpt", "page", "section", "paragraph", "agent_id",
                "angle", "polarity", "hedged", "confidence", "verification", "evidence_basis", "metrics_json",
                "study_design", "population", "geography", "time_period", "qualifiers_json", "method_cues_json",
                "flags_json", "importance", "created_at"]
        vals = [run_id, c["id"], c["source_id"], c.get("doc_id"), c["text"], c.get("excerpt"), c.get("page"),
                c.get("section"), c.get("paragraph"), c.get("agent_id"), c.get("angle"), c.get("polarity"),
                int(bool(c.get("hedged"))), c.get("confidence"), c.get("verification", "unverified"),
                c.get("evidence_basis"), dumps(c.get("metrics") or []), c.get("study_design"), c.get("population"),
                c.get("geography"), c.get("time_period"), dumps(c.get("qualifiers") or []),
                dumps(c.get("method_cues") or []), dumps(c.get("flags") or []), c.get("importance", 0.0), now_iso()]
        if exists:
            return False
        self.db.execute(f"INSERT INTO claims({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
        return True

    def update_claim(self, run_id: str, claim_id: str, **fields: Any) -> None:
        for k in list(fields):
            if k in ("flags", "assessment", "metrics", "qualifiers"):
                fields[f"{k}_json"] = dumps(fields.pop(k))
        sets = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE claims SET {sets} WHERE run_id=? AND id=?", (*fields.values(), run_id, claim_id))

    def claims(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM claims WHERE run_id=? ORDER BY importance DESC, created_at", (run_id,))]

    def claim(self, run_id: str, claim_id: str) -> dict[str, Any] | None:
        return decode(self.db.query_one("SELECT * FROM claims WHERE run_id=? AND id=?", (run_id, claim_id)))

    def log_verification(self, run_id: str, claim_id: str, agent_id: str, old: str, new: str, reason: str) -> None:
        self.db.execute(
            "INSERT INTO verification_log(run_id, claim_id, agent_id, old_status, new_status, reason, ts) VALUES (?,?,?,?,?,?,?)",
            (run_id, claim_id, agent_id, old, new, reason, now_iso()),
        )

    def verification_log(self, run_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM verification_log WHERE run_id=? ORDER BY id", (run_id,))

    # ------------------------------------------------- entities & relations
    def upsert_entity(self, run_id: str, entity_id: str, name: str, type_: str, add_mentions: int = 1) -> None:
        self.db.execute(
            """INSERT INTO entities(run_id, id, name, type, mentions) VALUES (?,?,?,?,?)
               ON CONFLICT(run_id, id) DO UPDATE SET mentions=mentions+excluded.mentions""",
            (run_id, entity_id, name, type_, add_mentions),
        )

    def add_entity_mention(self, run_id: str, entity_id: str, source_id: str, claim_id: str | None) -> None:
        self.db.execute("INSERT OR IGNORE INTO entity_mentions(run_id, entity_id, source_id, claim_id) VALUES (?,?,?,?)",
                        (run_id, entity_id, source_id, claim_id or ""))

    def entities(self, run_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM entities WHERE run_id=? ORDER BY mentions DESC", (run_id,))

    def entity_mentions(self, run_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM entity_mentions WHERE run_id=?", (run_id,))

    def upsert_relation(self, run_id: str, rel: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO relations(run_id, id, src, src_type, dst, dst_type, type, source_id, claim_id, weight)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (run_id, rel["id"], rel["src"], rel.get("src_type"), rel["dst"], rel.get("dst_type"), rel["type"],
             rel.get("source_id"), rel.get("claim_id"), rel.get("weight", 1.0)),
        )

    def relations(self, run_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM relations WHERE run_id=?", (run_id,))

    # ---------------------------------------------------------- contradictions
    def upsert_contradiction(self, run_id: str, c: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO contradictions(run_id, id, claim_a, claim_b, category, severity, similarity, genuine,
               resolution, debate_json, followup, detected_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, c["id"], c["claim_a"], c["claim_b"], c["category"], c["severity"], c.get("similarity"),
             c.get("genuine"), c.get("resolution"), dumps(c.get("debate") or {}), c.get("followup"),
             c.get("detected_by"), now_iso()),
        )

    def contradictions(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM contradictions WHERE run_id=? ORDER BY similarity DESC", (run_id,))]

    # --------------------------------------------------------------- gaps
    def upsert_gap(self, run_id: str, g: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT INTO gaps(run_id, id, angle, description, kind, status, priority, wave, round, followup_queries_json)
               VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(run_id, id) DO UPDATE SET status=excluded.status,
               priority=excluded.priority, followup_queries_json=excluded.followup_queries_json""",
            (run_id, g["id"], g.get("angle"), g["description"], g.get("kind"), g.get("status", "open"),
             g.get("priority", 0.0), g.get("wave"), g.get("round", 0), dumps(g.get("followup_queries") or [])),
        )

    def gaps(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM gaps WHERE run_id=? ORDER BY priority DESC", (run_id,))]

    # ------------------------------------------------------------ debates
    def add_debate(self, run_id: str, stage: int, stage_name: str, agent_id: str, subject: str, position: str,
                   content: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO debates(run_id, stage, stage_name, agent_id, subject, position, content_json, ts) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, stage, stage_name, agent_id, subject, position, dumps(content), now_iso()),
        )

    def debates(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM debates WHERE run_id=? ORDER BY id", (run_id,))]

    def clear_debates(self, run_id: str) -> None:
        self.db.execute("DELETE FROM debates WHERE run_id=?", (run_id,))

    # ------------------------------------------------------------ findings
    def upsert_finding(self, run_id: str, f: dict[str, Any]) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO findings(run_id, id, agent_id, angle, statement, kind, claim_ids_json, confidence,
               challenged, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (run_id, f["id"], f.get("agent_id"), f.get("angle"), f["statement"], f.get("kind"),
             dumps(f.get("claim_ids") or []), f.get("confidence"), int(f.get("challenged", 0)), f.get("status"), now_iso()),
        )

    def findings(self, run_id: str) -> list[dict[str, Any]]:
        return [decode(r) for r in self.db.query("SELECT * FROM findings WHERE run_id=? ORDER BY rowid", (run_id,))]

    # ------------------------------------------------------------ reports
    def add_report(self, run_id: str, kind: str, fmt: str, path: str) -> None:
        self.db.execute("DELETE FROM reports WHERE run_id=? AND kind=? AND format=?", (run_id, kind, fmt))
        self.db.execute("INSERT INTO reports(run_id, kind, format, path, created_at) VALUES (?,?,?,?,?)",
                        (run_id, kind, fmt, path, now_iso()))

    def reports(self, run_id: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM reports WHERE run_id=? ORDER BY id", (run_id,))

    # ---------------------------------------------------- provider status
    def provider_result(self, provider: str, ok: bool, status: str, error: str | None = None) -> None:
        ts = now_iso()
        if ok:
            self.db.execute(
                """INSERT INTO provider_status(provider, status, last_ok, ok_count) VALUES (?,?,?,1)
                   ON CONFLICT(provider) DO UPDATE SET status=excluded.status, last_ok=excluded.last_ok, ok_count=ok_count+1""",
                (provider, status, ts))
        else:
            self.db.execute(
                """INSERT INTO provider_status(provider, status, last_error, last_error_at, error_count) VALUES (?,?,?,?,1)
                   ON CONFLICT(provider) DO UPDATE SET status=excluded.status, last_error=excluded.last_error,
                   last_error_at=excluded.last_error_at, error_count=error_count+1""",
                (provider, status, (error or "")[:500], ts))

    def provider_statuses(self) -> list[dict[str, Any]]:
        return self.db.query("SELECT * FROM provider_status ORDER BY provider")

    # -------------------------------------------------------- statistics
    def run_counts(self, run_id: str) -> dict[str, int]:
        q = self.db.scalar
        return {
            "sources": q("SELECT COUNT(*) FROM sources WHERE run_id=?", (run_id,)) or 0,
            "documents": q("SELECT COUNT(*) FROM documents WHERE run_id=? AND status='ok'", (run_id,)) or 0,
            "claims": q("SELECT COUNT(*) FROM claims WHERE run_id=?", (run_id,)) or 0,
            "claims_verified": q("SELECT COUNT(*) FROM claims WHERE run_id=? AND verification IN ('verified','strongly_supported')", (run_id,)) or 0,
            "contradictions": q("SELECT COUNT(*) FROM contradictions WHERE run_id=?", (run_id,)) or 0,
            "entities": q("SELECT COUNT(*) FROM entities WHERE run_id=?", (run_id,)) or 0,
            "searches": q("SELECT COUNT(*) FROM searches WHERE run_id=?", (run_id,)) or 0,
            "gaps": q("SELECT COUNT(*) FROM gaps WHERE run_id=?", (run_id,)) or 0,
        }

    def global_stats(self) -> dict[str, Any]:
        q = self.db.scalar
        return {
            "projects": q("SELECT COUNT(*) FROM runs") or 0,
            "active": q("SELECT COUNT(*) FROM runs WHERE status IN ('running','paused')") or 0,
            "completed": q("SELECT COUNT(*) FROM runs WHERE status='completed'") or 0,
            "sources": q("SELECT COUNT(*) FROM sources") or 0,
            "documents": q("SELECT COUNT(*) FROM documents WHERE status='ok'") or 0,
            "claims": q("SELECT COUNT(*) FROM claims") or 0,
            "claims_verified": q("SELECT COUNT(*) FROM claims WHERE verification IN ('verified','strongly_supported')") or 0,
            "contradictions": q("SELECT COUNT(*) FROM contradictions") or 0,
            "active_agents": q("SELECT COUNT(*) FROM agent_states WHERE status='running'") or 0,
        }
