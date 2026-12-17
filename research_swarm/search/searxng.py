"""Self-hosted SearXNG (JSON API). Also the permitted route to Google, Bing and Brave results."""

from __future__ import annotations

from .base import SearchProvider, SearchResult


def parse_searxng(data: dict, provider: str, limit: int) -> list[SearchResult]:
    out = []
    for item in data.get("results", [])[:limit]:
        out.append(SearchResult(
            title=item.get("title", ""), url=item.get("url", ""), snippet=item.get("content", "") or "",
            provider=provider, rank=len(out) + 1, published=(item.get("publishedDate") or None),
            result_type="news" if item.get("category") == "news" else "web",
            metadata={"engines": item.get("engines", [])}))
    return out


class SearXNGProvider(SearchProvider):
    name = "searxng"
    engines: str | None = None

    def base_url(self) -> str:
        return (self.config.get("search.searxng_url") or "").rstrip("/")

    def configured(self) -> tuple[bool, str]:
        if not self.base_url():
            return False, "search.searxng_url not set (self-hosted SearXNG instance required)"
        return True, ""

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        params = {"q": query, "format": "json", "safesearch": 0}
        if self.engines:
            params["engines"] = self.engines
        r = await self._get(f"{self.base_url()}/search", params=params)
        return parse_searxng(r.json(), self.name, limit)
