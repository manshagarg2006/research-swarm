"""GDELT DOC 2.0 news search (no key). Records exact publication timestamps."""

from __future__ import annotations

import re

from .base import SearchProvider, SearchResult


class GDELTProvider(SearchProvider):
    name = "gdelt"
    kind = "news"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        q = re.sub(r"[^\w\s\"-]", " ", query)
        words = q.split()
        if len(words) > 8:
            q = " ".join(words[:8])
        r = await self._get("https://api.gdeltproject.org/api/v2/doc/doc", params={
            "query": f"{q} sourcelang:english", "mode": "artlist", "format": "json", "maxrecords": min(limit, 50),
            "sort": "hybridrel", "timespan": "12m"})
        text = r.text.strip()
        if not text.startswith("{"):
            # GDELT returns plain-text errors (e.g. query too short / rate notice)
            if "limit" in text.lower():
                from .base import RateLimited
                raise RateLimited(f"gdelt: {text[:120]}")
            return []
        out = []
        for a in r.json().get("articles", []):
            sd = a.get("seendate", "")
            published = f"{sd[:4]}-{sd[4:6]}-{sd[6:8]}" if len(sd) >= 8 else None
            out.append(SearchResult(title=a.get("title", ""), url=a.get("url", ""), snippet="", provider=self.name,
                                    rank=len(out) + 1, published=published, result_type="news", pub_type="news",
                                    metadata={"source_country": a.get("sourcecountry"), "domain": a.get("domain"),
                                              "seendate": sd}))
        return out
