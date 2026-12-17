"""URL and DOI canonicalisation used for source deduplication."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "gclid", "fbclid", "msclkid", "mc_cid", "mc_eid", "ref", "ref_src", "igshid", "_hsenc", "_hsmkt",
    "spm", "share", "cmpid", "ocid",
}
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.IGNORECASE)


def normalize_doi(value: str | None) -> str | None:
    if not value:
        return None
    m = DOI_RE.search(unquote(value.strip()))
    if not m:
        return None
    doi = m.group(1).rstrip(".,;)]}").lower()
    return doi


def canonicalize_url(url: str) -> str:
    """Return a stable form of ``url`` for deduplication.

    Lower-cases scheme and host, removes ``www.``, default ports, fragments,
    tracking parameters and trailing slashes, sorts query parameters and maps
    doi.org/arxiv variants to one form.
    """
    if not url:
        return ""
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    scheme = "https" if parts.scheme in ("http", "https") else parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("m.") and host.endswith("wikipedia.org"):
        host = host[2:]
    port = parts.port
    netloc = host if not port or port in (80, 443) else f"{host}:{port}"
    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    if host in ("dx.doi.org", "doi.org"):
        doi = normalize_doi(path.lstrip("/"))
        if doi:
            return f"https://doi.org/{doi}"
    if host == "arxiv.org":
        m = re.match(r"^/(abs|pdf)/([^/]+?)(v\d+)?(\.pdf)?$", path)
        if m:
            return f"https://arxiv.org/abs/{m.group(2)}"
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=False)
             if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")]
    query.sort()
    return urlunsplit((scheme, netloc, path, urlencode(query), ""))


def domain_of(url: str) -> str:
    host = (urlsplit(url if "://" in url else "https://" + url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def stable_id(*parts: str, prefix: str = "", length: int = 16) -> str:
    h = hashlib.sha1("\x1f".join(p or "" for p in parts).encode("utf-8")).hexdigest()[:length]
    return f"{prefix}{h}"


def source_key(url: str | None, doi: str | None = None, title: str | None = None) -> str:
    """Dedup key: DOI if known, else canonical URL, else normalised title."""
    d = normalize_doi(doi) if doi else None
    if d:
        return stable_id("doi", d, prefix="src_")
    if url:
        return stable_id("url", canonicalize_url(url), prefix="src_")
    return stable_id("title", re.sub(r"\W+", " ", (title or "").lower()).strip(), prefix="src_")


# Hosts that serve records from many independent publishers (resolvers, indexes, repositories).
# Two records on such a host are not "the same source" for independence purposes.
AGGREGATOR_HOSTS = {
    "doi.org", "dx.doi.org", "europepmc.org", "pubmed.ncbi.nlm.nih.gov", "ncbi.nlm.nih.gov", "pmc.ncbi.nlm.nih.gov",
    "arxiv.org", "semanticscholar.org", "openalex.org", "doaj.org", "zenodo.org", "researchgate.net", "ssrn.com",
    "papers.ssrn.com", "core.ac.uk", "scholar.archive.org", "osf.io", "figshare.com", "hal.science",
    "biorxiv.org", "medrxiv.org", "researchsquare.com", "wikidata.org",
}


def independence_key(src: dict | None) -> str | None:
    """Key that two sources must NOT share to count as independent evidence.

    Scholarly works with a DOI are keyed by DOI (each paper is its own origin, even when
    reached through a resolver such as doi.org). Records on aggregator hosts are keyed by
    record. Everything else is keyed by website domain (many pages of one site = one origin).
    """
    if not src:
        return None
    doi = normalize_doi(src.get("doi"))
    if doi:
        return f"doi:{doi}"
    dom = src.get("domain") or (domain_of(src["url"]) if src.get("url") else "")
    if not dom:
        return f"rec:{src.get('id')}"
    if dom in AGGREGATOR_HOSTS or any(dom.endswith("." + h) for h in AGGREGATOR_HOSTS):
        return f"rec:{src.get('id')}"
    return dom


def origin_label(src: dict | None) -> str:
    """Human-readable name for an independence key (venue or site)."""
    if not src:
        return "unknown"
    key = independence_key(src) or ""
    if key.startswith(("doi:", "rec:")):
        return (src.get("venue") or src.get("domain") or "record") + (f" (doi:{src['doi']})" if src.get("doi") else "")
    return key
