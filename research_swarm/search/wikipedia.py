"""Wikipedia (MediaWiki Action API, no key)."""

from __future__ import annotations

from urllib.parse import quote

from .base import SearchProvider, SearchResult, strip_html


class WikipediaProvider(SearchProvider):
    name = "wikipedia"
    kind = "reference"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://en.wikipedia.org/w/api.php", params={
            "action": "query", "list": "search", "srsearch": query, "srlimit": min(limit, 20), "format": "json",
            "srprop": "snippet|timestamp"})
        out = []
        for item in r.json().get("query", {}).get("search", []):
            title = item["title"]
            out.append(SearchResult(title=title, url=f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                                    snippet=strip_html(item.get("snippet")), provider=self.name, rank=len(out) + 1,
                                    published=(item.get("timestamp") or "")[:10] or None, result_type="reference",
                                    pub_type="encyclopedia"))
        return out
