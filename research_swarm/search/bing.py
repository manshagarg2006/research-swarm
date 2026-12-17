"""Bing results through the user's SearXNG instance (``engines=bing``).

Microsoft retired the Bing Web Search API in August 2025 and bing.com result
pages are not scraped, so SearXNG is the only supported route.
"""

from __future__ import annotations

from .searxng import SearXNGProvider


class BingProvider(SearXNGProvider):
    name = "bing"
    engines = "bing"

    def configured(self) -> tuple[bool, str]:
        ok, _ = super().configured()
        return (True, "") if ok else (False, "needs a self-hosted SearXNG instance (search.searxng_url)")
