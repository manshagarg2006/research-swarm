"""Crossref works search and DOI lookup (no key)."""

from __future__ import annotations

from typing import Any

from .base import SearchProvider, SearchResult, strip_html
from .publication import classify_pub_type


def parse_crossref_item(it: dict[str, Any], rank: int) -> SearchResult:
    title = (it.get("title") or [""])[0]
    venue = (it.get("container-title") or [None])[0]
    parts = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
    year = parts[0] if parts and parts[0] else None
    published = "-".join(f"{p:02d}" if i else str(p) for i, p in enumerate(parts) if p) if year else None
    authors = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in it.get("author", [])]
    abstract = strip_html(it.get("abstract")) or None
    doi = it.get("DOI")
    return SearchResult(
        title=title, url=it.get("URL") or (f"https://doi.org/{doi}" if doi else ""), snippet=(abstract or "")[:400],
        provider="crossref", rank=rank, published=published, year=year, authors=[a for a in authors if a], doi=doi,
        venue=venue, result_type="academic", pub_type=classify_pub_type(title, it.get("type"), venue, abstract),
        abstract=abstract, citations=it.get("is-referenced-by-count"),
        metadata={"crossref_type": it.get("type"), "publisher": it.get("publisher"),
                  "funders": [f.get("name") for f in it.get("funder", [])][:10],
                  "update_to": [u.get("type") for u in it.get("update-to", [])] if it.get("update-to") else []},
    )


class CrossrefProvider(SearchProvider):
    name = "crossref"
    kind = "academic"

    def _params(self, p: dict[str, Any]) -> dict[str, Any]:
        email = self.config.get("app.contact_email")
        return {**p, "mailto": email} if email else p

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://api.crossref.org/works", params=self._params({
            "query": query, "rows": min(limit, 40),
            "select": "DOI,title,author,issued,container-title,type,abstract,is-referenced-by-count,URL,publisher,funder"}))
        return [parse_crossref_item(it, i + 1) for i, it in enumerate(r.json().get("message", {}).get("items", []))]

    async def lookup_doi(self, doi: str) -> SearchResult | None:
        r = await self.client.get(f"https://api.crossref.org/works/{doi}", params=self._params({}))
        if r.status_code == 404:
            return None
        self._check(r)
        return parse_crossref_item(r.json().get("message", {}), 1)
