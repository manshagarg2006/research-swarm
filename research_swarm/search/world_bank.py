"""World Bank Documents & Reports API (no key): primary reports and working papers."""

from __future__ import annotations

from .base import SearchProvider, SearchResult


class WorldBankProvider(SearchProvider):
    name = "world_bank"
    kind = "government"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://search.worldbank.org/api/v2/wds", params={
            "format": "json", "qterm": query, "rows": min(limit, 50),
            "fl": "docdt,docty,display_title,pdfurl,url,abstracts,count,repnb,authors,lang"})
        docs = r.json().get("documents", {})
        out = []
        for key, d in docs.items():
            if key == "facets" or not isinstance(d, dict):
                continue
            abstract = d.get("abstracts", {}).get("cdata!") if isinstance(d.get("abstracts"), dict) else None
            authors = []
            if isinstance(d.get("authors"), dict):
                authors = [a.get("author", "") for a in d["authors"].values() if isinstance(a, dict)]
            docty = d.get("docty") or ""
            out.append(SearchResult(
                title=d.get("display_title", "") or "", url=d.get("url") or d.get("pdfurl") or "",
                snippet=(abstract or "")[:400], provider=self.name, rank=len(out) + 1,
                published=(d.get("docdt") or "")[:10] or None, authors=authors, result_type="government",
                pub_type="working_paper" if "working paper" in docty.lower() else "technical_report",
                abstract=abstract, oa_url=d.get("pdfurl"), metadata={"doc_type": docty, "report_no": d.get("repnb")}))
            if len(out) >= limit:
                break
        return out
