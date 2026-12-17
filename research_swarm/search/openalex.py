"""OpenAlex works search (no key required; optional free key via OPENALEX_API_KEY)."""

from __future__ import annotations

import os
from typing import Any

from .base import SearchProvider, SearchResult
from .publication import classify_pub_type, reconstruct_abstract


def parse_openalex_work(w: dict[str, Any], rank: int) -> SearchResult:
    loc = w.get("primary_location") or {}
    src = loc.get("source") or {}
    oa = w.get("open_access") or {}
    best = w.get("best_oa_location") or {}
    doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
    abstract = reconstruct_abstract(w.get("abstract_inverted_index"))
    authors = [a.get("author", {}).get("display_name", "") for a in (w.get("authorships") or [])]
    insts = sorted({i.get("display_name", "") for a in (w.get("authorships") or []) for i in (a.get("institutions") or [])
                    if i.get("display_name")})
    venue = src.get("display_name")
    url = loc.get("landing_page_url") or (f"https://doi.org/{doi}" if doi else w.get("id", ""))
    return SearchResult(
        title=w.get("display_name") or w.get("title") or "", url=url, snippet=(abstract or "")[:400],
        provider="openalex", rank=rank, published=w.get("publication_date"), year=w.get("publication_year"),
        authors=[a for a in authors if a], doi=doi, venue=venue, result_type="academic",
        pub_type=classify_pub_type(w.get("display_name") or "", w.get("type_crossref") or w.get("type"), venue, abstract),
        abstract=abstract, citations=w.get("cited_by_count"), oa_url=best.get("pdf_url") or oa.get("oa_url"),
        institutions=insts,
        metadata={"openalex_id": w.get("id"), "is_oa": oa.get("is_oa"), "referenced_works": (w.get("referenced_works") or [])[:25],
                  "concepts": [c.get("display_name") for c in (w.get("concepts") or [])[:6]],
                  "is_retracted": w.get("is_retracted", False)},
    )


class OpenAlexProvider(SearchProvider):
    name = "openalex"
    kind = "academic"
    base = "https://api.openalex.org"

    def _params(self, extra: dict[str, Any]) -> dict[str, Any]:
        p = dict(extra)
        if os.environ.get("OPENALEX_API_KEY"):
            p["api_key"] = os.environ["OPENALEX_API_KEY"]
        email = self.config.get("app.contact_email")
        if email:
            p["mailto"] = email
        return p

    async def search(self, query: str, limit: int = 10, filters: str | None = None, sort: str | None = None) -> list[SearchResult]:
        params = {"search": query, "per-page": min(limit, 50)}
        if filters:
            params["filter"] = filters
        if sort:
            params["sort"] = sort
        r = await self._get(f"{self.base}/works", params=self._params(params))
        return [parse_openalex_work(w, i + 1) for i, w in enumerate(r.json().get("results", []))]

    async def works_by_ids(self, openalex_ids: list[str]) -> list[SearchResult]:
        ids = [i.rsplit("/", 1)[-1] for i in openalex_ids if i][:50]
        if not ids:
            return []
        r = await self._get(f"{self.base}/works", params=self._params({"filter": "openalex:" + "|".join(ids), "per-page": 50}))
        return [parse_openalex_work(w, i + 1) for i, w in enumerate(r.json().get("results", []))]

    async def cited_by(self, openalex_id: str, limit: int = 10) -> list[SearchResult]:
        wid = openalex_id.rsplit("/", 1)[-1]
        r = await self._get(f"{self.base}/works", params=self._params({"filter": f"cites:{wid}", "per-page": limit,
                                                                       "sort": "cited_by_count:desc"}))
        return [parse_openalex_work(w, i + 1) for i, w in enumerate(r.json().get("results", []))]
