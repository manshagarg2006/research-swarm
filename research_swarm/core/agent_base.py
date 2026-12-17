"""Agent base class.

Every agent has: a spec from config/agents.yaml (identity, department,
instruction, tool permissions), access to shared state via ``RunContext``, its
own task memory (persisted in agent_states.memory_json), structured results
with provenance, confidence and uncertainty, error handling and status
reporting, and a ``challenge`` hook used by the peer-review courtroom.
"""

from __future__ import annotations

import asyncio
import time
import traceback
from typing import Any

from ..ingestion.document_parser import parse_document
from ..intelligence import claim_extractor
from ..intelligence.query_builder import build_queries
from ..utils.canonicalization import independence_key, stable_id
from ..utils.deduplication import content_hash, near_duplicate
from ..utils.logging import get_logger
from .state_manager import RunContext
from .task_manager import Task

log = get_logger(__name__)


class PermissionDenied(Exception):
    pass


def result(summary: str, *, outputs: dict[str, Any] | None = None, provenance: list[str] | None = None,
           confidence: str = "moderate", uncertainty: str = "", errors: list[str] | None = None) -> dict[str, Any]:
    return {"summary": summary, "outputs": outputs or {}, "provenance": sorted(set(provenance or []))[:200],
            "confidence": confidence, "uncertainty": uncertainty, "errors": errors or []}


