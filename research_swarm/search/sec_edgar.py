"""SEC EDGAR full-text search (no key; SEC requires a descriptive User-Agent)."""

from __future__ import annotations

from .base import SearchProvider, SearchResult


class SECEdgarProvider(SearchProvider):
    name = "sec_edgar"
    kind = "government"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://efts.sec.gov/LATEST/search-index", params={"q": f'"{query}"' if " " in query and len(query) < 60 else query})
        out = []
        for h in r.json().get("hits", {}).get("hits", [])[:limit]:
            s = h.get("_source", {})
            adsh = (h.get("_id") or "").split(":")[0]
            ciks = s.get("ciks") or []
            fname = (h.get("_id") or "").split(":")[-1]
            url = ""
            if ciks and adsh:
                url = f"https://www.sec.gov/Archives/edgar/data/{int(ciks[0])}/{adsh.replace('-', '')}/{fname}"
            names = s.get("display_names") or []
            out.append(SearchResult(
                title=f"{s.get('form', 'Filing')}: {names[0] if names else 'unknown filer'} ({s.get('file_date', '')})",
                url=url, snippet=s.get("file_description") or "", provider=self.name, rank=len(out) + 1,
                published=s.get("file_date"), result_type="filing", pub_type="regulatory_filing",
                metadata={"form": s.get("form"), "ciks": ciks, "filers": names, "period": s.get("period_ending")}))
        return out
