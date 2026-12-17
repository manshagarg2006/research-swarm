"""Google results through permitted routes only.

1. Google Programmable Search JSON API with the user's own free-tier key
   (GOOGLE_CSE_KEY + GOOGLE_CSE_CX), 100 queries/day free.
2. Otherwise the user's SearXNG instance with ``engines=google``.
google.com result pages are never scraped.
"""

from __future__ import annotations

import os

from .base import SearchResult
from .searxng import SearXNGProvider


class GoogleProvider(SearXNGProvider):
    name = "google"
    engines = "google"

    def configured(self) -> tuple[bool, str]:
        if os.environ.get("GOOGLE_CSE_KEY") and os.environ.get("GOOGLE_CSE_CX"):
            return True, ""
        ok, _ = super().configured()
        if ok:
            return True, ""
        return False, "needs SearXNG (search.searxng_url) or GOOGLE_CSE_KEY + GOOGLE_CSE_CX"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        key, cx = os.environ.get("GOOGLE_CSE_KEY"), os.environ.get("GOOGLE_CSE_CX")
        if not (key and cx):
            return await super().search(query, limit)
        r = await self._get("https://www.googleapis.com/customsearch/v1",
                            params={"key": key, "cx": cx, "q": query, "num": min(limit, 10)})
        out = []
        for item in r.json().get("items", []):
            out.append(SearchResult(title=item.get("title", ""), url=item.get("link", ""),
                                    snippet=item.get("snippet", ""), provider=self.name, rank=len(out) + 1))
        return out
