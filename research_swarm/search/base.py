"""Search provider interface and the normalised result record."""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from ..utils.canonicalization import canonicalize_url, domain_of, normalize_doi, source_key
from ..utils.retry import TransientError

# Provider statuses. Only "ok" and "empty" count as "searched" in coverage reports.
OK, EMPTY, UNCONFIGURED, UNAVAILABLE, RATE_LIMITED, BLOCKED, ERROR = (
    "ok", "empty", "unconfigured", "unavailable", "rate_limited", "blocked", "error")


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""
    provider: str = ""
    rank: int = 0
    published: str | None = None
    year: int | None = None
    authors: list[str] = field(default_factory=list)
    doi: str | None = None
    venue: str | None = None
    result_type: str = "web"           # web | academic | news | government | reference | dataset | filing
    pub_type: str | None = None        # peer_reviewed | preprint | review | ...
    abstract: str | None = None
    citations: int | None = None
    oa_url: str | None = None
    institutions: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_source(self, *, query: str, agent_id: str, angle: str) -> dict[str, Any]:
        """Normalise to a source record with full provenance."""
        doi = normalize_doi(self.doi) if self.doi else None
        url = self.url or (f"https://doi.org/{doi}" if doi else "")
        year = self.year
        if not year and self.published:
            m = re.match(r"(\d{4})", self.published)
            year = int(m.group(1)) if m else None
        return {
            "id": source_key(url, doi, self.title),
            "url": url,
            "canonical_url": canonicalize_url(url) if url else "",
            "domain": domain_of(url) if url else "",
            "title": (self.title or "").strip()[:500],
            "snippet": (self.snippet or "").strip()[:1500],
            "abstract": (self.abstract or None),
            "published": self.published,
            "year": year,
            "authors": self.authors[:30],
            "doi": doi,
            "venue": self.venue,
            "result_type": self.result_type,
            "pub_type": self.pub_type,
            "citations": self.citations,
            "oa_url": self.oa_url,
            "institutions": self.institutions[:20],
            "metadata": {**self.metadata, "provenance": {
                "provider": self.provider, "query": query, "rank": self.rank, "agent_id": agent_id, "angle": angle,
                "retrieved_at": datetime.now(UTC).isoformat(timespec="seconds")}},
        }

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ProviderResponse:
    provider: str
    status: str
    results: list[SearchResult] = field(default_factory=list)
    error: str | None = None
    cached: bool = False


class SearchProvider(ABC):
    name: str = "base"
    kind: str = "web"

    def __init__(self, client: httpx.AsyncClient, config: Any):
        self.client = client
        self.config = config

    def configured(self) -> tuple[bool, str]:
        """Return (usable, reason). Providers needing user setup override this."""
        return True, ""

    @abstractmethod
    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        """Return results or raise TransientError / ProviderBlocked / httpx errors."""

    async def _get(self, url: str, **kw: Any) -> httpx.Response:
        r = await self.client.get(url, **kw)
        return self._check(r)

    async def _post(self, url: str, **kw: Any) -> httpx.Response:
        r = await self.client.post(url, **kw)
        return self._check(r)

    def _check(self, r: httpx.Response) -> httpx.Response:
        if r.status_code == 429:
            ra = r.headers.get("retry-after")
            raise RateLimited(f"{self.name}: HTTP 429", float(ra) if ra and ra.isdigit() else None)
        if r.status_code in (403, 451):
            raise ProviderBlocked(f"{self.name}: access denied (HTTP {r.status_code})")
        if r.status_code >= 500:
            raise TransientError(f"{self.name}: HTTP {r.status_code}")
        r.raise_for_status()
        return r


class RateLimited(TransientError):
    pass


class ProviderBlocked(Exception):
    """CAPTCHA, bot challenge or access denied. Never retried or bypassed."""


def strip_html(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text)).strip()
