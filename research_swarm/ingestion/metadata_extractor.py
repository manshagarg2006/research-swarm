"""Metadata, DOI, reference and in-text citation extraction."""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup

from ..utils.canonicalization import DOI_RE, normalize_doi

META_MAP = {
    "citation_title": "title", "dc.title": "title", "og:title": "title",
    "citation_doi": "doi", "dc.identifier": "doi", "prism.doi": "doi",
    "citation_publication_date": "published", "citation_date": "published", "article:published_time": "published",
    "dc.date": "published", "date": "published", "pubdate": "published", "datepublished": "published",
    "citation_journal_title": "venue", "og:site_name": "site_name", "citation_publisher": "publisher",
    "description": "description", "og:description": "description", "citation_pdf_url": "pdf_url",
    "article:modified_time": "modified",
}


def html_metadata(html: str) -> dict[str, Any]:
    soup = BeautifulSoup(html, "lxml")
    meta: dict[str, Any] = {"authors": []}
    for tag in soup.find_all("meta"):
        key = (tag.get("name") or tag.get("property") or tag.get("itemprop") or "").strip().lower()
        val = (tag.get("content") or "").strip()
        if not key or not val:
            continue
        if key in ("citation_author", "author", "dc.creator", "article:author"):
            if val not in meta["authors"] and len(val) < 120 and not val.startswith("http"):
                meta["authors"].append(val)
            continue
        field = META_MAP.get(key)
        if field and field not in meta:
            meta[field] = val
    if "title" not in meta and soup.title and soup.title.string:
        meta["title"] = soup.title.string.strip()
    if meta.get("doi"):
        meta["doi"] = normalize_doi(meta["doi"])
    time_tag = soup.find("time", attrs={"datetime": True})
    if "published" not in meta and time_tag:
        meta["published"] = time_tag["datetime"]
    if meta.get("published"):
        m = re.match(r"(\d{4}-\d{2}-\d{2}|\d{4})", meta["published"])
        meta["published"] = m.group(1) if m else None
    return meta


def find_dois(text: str, limit: int = 200) -> list[str]:
    seen: list[str] = []
    for m in DOI_RE.finditer(text or ""):
        d = normalize_doi(m.group(1))
        if d and d not in seen:
            seen.append(d)
        if len(seen) >= limit:
            break
    return seen


REF_HEADER = re.compile(r"^\s*(references|bibliography|works cited|literature cited|sources)\s*$", re.I | re.M)
AUTHOR_YEAR = re.compile(r"\(([A-Z][A-Za-z'\-]+(?: et al\.?| and [A-Z][A-Za-z'\-]+| & [A-Z][A-Za-z'\-]+)?),? (\d{4}[a-z]?)\)")
NUMERIC = re.compile(r"\[(\d{1,3}(?:[,–-]\s?\d{1,3})*)\]")


def extract_references(text: str, max_refs: int = 300) -> list[dict[str, Any]]:
    """Split the references section into entries (best effort)."""
    matches = list(REF_HEADER.finditer(text or ""))
    m = matches[-1] if matches else None  # last match: reference lists come at the end
    if not m:
        return []
    block = text[m.end():][:200_000]
    lines = [ln.strip() for ln in block.splitlines()]
    entries: list[str] = []
    cur = ""
    for ln in lines:
        if not ln:
            continue
        if re.match(r"^(\[\d+\]|\d{1,3}\.\s|[A-Z][A-Za-z'\-]+,\s+[A-Z]\.)", ln) and cur:
            entries.append(cur)
            cur = ln
        else:
            cur = f"{cur} {ln}".strip()
        if len(entries) >= max_refs:
            break
    if cur:
        entries.append(cur)
    out = []
    for e in entries[:max_refs]:
        if len(e) < 25:
            continue
        year = re.search(r"\b(19|20)\d{2}\b", e)
        dois = find_dois(e, 1)
        out.append({"text": e[:600], "year": int(year.group(0)) if year else None, "doi": dois[0] if dois else None})
    return out


def extract_in_text_citations(sentence: str) -> list[dict[str, str]]:
    cites = [{"style": "author_year", "author": a, "year": y} for a, y in AUTHOR_YEAR.findall(sentence)]
    cites += [{"style": "numeric", "ref": n} for n in NUMERIC.findall(sentence)]
    return cites
