"""Deterministic query construction and expansion.

Turns long research objectives into short keyword queries and produces the
query families the system uses: broad, narrow, exact phrase, Boolean, site,
PDF, academic, author, date, geographic, industry, critical, alternative
hypothesis, historical and recent.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

INSTRUCTION_WORDS = {"identify", "determine", "investigate", "analyse", "analyze", "examine", "explore", "assess", "evaluate",
                     "find", "which", "what", "whether", "how", "why", "can", "could", "be", "are", "is", "their", "them",
                     "those", "these", "and", "the", "of", "in", "for", "to", "a", "an", "on", "with", "from", "by", "or",
                     "it", "its", "into", "that", "this", "do", "does", "should", "would", "will", "about", "between",
                     "understand", "study", "research", "review", "describe", "compare", "list", "explain", "discuss"}

SYNONYMS = {
    "ai": ["artificial intelligence", "generative AI", "machine learning"],
    "business models": ["revenue models", "monetization", "go-to-market"],
    "business model": ["revenue model", "monetization"],
    "sustainable": ["profitable", "unit economics", "viable"],
    "commercially": ["profitability", "revenue"],
    "economics": ["unit economics", "margins", "cost structure"],
    "competitive advantages": ["moat", "differentiation", "defensibility"],
    "replicated": ["adapted", "localized", "replication"],
    "emerging": ["new", "emerging", "novel"],
    "regulation": ["policy", "law", "compliance"],
    "startups": ["startups", "ventures", "companies"],
    "market": ["market size", "industry"],
}

ANGLE_FOCUS = {
    "overview": "overview landscape", "economics": "unit economics margins costs", "technology": "technology architecture",
    "evidence": "evidence study data", "risks": "risks failures challenges", "regulation": "regulation policy",
    "competition": "competitors competitive landscape", "history": "history evolution", "geography": "regional markets",
    "future": "outlook forecast", "market size": "market size revenue", "key players": "leading companies",
    "business models": "business models revenue", "pricing": "pricing models", "differentiation": "differentiation moat",
    "threats": "threats risks", "foundations": "foundational studies", "methods": "methodology",
    "empirical findings": "empirical evidence", "conflicting findings": "mixed evidence debate",
    "limitations": "limitations", "future directions": "research agenda",
}

GEO_SITES = {"India": ["gov.in", "nic.in"], "United States": ["gov"], "United Kingdom": ["gov.uk"],
             "European Union": ["europa.eu"], "Singapore": ["gov.sg"], "Canada": ["gc.ca"], "Australia": ["gov.au"]}


def topic_core(topic: str, n: int = 6) -> str:
    """Short keyword form of a long objective, preserving acronyms like AI."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]*", topic)
    out: list[str] = []
    seen: set[str] = set()
    for w in words:
        low = w.lower()
        if low in INSTRUCTION_WORDS or (len(w) < 3 and not w.isupper()):
            continue
        if low in seen:
            continue
        seen.add(low)
        out.append(w if w.isupper() else low)
        if len(out) >= n:
            break
    return " ".join(out)


def angle_terms(angle: str) -> str:
    a = angle.strip().lower()
    if a in ANGLE_FOCUS:
        return ANGLE_FOCUS[a]
    core = topic_core(angle, 4)
    return core or a


def expand_terms(text: str, k: int = 3) -> list[str]:
    low = text.lower()
    out: list[str] = []
    for key, syns in SYNONYMS.items():
        if re.search(rf"\b{re.escape(key)}\b", low):
            out.extend(s for s in syns if s.lower() not in low)
    return out[:k]


def geo_of(topic: str) -> list[str]:
    from . import nlp

    return [g for g in nlp.geographies(topic) if g != "global"]


def build_queries(topic: str, angle: str, style: str, *, extra_terms: list[str] | None = None) -> list[dict[str, str]]:
    """Return query dicts {q, type} for a given agent style."""
    core = topic_core(topic, 5)
    short = topic_core(topic, 3)
    at = angle_terms(angle)
    year = datetime.now(UTC).year
    syn = expand_terms(f"{topic} {angle}")
    geos = geo_of(topic)
    extra = " ".join((extra_terms or [])[:2])
    Q = lambda q, t: {"q": re.sub(r"\s+", " ", q).strip(), "type": t}  # noqa: E731
    styles: dict[str, list[dict[str, str]]] = {
        "broad": [Q(f"{core} {at}", "broad"), Q(f"{short} {syn[0] if syn else ''} {at}", "broad")],
        "official": [Q(f"{core} {at} report filetype:pdf", "pdf"), Q(f"{short} {at} official report statistics", "site")],
        "exact": [Q(f'"{short}" {at}', "exact"), Q(f"({short}) AND ({at.split()[0]})", "boolean")],
        "industry": [Q(f"{short} {at} industry report", "industry"), Q(f"{short} {at} case study companies", "narrow")],
        "recent": [Q(f"{core} {at} {year}", "recent"), Q(f"{short} {at} latest {year - 1}", "date")],
        "critical": [Q(f"{short} {at} criticism problems", "critical"), Q(f"{short} {at} failure risks evidence", "critical")],
        "academic": [Q(f"{short} {at}", "academic"), Q(f"{core} {syn[0] if syn else ''}", "academic")],
        "empirical": [Q(f"{short} {at} empirical evidence", "academic"), Q(f"{short} survey data firms", "academic")],
        "meta": [Q(f"{short} systematic review", "academic"), Q(f"{short} meta-analysis", "academic")],
        "negative": [Q(f"{short} failed startups losses", "critical"), Q(f"{short} no significant effect evidence", "critical")],
        "replication": [Q(f"{short} replication reproducibility", "critical"), Q(f"{short} retraction correction", "critical")],
        "alternative": [Q(f"{short} overhyped alternative explanation", "alternative"), Q(f"{short} skeptic view", "alternative")],
        "news": [Q(f"{short} {at.split()[0]}", "recent"), Q(f"{short}", "recent")],
        "government": [Q(f"{short} {at.split()[0]}", "site"), Q(f"{short} policy", "site")],
        "historical": [Q(f"{short} history evolution {year - 10}", "historical")],
        "reference": [Q(short, "broad"), Q(f"{short} {at.split()[0]}", "broad")],
    }
    qs = list(styles.get(style, styles["broad"]))
    if style in ("official", "government") and geos:
        for g in geos[:1]:
            for site in GEO_SITES.get(g, [])[:1]:
                qs.append(Q(f"{short} {at.split()[0]} site:{site}", "site"))
    if style in ("broad", "industry") and geos:
        qs.append(Q(f"{short} {at.split()[0]} {geos[0]}", "geographic"))
    if extra:
        qs.append(Q(f"{short} {extra}", "narrow"))
    out, seen = [], set()
    for q in qs:
        key = q["q"].lower()
        if key and key not in seen and len(key) >= 3:
            seen.add(key)
            out.append(q)
    return out
