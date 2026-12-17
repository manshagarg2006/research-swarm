"""Europe PMC REST search (no key)."""

from __future__ import annotations

from .base import SearchProvider, SearchResult, strip_html
from .publication import classify_pub_type


class EuropePMCProvider(SearchProvider):
    name = "europe_pmc"
    kind = "academic"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://www.ebi.ac.uk/europepmc/webservices/rest/search", params={
            "query": query, "format": "json", "pageSize": min(limit, 50), "resultType": "core"})
        out = []
        for it in r.json().get("resultList", {}).get("result", []):
            abstract = strip_html(it.get("abstractText")) or None
            types = (it.get("pubTypeList") or {}).get("pubType", [])
            venue = (it.get("journalInfo") or {}).get("journal", {}).get("title")
            doi = it.get("doi")
            pmcid = it.get("pmcid")
            url = f"https://europepmc.org/article/{it.get('source')}/{it.get('id')}"
            ptype = classify_pub_type(it.get("title", ""), "review" if any("review" in t.lower() for t in types) else "article",
                                      venue, abstract, "europe_pmc")
            if it.get("source") == "PPR":
                ptype = "preprint"
            out.append(SearchResult(
                title=strip_html(it.get("title")), url=url, snippet=(abstract or "")[:400], provider=self.name,
                rank=len(out) + 1, published=it.get("firstPublicationDate"),
                year=int(it["pubYear"]) if str(it.get("pubYear", "")).isdigit() else None,
                authors=[a.strip() for a in (it.get("authorString") or "").split(",") if a.strip()][:30], doi=doi,
                venue=venue, result_type="academic", pub_type=ptype, abstract=abstract, citations=it.get("citedByCount"),
                oa_url=f"https://europepmc.org/articles/{pmcid}" if pmcid and it.get("isOpenAccess") == "Y" else None,
                metadata={"pubtypes": types, "source": it.get("source")}))
        return out
