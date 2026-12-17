"""DuckDuckGo via the public HTML endpoint (no key). Bot challenges are reported, not bypassed."""

from __future__ import annotations

from urllib.parse import parse_qs, unquote, urlsplit

from bs4 import BeautifulSoup

from .base import ProviderBlocked, SearchProvider, SearchResult


def _unwrap(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    parts = urlsplit(href)
    if parts.path.startswith("/l/") or "uddg=" in (parts.query or ""):
        q = parse_qs(parts.query)
        if "uddg" in q:
            return unquote(q["uddg"][0])
    return href


def parse_ddg_html(html: str, limit: int = 10) -> list[SearchResult]:
    low = html.lower()
    if "anomaly-modal" in low or "please complete the following challenge" in low or "bots use duckduckgo too" in low:
        raise ProviderBlocked("duckduckgo: bot challenge returned")
    soup = BeautifulSoup(html, "lxml")
    out: list[SearchResult] = []
    for res in soup.select("div.result, div.web-result"):
        if "result--ad" in (res.get("class") or []):
            continue
        a = res.select_one("a.result__a")
        if not a or not a.get("href"):
            continue
        url = _unwrap(a["href"])
        if "duckduckgo.com/y.js" in url:
            continue
        snip = res.select_one(".result__snippet")
        out.append(SearchResult(title=a.get_text(" ", strip=True), url=url,
                                snippet=snip.get_text(" ", strip=True) if snip else "", provider="duckduckgo",
                                rank=len(out) + 1))
        if len(out) >= limit:
            break
    return out


def parse_ddg_lite(html: str, limit: int = 10) -> list[SearchResult]:
    low = html.lower()
    if "anomaly" in low and "challenge" in low:
        raise ProviderBlocked("duckduckgo lite: bot challenge returned")
    soup = BeautifulSoup(html, "lxml")
    out: list[SearchResult] = []
    links = soup.select("a.result-link")
    snippets = soup.select("td.result-snippet")
    for i, a in enumerate(links):
        url = _unwrap(a.get("href", ""))
        if not url or "duckduckgo.com/y.js" in url:
            continue
        snip = snippets[i].get_text(" ", strip=True) if i < len(snippets) else ""
        out.append(SearchResult(title=a.get_text(" ", strip=True), url=url, snippet=snip, provider="duckduckgo", rank=len(out) + 1))
        if len(out) >= limit:
            break
    return out


class DuckDuckGoProvider(SearchProvider):
    name = "duckduckgo"

    async def search(self, query: str, limit: int = 10) -> list[SearchResult]:
        r = await self._post("https://html.duckduckgo.com/html/", data={"q": query, "kl": "wt-wt"},
                             headers={"Referer": "https://html.duckduckgo.com/"})
        if r.status_code != 202:
            return parse_ddg_html(r.text, limit)
        # HTML endpoint answered with a challenge: try the lite endpoint once; never attempt to solve challenges.
        lite = await self._get("https://lite.duckduckgo.com/lite/", params={"q": query})
        if lite.status_code == 202:
            raise ProviderBlocked("duckduckgo: HTTP 202 challenge on html and lite endpoints")
        return parse_ddg_lite(lite.text, limit)
