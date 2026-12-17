"""Safe document fetcher.

* Every URL and every redirect hop is validated (scheme, credentials,
  private/loopback/link-local addresses) to prevent SSRF.
* robots.txt is honoured for the configured User-Agent.
* Responses are streamed with a hard byte limit and an overall timeout.
* The MIME type is checked against an allow-list, using both the declared
  Content-Type and magic bytes.
Nothing retrieved is ever executed.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from ..utils.security import UnsafeURLError, validate_url

ALLOWED_MIME = {
    "text/html": "html", "application/xhtml+xml": "html", "application/pdf": "pdf", "text/plain": "txt",
    "text/markdown": "md", "text/csv": "csv", "application/json": "json", "application/xml": "xml", "text/xml": "xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/msword": "doc",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/atom+xml": "xml", "application/rss+xml": "xml",
}
EXT_KIND = {".pdf": "pdf", ".html": "html", ".htm": "html", ".txt": "txt", ".md": "md", ".csv": "csv", ".json": "json",
            ".xml": "xml", ".docx": "docx", ".doc": "doc", ".xlsx": "xlsx", ".pptx": "pptx"}


def sniff_kind(data: bytes, declared: str | None, url: str) -> str | None:
    head = data[:1024].lstrip()
    if head.startswith(b"%PDF"):
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        ext = "." + urlsplit(url).path.rsplit(".", 1)[-1].lower() if "." in urlsplit(url).path else ""
        if ext in (".docx", ".xlsx", ".pptx"):
            return EXT_KIND[ext]
        kind = ALLOWED_MIME.get((declared or "").split(";")[0].strip().lower())
        if kind in ("docx", "xlsx", "pptx"):
            return kind
        if b"word/" in data[:4000]:
            return "docx"
        if b"xl/" in data[:4000]:
            return "xlsx"
        if b"ppt/" in data[:4000]:
            return "pptx"
        return None
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "doc"
    if b"\x00" in data[:2048]:
        return None  # binary content that is not a supported document format (never parse or execute it)
    low = head[:200].lower()
    if low.startswith(b"<!doctype html") or low.startswith(b"<html") or b"<html" in low:
        return "html"
    declared_kind = ALLOWED_MIME.get((declared or "").split(";")[0].strip().lower())
    if declared_kind:
        return declared_kind
    path = urlsplit(url).path.lower()
    for ext, kind in EXT_KIND.items():
        if path.endswith(ext):
            return kind
    if low.startswith(b"<?xml"):
        return "xml"
    return None


@dataclass
class FetchResult:
    url: str
    final_url: str = ""
    status: str = "error"       # ok | error | blocked_robots | unsafe_url | too_large | bad_type | timeout | http_error
    http_status: int | None = None
    kind: str | None = None
    mime: str | None = None
    content: bytes = b""
    error: str | None = None
    redirects: list[str] = field(default_factory=list)
    elapsed: float = 0.0


class SafeFetcher:
    def __init__(self, config: Any, *, transport: httpx.AsyncBaseTransport | None = None, resolver=None):
        self.config = config
        self.max_bytes = int(float(config.get("ingestion.max_document_mb", 25)) * 1024 * 1024)
        self.timeout = float(config.get("ingestion.fetch_timeout_seconds", 25))
        self.max_redirects = int(config.get("ingestion.max_redirects", 5))
        self.respect_robots = bool(config.get("search.respect_robots_txt", True))
        self.block_private = bool(config.get("security.block_private_networks", True))
        self.user_agent = config.user_agent()
        self._resolver = resolver
        self._robots: dict[str, RobotFileParser | None] = {}
        self.client = httpx.AsyncClient(timeout=self.timeout, follow_redirects=False, transport=transport,
                                        headers={"User-Agent": self.user_agent,
                                                 "Accept": "text/html,application/pdf,application/xhtml+xml,*/*;q=0.5"})

    async def close(self) -> None:
        await self.client.aclose()

    def _validate(self, url: str) -> None:
        kw: dict[str, Any] = {"block_private": self.block_private}
        if self._resolver:
            kw["resolver"] = self._resolver
        validate_url(url, **kw)

    async def allowed_by_robots(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            try:
                self._validate(origin + "/robots.txt")
                r = await self.client.get(origin + "/robots.txt", timeout=8)
                if r.status_code == 200 and len(r.content) < 500_000:
                    rp.parse(r.text.splitlines())  # type: ignore[union-attr]
                elif r.status_code in (401, 403):
                    rp.parse(["User-agent: *", "Disallow: /"])  # type: ignore[union-attr]
                else:
                    rp = None  # no robots.txt: allowed
            except (httpx.HTTPError, UnsafeURLError):
                rp = None
            self._robots[origin] = rp
        rp = self._robots[origin]
        return True if rp is None else rp.can_fetch(self.user_agent, url)

    async def fetch(self, url: str) -> FetchResult:
        t0 = time.monotonic()
        res = FetchResult(url=url)
        try:
            res = await asyncio.wait_for(self._fetch(url, res), timeout=self.timeout * 2)
        except TimeoutError:
            res.status, res.error = "timeout", f"exceeded {self.timeout * 2:.0f}s"
        res.elapsed = round(time.monotonic() - t0, 2)
        return res

    async def _fetch(self, url: str, res: FetchResult) -> FetchResult:
        current = url
        for _hop in range(self.max_redirects + 1):
            try:
                self._validate(current)
            except UnsafeURLError as exc:
                res.status, res.error = "unsafe_url", str(exc)
                return res
            if not await self.allowed_by_robots(current):
                res.status, res.error = "blocked_robots", f"robots.txt disallows {current}"
                return res
            try:
                async with self.client.stream("GET", current) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                        nxt = urljoin(current, r.headers["location"])
                        res.redirects.append(nxt)
                        current = nxt
                        continue
                    res.http_status = r.status_code
                    res.final_url = str(r.url)
                    if r.status_code >= 400:
                        res.status, res.error = "http_error", f"HTTP {r.status_code}"
                        return res
                    declared_len = r.headers.get("content-length")
                    if declared_len and declared_len.isdigit() and int(declared_len) > self.max_bytes:
                        res.status, res.error = "too_large", f"{int(declared_len)} bytes > limit {self.max_bytes}"
                        return res
                    buf = bytearray()
                    async for chunk in r.aiter_bytes():
                        buf.extend(chunk)
                        if len(buf) > self.max_bytes:
                            res.status, res.error = "too_large", f"exceeded {self.max_bytes} bytes"
                            return res
                    res.mime = (r.headers.get("content-type") or "").split(";")[0].strip().lower() or None
                    data = bytes(buf)
            except httpx.TimeoutException:
                res.status, res.error = "timeout", "request timed out"
                return res
            except httpx.HTTPError as exc:
                res.status, res.error = "error", f"{exc.__class__.__name__}: {str(exc)[:160]}"
                return res
            kind = sniff_kind(data, res.mime, current)
            if not kind:
                res.status, res.error = "bad_type", f"unsupported content type {res.mime!r}"
                return res
            res.kind, res.content, res.status = kind, data, "ok"
            return res
        res.status, res.error = "error", "too many redirects"
        return res
