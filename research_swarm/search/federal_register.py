"""US Federal Register documents API (no key)."""

from __future__ import annotations

from .base import SearchProvider, SearchResult


class FederalRegisterProvider(SearchProvider):
    name = "federal_register"
    kind = "government"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._get("https://www.federalregister.gov/api/v1/documents.json", params={
            "conditions[term]": query, "per_page": min(limit, 50), "order": "relevance",
            "fields[]": ["title", "abstract", "html_url", "pdf_url", "publication_date", "type", "agencies", "document_number"]})
        out = []
        for d in r.json().get("results", []):
            out.append(SearchResult(
                title=d.get("title", ""), url=d.get("html_url", ""), snippet=(d.get("abstract") or "")[:400],
                provider=self.name, rank=len(out) + 1, published=d.get("publication_date"), result_type="government",
                pub_type="government_document", abstract=d.get("abstract"), oa_url=d.get("pdf_url"),
                metadata={"doc_type": d.get("type"), "agencies": [a.get("name") for a in d.get("agencies", []) if a.get("name")],
                          "document_number": d.get("document_number")}))
        return out
