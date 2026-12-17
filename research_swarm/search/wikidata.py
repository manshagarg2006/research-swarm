"""Wikidata entity search (no key). Useful for entity disambiguation."""

from __future__ import annotations

from .base import SearchProvider, SearchResult


class WikidataProvider(SearchProvider):
    name = "wikidata"
    kind = "reference"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://www.wikidata.org/w/api.php", params={
            "action": "wbsearchentities", "search": query[:200], "language": "en", "limit": min(limit, 20), "format": "json"})
        out = []
        for item in r.json().get("search", []):
            out.append(SearchResult(title=item.get("label", item.get("id", "")),
                                    url=item.get("concepturi") or f"https://www.wikidata.org/wiki/{item.get('id')}",
                                    snippet=item.get("description", "") or "", provider=self.name, rank=len(out) + 1,
                                    result_type="reference", pub_type="knowledge_base",
                                    metadata={"wikidata_id": item.get("id")}))
        return out
