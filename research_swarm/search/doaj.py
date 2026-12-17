"""Directory of Open Access Journals article search (no key)."""

from __future__ import annotations

from urllib.parse import quote

from .base import SearchProvider, SearchResult


class DOAJProvider(SearchProvider):
    name = "doaj"
    kind = "academic"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get(f"https://doaj.org/api/search/articles/{quote(query)}", params={"pageSize": min(limit, 50)})
        out = []
        for it in r.json().get("results", []):
            b = it.get("bibjson", {})
            doi = next((i.get("id") for i in b.get("identifier", []) if i.get("type", "").lower() == "doi"), None)
            link = next((lk.get("url") for lk in b.get("link", []) if lk.get("url")), None)
            out.append(SearchResult(
                title=b.get("title", ""), url=link or (f"https://doi.org/{doi}" if doi else ""),
                snippet=(b.get("abstract") or "")[:400], provider=self.name, rank=len(out) + 1,
                year=int(b["year"]) if str(b.get("year", "")).isdigit() else None,
                authors=[a.get("name", "") for a in b.get("author", [])], doi=doi,
                venue=(b.get("journal") or {}).get("title"), result_type="academic", pub_type="peer_reviewed",
                abstract=b.get("abstract"), oa_url=link))
        return out
