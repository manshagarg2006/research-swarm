"""Multi-provider search engine.

Isolates provider failures, applies per-provider rate limits, retries
transient errors with exponential backoff, caches responses, tracks provider
availability and records every search (including failures) so that coverage
reports state exactly what was searched. Blocked providers (CAPTCHA, 403) are
never retried or bypassed: they are switched off for the rest of the session.
"""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from ..storage.cache import Cache
from ..storage.repositories import Repository
from ..utils.logging import get_logger
from ..utils.rate_limiter import RateLimiterRegistry
from ..utils.retry import TransientError, retry_async
from .arxiv import ArxivProvider
from .base import (
    BLOCKED,
    EMPTY,
    ERROR,
    OK,
    RATE_LIMITED,
    UNAVAILABLE,
    UNCONFIGURED,
    ProviderBlocked,
    ProviderResponse,
    RateLimited,
    SearchProvider,
    SearchResult,
)
from .bing import BingProvider
from .brave import BraveProvider
from .crossref import CrossrefProvider
from .doaj import DOAJProvider
from .duckduckgo import DuckDuckGoProvider
from .europe_pmc import EuropePMCProvider
from .federal_register import FederalRegisterProvider
from .gdelt import GDELTProvider
from .google import GoogleProvider
from .openalex import OpenAlexProvider
from .pubmed import PubMedProvider
from .searxng import SearXNGProvider
from .sec_edgar import SECEdgarProvider
from .semantic_scholar import SemanticScholarProvider
from .wikidata import WikidataProvider
from .wikipedia import WikipediaProvider
from .world_bank import WorldBankProvider

log = get_logger(__name__)

PROVIDER_CLASSES: dict[str, type[SearchProvider]] = {
    c.name: c for c in (DuckDuckGoProvider, SearXNGProvider, GoogleProvider, BingProvider, BraveProvider,
                        WikipediaProvider, WikidataProvider, OpenAlexProvider, CrossrefProvider, ArxivProvider,
                        SemanticScholarProvider, PubMedProvider, EuropePMCProvider, DOAJProvider, GDELTProvider,
                        FederalRegisterProvider, WorldBankProvider, SECEdgarProvider)
}

STOP = set("the a an of in on for to and or is are was were be by with from at as that this these those what which how why "
           "into their its it can will".split())


def terms(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if w not in STOP and len(w) > 2}


def relevance(topic: str, angle: str, title: str, snippet: str) -> float:
    """Lexical relevance of a result to the topic and angle (0-1)."""
    t = terms(topic) | terms(angle)
    if not t:
        return 0.0
    doc = terms(title) | terms(snippet)
    title_hits = len(t & terms(title)) / len(t)
    body_hits = len(t & doc) / len(t)
    return round(min(1.0, 0.6 * body_hits + 0.4 * title_hits), 3)


