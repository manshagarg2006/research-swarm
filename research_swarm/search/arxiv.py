"""arXiv Atom API (no key, max one request per 3 seconds)."""

from __future__ import annotations

import xml.etree.ElementTree as ET

from .base import SearchProvider, SearchResult

NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}


def parse_arxiv_feed(xml_text: str) -> list[SearchResult]:
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall("a:entry", NS):
        title = " ".join((e.findtext("a:title", "", NS) or "").split())
        summary = " ".join((e.findtext("a:summary", "", NS) or "").split())
        url = e.findtext("a:id", "", NS)
        pdf = next((lk.get("href") for lk in e.findall("a:link", NS) if lk.get("title") == "pdf"), None)
        doi = e.findtext("arxiv:doi", None, NS)
        published = (e.findtext("a:published", "", NS) or "")[:10] or None
        out.append(SearchResult(
            title=title, url=url, snippet=summary[:400], provider="arxiv", rank=len(out) + 1, published=published,
            authors=[a.findtext("a:name", "", NS) for a in e.findall("a:author", NS)], doi=doi,
            venue=e.findtext("arxiv:journal_ref", None, NS) or "arXiv", result_type="academic",
            pub_type="preprint" if not e.findtext("arxiv:journal_ref", None, NS) else "peer_reviewed",
            abstract=summary, oa_url=pdf,
            metadata={"primary_category": (e.find("arxiv:primary_category", NS).get("term")
                                           if e.find("arxiv:primary_category", NS) is not None else None)}))
    return out


class ArxivProvider(SearchProvider):
    name = "arxiv"
    kind = "academic"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        terms = " AND ".join(f"all:{w}" for w in query.replace('"', "").split()[:8])
        r = await self._get("https://export.arxiv.org/api/query", params={
            "search_query": terms, "start": 0, "max_results": min(limit, 30), "sortBy": "relevance"})
        return parse_arxiv_feed(r.text)
