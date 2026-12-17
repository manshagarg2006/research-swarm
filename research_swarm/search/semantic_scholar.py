"""Semantic Scholar Graph API (unauthenticated shared pool; 429s are common and reported)."""

from __future__ import annotations

import os
from typing import Any

from .base import SearchProvider, SearchResult
from .publication import classify_pub_type

FIELDS = "title,abstract,year,venue,authors,externalIds,citationCount,influentialCitationCount,publicationTypes,openAccessPdf,url,publicationDate"


def parse_s2_paper(p: dict[str, Any], rank: int) -> SearchResult:
    ext = p.get("externalIds") or {}
    types = p.get("publicationTypes") or []
    abstract = p.get("abstract")
    return SearchResult(
        title=p.get("title") or "", url=p.get("url") or "", snippet=(abstract or "")[:400], provider="semantic_scholar",
        rank=rank, published=p.get("publicationDate"), year=p.get("year"),
        authors=[a.get("name", "") for a in p.get("authors") or []], doi=ext.get("DOI"), venue=p.get("venue") or None,
        result_type="academic", pub_type=classify_pub_type(p.get("title") or "", types[0] if types else None, p.get("venue"), abstract),
        abstract=abstract, citations=p.get("citationCount"), oa_url=(p.get("openAccessPdf") or {}).get("url"),
        metadata={"s2_id": p.get("paperId"), "influential_citations": p.get("influentialCitationCount")})


class SemanticScholarProvider(SearchProvider):
    name = "semantic_scholar"
    kind = "academic"
    base = "https://api.semanticscholar.org/graph/v1"

    def _headers(self) -> dict[str, str]:
        key = os.environ.get("S2_API_KEY")
        return {"x-api-key": key} if key else {}

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get(f"{self.base}/paper/search", params={"query": query, "limit": min(limit, 50), "fields": FIELDS},
                            headers=self._headers())
        return [parse_s2_paper(p, i + 1) for i, p in enumerate(r.json().get("data", []) or [])]

    async def references(self, paper_id: str, limit: int = 20) -> list[SearchResult]:
        r = await self._get(f"{self.base}/paper/{paper_id}/references", params={"limit": limit, "fields": FIELDS},
                            headers=self._headers())
        return [parse_s2_paper(x.get("citedPaper") or {}, i + 1) for i, x in enumerate(r.json().get("data", []) or [])
                if (x.get("citedPaper") or {}).get("title")]