class SearchEngine:
    def __init__(self, config: Any, repo: Repository, cache: Cache, *, transport: httpx.AsyncBaseTransport | None = None,
                 offline: bool = False):
        self.config = config
        self.repo = repo
        self.cache = cache
        self.offline = offline
        self.limiters = RateLimiterRegistry()
        self.client = httpx.AsyncClient(
            timeout=float(config.get("search.request_timeout_seconds", 20)), follow_redirects=True,
            headers={"User-Agent": config.user_agent(), "Accept-Language": "en"}, transport=transport)
        self.providers: dict[str, SearchProvider] = {}
        for name, cls in PROVIDER_CLASSES.items():
            spec = config.provider(name)
            if spec.get("enabled", True):
                self.providers[name] = cls(self.client, config)
        self.session_status: dict[str, str] = {}
        self.ttl = float(config.get("search.cache_ttl_hours", 72)) * 3600
        self.max_retries = int(config.get("search.max_retries", 2))
        # >1 loosens client-side rate limits; only for offline tests against mocks.
        self.rate_multiplier = float(config.get("search.rate_limit_multiplier", 1.0))

    async def close(self) -> None:
        await self.client.aclose()

    def availability(self) -> dict[str, dict[str, Any]]:
        out = {}
        for name, p in self.providers.items():
            ok, reason = p.configured()
            spec = self.config.provider(name)
            out[name] = {"kind": spec.get("kind", p.kind), "configured": ok, "reason": reason,
                         "session_status": self.session_status.get(name, "unused" if ok else UNCONFIGURED),
                         "access": spec.get("access"), "rate_per_minute": spec.get("rate_per_minute"),
                         "terms": spec.get("terms")}
        return out

    def usable(self, name: str) -> bool:
        p = self.providers.get(name)
        if not p or self.offline:
            return False
        if self.session_status.get(name) in (BLOCKED, UNAVAILABLE):
            return False
        return p.configured()[0]

    async def search(self, provider: str, query: str, limit: int | None = None, **kw: Any) -> ProviderResponse:
        limit = limit or int(self.config.get("search.results_per_query", 10))
        p = self.providers.get(provider)
        if p is None:
            return ProviderResponse(provider, UNAVAILABLE, error="provider disabled or unknown")
        ok, reason = p.configured()
        if not ok:
            self.session_status[provider] = UNCONFIGURED
            return ProviderResponse(provider, UNCONFIGURED, error=reason)
        if self.session_status.get(provider) in (BLOCKED, UNAVAILABLE):
            return ProviderResponse(provider, self.session_status[provider], error="disabled for this session after earlier failure")
        key = self.cache.make_key("search", provider, query, limit, kw)
        cached = self.cache.get(key)
        if cached is not None:
            return ProviderResponse(provider, OK if cached else EMPTY, [SearchResult(**r) for r in cached], cached=True)
        if self.offline:
            return ProviderResponse(provider, UNAVAILABLE, error="offline mode")
        spec = self.config.provider(provider)
        limiter = self.limiters.get(provider, float(spec.get("rate_per_minute", 20)) * self.rate_multiplier)

        async def call() -> list[SearchResult]:
            await limiter.acquire()
            try:
                return await p.search(query, limit, **kw)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                raise TransientError(f"{provider}: {exc.__class__.__name__}") from exc

        try:
            results = await retry_async(call, attempts=self.max_retries + 1, base_delay=2.0 if self.rate_multiplier <= 1 else 0.01)
        except ProviderBlocked as exc:
            self.session_status[provider] = BLOCKED
            self.repo.provider_result(provider, False, BLOCKED, str(exc))
            return ProviderResponse(provider, BLOCKED, error=str(exc))
        except RateLimited as exc:
            self.repo.provider_result(provider, False, RATE_LIMITED, str(exc))
            self.session_status[provider] = RATE_LIMITED
            return ProviderResponse(provider, RATE_LIMITED, error=str(exc))
        except TransientError as exc:
            self.repo.provider_result(provider, False, ERROR, str(exc))
            self._count_failure(provider)
            return ProviderResponse(provider, ERROR, error=str(exc))
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            msg = f"{exc.__class__.__name__}: {str(exc)[:200]}"
            self.repo.provider_result(provider, False, ERROR, msg)
            self._count_failure(provider)
            return ProviderResponse(provider, ERROR, error=msg)
        for r in results:
            r.provider = r.provider or provider
        self.cache.set(key, [r.as_dict() for r in results], self.ttl)
        self.session_status[provider] = OK
        self.repo.provider_result(provider, True, OK)
        return ProviderResponse(provider, OK if results else EMPTY, results)

    def _count_failure(self, provider: str) -> None:
        n = getattr(self, "_failures", {})
        n[provider] = n.get(provider, 0) + 1
        self._failures = n
        if n[provider] >= 4:
            self.session_status[provider] = UNAVAILABLE
            log.warning("provider %s marked unavailable for this session after repeated failures", provider)

    async def search_and_record(self, run_id: str, provider: str, query: str, *, agent_id: str, angle: str,
                                topic: str, query_type: str = "broad", limit: int | None = None, **kw: Any
                                ) -> tuple[ProviderResponse, list[dict[str, Any]], int]:
        """Search, normalise, deduplicate and store sources with full provenance.

        Returns (response, source records, number of new sources).
        """
        t0 = time.monotonic()
        resp = await self.search(provider, query, limit, **kw)
        records, new = [], 0
        for r in resp.results:
            if not r.url and not r.doi:
                continue
            rec = r.to_source(query=query, agent_id=agent_id, angle=angle)
            rec["relevance"] = relevance(topic, angle, rec["title"], rec.get("abstract") or rec["snippet"])
            if self.repo.upsert_source(run_id, rec):
                new += 1
            self.repo.add_source_hit(run_id, rec["id"], provider, query, r.rank, agent_id, angle)
            records.append(rec)
        self.repo.log_search(run_id, agent_id=agent_id, provider=provider, query=query, angle=angle, query_type=query_type,
                             status=resp.status, n_results=len(records), new_sources=new, error=resp.error,
                             cached=resp.cached, elapsed_ms=int((time.monotonic() - t0) * 1000))
        return resp, records, new

    def coverage(self, run_id: str) -> dict[str, Any]:
        rows = self.repo.searches(run_id)
        by: dict[str, dict[str, int]] = {}
        for r in rows:
            d = by.setdefault(r["provider"], {})
            d[r["status"]] = d.get(r["status"], 0) + 1
            d["results"] = d.get("results", 0) + (r["n_results"] or 0)
        searched = sorted(p for p, d in by.items() if d.get(OK, 0) + d.get(EMPTY, 0) > 0)
        return {"by_provider": by, "searched": searched,
                "not_searched": sorted(p for p in by if p not in searched),
                "never_attempted": sorted(set(self.providers) - set(by))}
