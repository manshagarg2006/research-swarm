"""Brave Search: user's free-plan key (BRAVE_API_KEY) or SearXNG ``engines=brave``."""

from __future__ import annotations

import os

from .base import SearchResult
from .searxng import SearXNGProvider


class BraveProvider(SearXNGProvider):
    name = "brave"
    engines = "brave"

    def configured(self) -> tuple[bool, str]:
        if os.environ.get("BRAVE_API_KEY"):
            return True, ""
        ok, _ = super().configured()
        return (True, "") if ok else (False, "needs SearXNG (search.searxng_url) or a free-plan BRAVE_API_KEY")

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        key = os.environ.get("BRAVE_API_KEY")
        if not key:
            return await super().search(query, limit)
        r = await self._get("https://api.search.brave.com/res/v1/web/search", params={"q": query, "count": min(limit, 20)},
                            headers={"X-Subscription-Token": key, "Accept": "application/json"})
        out = []
        for item in (r.json().get("web") or {}).get("results", []):
            out.append(SearchResult(title=item.get("title", ""), url=item.get("url", ""),
                                    snippet=item.get("description", ""), provider=self.name, rank=len(out) + 1,
                                    published=item.get("page_age")))
        return out
