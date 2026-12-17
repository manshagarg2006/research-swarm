"""PubMed via NCBI E-utilities (esearch + esummary, no key)."""

from __future__ import annotations

from .base import SearchProvider, SearchResult
from .publication import classify_pub_type

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"


class PubMedProvider(SearchProvider):
    name = "pubmed"
    kind = "academic"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get(f"{EUTILS}/esearch.fcgi", params={"db": "pubmed", "term": query, "retmax": min(limit, 40),
                                                              "retmode": "json", "sort": "relevance", "tool": "research_swarm"})
        ids = r.json().get("esearchresult", {}).get("idlist", [])
        if not ids:
            return []
        s = await self._get(f"{EUTILS}/esummary.fcgi", params={"db": "pubmed", "id": ",".join(ids), "retmode": "json",
                                                               "tool": "research_swarm"})
        res = s.json().get("result", {})
        out = []
        for pmid in ids:
            d = res.get(pmid)
            if not d:
                continue
            doi = next((a["value"] for a in d.get("articleids", []) if a.get("idtype") == "doi"), None)
            pmc = next((a["value"] for a in d.get("articleids", []) if a.get("idtype") == "pmc"), None)
            types = d.get("pubtype", [])
            title = d.get("title", "")
            ptype = classify_pub_type(title, "review" if "Review" in types else ("article" if types else None),
                                      d.get("fulljournalname"), None, "pubmed")
            if "Meta-Analysis" in types:
                ptype = "meta_analysis"
            elif "Systematic Review" in types:
                ptype = "systematic_review"
            elif "Editorial" in types:
                ptype = "editorial"
            elif "Retracted Publication" in types:
                ptype = "retraction"
            out.append(SearchResult(
                title=title, url=f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", snippet="", provider=self.name,
                rank=len(out) + 1, published=d.get("sortpubdate", "")[:10].replace("/", "-") or None,
                authors=[a.get("name", "") for a in d.get("authors", [])], doi=doi, venue=d.get("fulljournalname"),
                result_type="academic", pub_type=ptype,
                oa_url=f"https://www.ncbi.nlm.nih.gov/pmc/articles/{pmc}/" if pmc else None,
                metadata={"pmid": pmid, "pubtypes": types}))
        return out