class AgentBase:
    query_style: str = "broad"
    providers: tuple[str, ...] = ()

    def __init__(self, spec: dict[str, Any], ctx: RunContext):
        self.spec = spec
        self.ctx = ctx
        self.id: str = spec["id"]
        self.name: str = spec["name"]
        self.department: str = spec.get("department", "")
        self.instruction: str = spec.get("instruction", "")
        self.tools: list[str] = list(spec.get("tools", []))
        self.dynamic: bool = bool(spec.get("dynamic", False))
        self.errors: list[str] = []

    # ------------------------------------------------------------- lifecycle
    def register(self) -> None:
        self.ctx.repo.upsert_agent_state(self.ctx.run_id, self.id, name=self.name, department=self.department,
                                         dynamic=int(self.dynamic), status="idle", objective=self.instruction[:300])

    async def run(self, task: Task) -> dict[str, Any]:
        repo, rid = self.ctx.repo, self.ctx.run_id
        repo.upsert_agent_state(rid, self.id, status="running", current_task=f"{task.wave} (round {task.round})", progress=0.05)
        self.ctx.emit("agent", f"{self.name} started {task.wave}", agent_id=self.id, data={"wave": task.wave, "round": task.round})
        t0 = time.monotonic()
        try:
            out = await self.execute(task)
        except Exception as exc:  # noqa: BLE001 - isolate agent failures
            msg = f"{exc.__class__.__name__}: {exc}"
            log.debug("agent %s failed: %s", self.id, traceback.format_exc())
            repo.upsert_agent_state(rid, self.id, status="failed", last_error=msg[:500], current_query=None)
            repo.incr_agent(rid, self.id, errors=1)
            repo.append_agent_memory(rid, self.id, {"wave": task.wave, "round": task.round, "status": "failed", "error": msg[:300]})
            self.ctx.emit("error", f"{self.name} failed in {task.wave}: {msg[:200]}", agent_id=self.id)
            raise
        elapsed = time.monotonic() - t0
        row = repo.db.query_one("SELECT elapsed_seconds FROM agent_states WHERE run_id=? AND agent_id=?", (rid, self.id)) or {}
        repo.upsert_agent_state(rid, self.id, status="done", progress=1.0, current_query=None,
                                elapsed_seconds=round((row.get("elapsed_seconds") or 0) + elapsed, 2))
        repo.append_agent_memory(rid, self.id, {"wave": task.wave, "round": task.round, "status": "done",
                                                "summary": out.get("summary", "")[:400], "confidence": out.get("confidence"),
                                                "uncertainty": out.get("uncertainty", "")[:200]})
        self.ctx.emit("agent", f"{self.name}: {out.get('summary', '')[:220]}", agent_id=self.id,
                      data={"wave": task.wave, "seconds": round(elapsed, 1), "confidence": out.get("confidence")})
        return out

    async def execute(self, task: Task) -> dict[str, Any]:  # pragma: no cover - abstract
        raise NotImplementedError

    # ------------------------------------------------------------- utilities
    def can(self, tool: str) -> bool:
        return tool in self.tools or any(t.endswith(":*") and tool.startswith(t[:-1]) for t in self.tools)

    def progress(self, value: float, **fields: Any) -> None:
        self.ctx.repo.upsert_agent_state(self.ctx.run_id, self.id, progress=round(min(0.99, value), 2), **fields)

    def memory(self) -> list[dict[str, Any]]:
        row = self.ctx.repo.db.query_one("SELECT memory_json FROM agent_states WHERE run_id=? AND agent_id=?",
                                         (self.ctx.run_id, self.id))
        from ..storage.database import loads

        return loads((row or {}).get("memory_json"), []) or []

    def my_queries(self, angle: str, style: str | None = None, extra_terms: list[str] | None = None) -> list[dict[str, str]]:
        return build_queries(self.ctx.topic, angle, style or self.query_style, extra_terms=extra_terms)

    async def search(self, provider: str, query: str, *, angle: str, query_type: str = "broad", limit: int | None = None,
                     **kw: Any) -> tuple[str, list[dict[str, Any]], int]:
        """Permission- and budget-checked search. Returns (status, records, new_sources)."""
        if not self.can(f"search:{provider}"):
            raise PermissionDenied(f"{self.id} may not use search:{provider}")
        if not self.ctx.search.usable(provider):
            status = self.ctx.search.availability().get(provider, {}).get("session_status", "unavailable")
            return status, [], 0
        if self.ctx.repo.search_done(self.ctx.run_id, provider, query):
            return "duplicate_query", [], 0
        per_agent = int(self.ctx.mode_cfg.get("max_queries_per_agent", 4)) * max(1, len(self.ctx.angles) // 2 + 1)
        if not self.ctx.budget.can_query(self.id, per_agent):
            return "budget_exhausted", [], 0
        self.ctx.budget.use_query(self.id)
        self.progress(0.3, current_query=f"{provider}: {query}"[:300])
        self.ctx.emit("search", f"{provider}: {query}", agent_id=self.id, data={"provider": provider, "angle": angle, "type": query_type})
        resp, records, new = await self.ctx.search.search_and_record(
            self.ctx.run_id, provider, query, agent_id=self.id, angle=angle, topic=self.ctx.topic, query_type=query_type,
            limit=limit, **kw)
        if resp.status in ("ok", "empty"):
            self.ctx.repo.incr_agent(self.ctx.run_id, self.id, sources_found=new)
            etype = "academic" if any(r.get("result_type") == "academic" for r in records) else "search_result"
            self.ctx.emit(etype, f"{provider} returned {len(records)} results ({new} new){' [cache]' if resp.cached else ''}",
                          agent_id=self.id, data={"provider": provider, "query": query, "n": len(records), "new": new})
        else:
            self.ctx.emit("error", f"{provider} {resp.status}: {(resp.error or '')[:160]}", agent_id=self.id,
                          data={"provider": provider, "status": resp.status})
        return resp.status, records, new

    async def search_many(self, plan: list[tuple[str, dict[str, str], str]]) -> dict[str, Any]:
        """Run (provider, query, angle) searches concurrently across providers, sequentially per provider."""
        by_provider: dict[str, list[tuple[dict[str, str], str]]] = {}
        for provider, q, angle in plan:
            by_provider.setdefault(provider, []).append((q, angle))
        stats = {"queries": 0, "results": 0, "new_sources": 0, "statuses": {}, "source_ids": []}

        async def run_provider(provider: str, items: list[tuple[dict[str, str], str]]) -> None:
            for q, angle in items:
                status, recs, new = await self.search(provider, q["q"], angle=angle, query_type=q.get("type", "broad"))
                stats["statuses"][f"{provider}:{status}"] = stats["statuses"].get(f"{provider}:{status}", 0) + 1
                if status in ("ok", "empty"):
                    stats["queries"] += 1
                    stats["results"] += len(recs)
                    stats["new_sources"] += new
                    stats["source_ids"].extend(r["id"] for r in recs)
                elif status in ("blocked", "unconfigured", "unavailable", "budget_exhausted", "rate_limited"):
                    break

        await asyncio.gather(*(run_provider(p, items) for p, items in by_provider.items()))
        return stats

    # --------------------------------------------------------------- ingestion
    def angle_for_source(self, source_id: str) -> str:
        hits = self.ctx.repo.source_hits(self.ctx.run_id, source_id)
        angles = [h["angle"] for h in hits if h.get("angle")]
        if angles:
            return max(set(angles), key=angles.count)
        return self.ctx.angles[0] if self.ctx.angles else "general"

    def discovered_by(self, source_id: str) -> list[str]:
        return sorted({h["agent_id"] for h in self.ctx.repo.source_hits(self.ctx.run_id, source_id) if h.get("agent_id")})

    async def harvest(self, sources: list[dict[str, Any]], max_docs: int) -> dict[str, Any]:
        """Fetch, validate, extract and index documents for ``sources``; extract claims from them."""
        stats = {"attempted": 0, "ok": 0, "failed": 0, "duplicates": 0, "claims": 0, "statuses": {}}
        existing_hashes = {d["sha256"]: d["id"] for d in self.ctx.repo.documents(self.ctx.run_id) if d.get("sha256")}

        async def one(src: dict[str, Any]) -> None:
            if not self.ctx.budget.can_fetch():
                return
            self.ctx.budget.documents_used += 1
            url = src.get("oa_url") or src.get("url")
            if not url:
                return
            stats["attempted"] += 1
            doc_id = stable_id(src["id"], url, prefix="doc_")
            async with self.ctx.fetch_sem:
                self.progress(0.5, current_query=f"fetch {url}"[:300])
                self.ctx.emit("download", f"fetching {url[:150]}", agent_id=self.id, data={"source_id": src["id"]})
                fr = await self.ctx.fetcher.fetch(url)
                if fr.status != "ok" and src.get("oa_url") and src.get("url") and src["url"] != url:
                    fr = await self.ctx.fetcher.fetch(src["url"])
            stats["statuses"][fr.status] = stats["statuses"].get(fr.status, 0) + 1
            if fr.status != "ok":
                stats["failed"] += 1
                self.ctx.repo.upsert_document(self.ctx.run_id, {"id": doc_id, "source_id": src["id"], "url": url,
                                                                "status": fr.status, "error": fr.error})
                self.ctx.repo.update_source(self.ctx.run_id, src["id"], full_text_status=fr.status)
                self.ctx.emit("download", f"not retrieved ({fr.status}): {(fr.error or '')[:120]}", agent_id=self.id,
                              data={"source_id": src["id"], "status": fr.status})
                return
            parsed = await asyncio.to_thread(parse_document, fr.content, fr.kind or "txt", fr.final_url or url,
                                             ocr=bool(self.ctx.config.get("ingestion.ocr_enabled", True)),
                                             max_chars=int(self.ctx.config.get("security.max_text_chars_per_document", 400000)))
            full = "\n\n".join(p["text"] for p in parsed["passages"])
            digest = content_hash(full) if full else None
            dup_of = existing_hashes.get(digest) if digest else None
            if not dup_of and full:
                for other in self.ctx.repo.db.query(
                        "SELECT d.id, d.title FROM documents d WHERE d.run_id=? AND d.status='ok' AND d.title=? AND d.id!=?",
                        (self.ctx.run_id, parsed.get("title") or "", doc_id))[:3]:
                    other_text = " ".join(p["text"] for p in self.ctx.repo.db.query(
                        "SELECT text FROM passages WHERE run_id=? AND doc_id=? LIMIT 40", (self.ctx.run_id, other["id"])))
                    if near_duplicate(full[:20000], other_text[:20000], 0.6):
                        dup_of = other["id"]
            status = "ok" if parsed["passages"] else "empty"
            meta = {**parsed.get("metadata", {}), "warnings": parsed.get("warnings", []), "dois": parsed.get("dois", [])[:30],
                    "references": parsed.get("references", [])[:150], "char_count": parsed.get("char_count"),
                    "redirects": fr.redirects, "fetch_seconds": fr.elapsed}
            self.ctx.repo.upsert_document(self.ctx.run_id, {
                "id": doc_id, "source_id": src["id"], "url": url, "final_url": fr.final_url, "mime": fr.mime or fr.kind,
                "size_bytes": len(fr.content), "pages": parsed.get("pages"), "sha256": digest, "status": status,
                "extractor": parsed.get("extractor"), "title": parsed.get("title"), "metadata": meta,
                "injection_flags": parsed.get("injection_flags"), "duplicate_of": dup_of})
            if digest:
                existing_hashes.setdefault(digest, doc_id)
            if status != "ok":
                stats["failed"] += 1
                self.ctx.repo.update_source(self.ctx.run_id, src["id"], full_text_status="empty")
                return
            if dup_of:
                stats["duplicates"] += 1
            self.ctx.repo.replace_passages(self.ctx.run_id, doc_id, src["id"], parsed["passages"])
            upd: dict[str, Any] = {"full_text_status": "ok"}
            m = parsed.get("metadata") or {}
            if m.get("published") and not src.get("published"):
                upd["published"] = m["published"]
                if str(m["published"])[:4].isdigit():
                    upd["year"] = int(str(m["published"])[:4])
            if m.get("doi") and not src.get("doi"):
                upd["doi"] = m["doi"]
            if m.get("authors") and not src.get("authors"):
                from ..storage.database import dumps

                upd["authors_json"] = dumps(m["authors"][:20])
            self.ctx.repo.update_source(self.ctx.run_id, src["id"], **upd)
            stats["ok"] += 1
            if parsed.get("injection_flags"):
                self.ctx.emit("extraction", f"prompt-injection-like text found and neutralised in {url[:100]}",
                              agent_id=self.id, data={"flags": parsed["injection_flags"][:3]})
            self.ctx.emit("extraction", f"extracted {len(parsed['passages'])} passages ({parsed.get('extractor')}, "
                          f"{parsed.get('pages') or '-'} pages) from {url[:120]}", agent_id=self.id,
                          data={"source_id": src["id"], "doc_id": doc_id, "warnings": parsed.get("warnings", [])[:3]})
            if not dup_of:
                stats["claims"] += self.extract_claims_from_doc(src, doc_id, parsed["passages"])

        await asyncio.gather(*(one(s) for s in sources[:max_docs]))
        return stats

    def extract_claims_from_doc(self, src: dict[str, Any], doc_id: str, passages: list[dict[str, Any]],
                                agent_id: str = "claim_extractor") -> int:
        angle = self.angle_for_source(src["id"])
        claims = claim_extractor.extract_from_passages(passages, source=src, basis="full_text", agent_id=agent_id,
                                                       angle=angle, topic=self.ctx.topic, doc_id=doc_id, max_claims=25)
        return self.store_claims(claims, src["id"], agent_id)

    def store_claims(self, claims: list[dict[str, Any]], source_id: str, agent_id: str) -> int:
        disc = self.discovered_by(source_id)
        new = 0
        for c in claims:
            c["flags"] = list(c.get("flags") or []) + [f"source_discovered_by:{a}" for a in disc]
            if self.ctx.repo.upsert_claim(self.ctx.run_id, c):
                new += 1
        if new:
            self.ctx.repo.incr_agent(self.ctx.run_id, agent_id, claims_extracted=new)
            self.ctx.emit("claims", f"{new} claims extracted from {source_id}", agent_id=agent_id,
                          data={"source_id": source_id, "n": new})
        return new

    # ----------------------------------------------------------- peer review
    def challenge(self, finding: dict[str, Any], claims: dict[str, dict[str, Any]],
                  sources: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        """Default challenge: evidence access and independence of the finding's support."""
        cids = [c for c in finding.get("claim_ids", []) if c in claims]
        if not cids:
            return {"by": self.id, "kind": "no_evidence", "text": "Finding cites no retrievable claims."}
        bases = [claims[c].get("evidence_basis") for c in cids]
        domains = {independence_key(sources.get(claims[c]["source_id"])) or claims[c]["source_id"] for c in cids}
        if all(b == "snippet" for b in bases):
            return {"by": self.id, "kind": "snippet_only", "text": "All supporting claims are search snippets; no full text was read."}
        if len(domains) == 1:
            return {"by": self.id, "kind": "single_source", "text": f"All support comes from one origin ({next(iter(domains))})."}
        return None
