"""Transparent source reliability assessment.

Each factor is scored 0-1 with a written reason. The overall score is a
weighted mean used for ranking and for evidence weighting; it is an
assessment of the *source*, not of the truth of any claim.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from ..utils.canonicalization import independence_key

GOV_RE = re.compile(r"(\.gov(\.[a-z]{2})?$|\.gob\.|\.gouv\.|\.nic\.in$|\.gc\.ca$|\.europa\.eu$|\.int$|^(data\.)?un\.org$|"
                    r"worldbank\.org$|oecd\.org$|imf\.org$|who\.int$|sec\.gov$|federalregister\.gov$|rbi\.org\.in$|"
                    r"niti\.gov\.in$|meity\.gov\.in$|pib\.gov\.in$|ec\.europa\.eu$|eur-lex\.europa\.eu$)")
ACADEMIC_RE = re.compile(r"(\.edu$|\.ac\.[a-z]{2}$|\.edu\.[a-z]{2}$|arxiv\.org$|doi\.org$|nature\.com$|science\.org$|"
                         r"sciencedirect\.com$|springer\.com$|wiley\.com$|tandfonline\.com$|jstor\.org$|nber\.org$|"
                         r"ssrn\.com$|pubmed|ncbi\.nlm\.nih\.gov$|europepmc\.org$|plos\.org$|ieee\.org$|acm\.org$|"
                         r"mdpi\.com$|frontiersin\.org$|semanticscholar\.org$|openalex\.org$|researchgate\.net$)")
NEWS_DOMAINS = {"reuters.com", "apnews.com", "bbc.co.uk", "bbc.com", "ft.com", "wsj.com", "nytimes.com", "economist.com",
                "bloomberg.com", "theguardian.com", "cnbc.com", "forbes.com", "techcrunch.com", "theverge.com", "wired.com",
                "economictimes.indiatimes.com", "livemint.com", "thehindu.com", "business-standard.com", "hindustantimes.com",
                "moneycontrol.com", "indianexpress.com", "timesofindia.indiatimes.com", "inc42.com", "yourstory.com",
                "axios.com", "fortune.com", "businessinsider.com", "venturebeat.com", "arstechnica.com", "hbr.org", "mit.edu"}
RESEARCH_FIRMS = {"mckinsey.com", "bcg.com", "bain.com", "gartner.com", "idc.com", "deloitte.com", "pwc.com", "kpmg.com",
                  "ey.com", "accenture.com", "forrester.com", "statista.com", "cbinsights.com", "pitchbook.com",
                  "a16z.com", "sequoiacap.com", "stateof.ai", "hai.stanford.edu", "weforum.org", "brookings.edu",
                  "nasscom.in", "epochai.org"}
LOW_DOMAINS = re.compile(r"(medium\.com$|substack\.com$|blogspot\.|wordpress\.com$|quora\.com$|reddit\.com$|linkedin\.com$|"
                         r"facebook\.com$|x\.com$|twitter\.com$|youtube\.com$|tiktok\.com$|pinterest\.)")

PRIMARY_TYPES = {"peer_reviewed", "systematic_review", "meta_analysis", "conference_paper", "working_paper", "technical_report",
                 "government_document", "regulatory_filing", "dataset", "preprint"}


def classify_domain(domain: str) -> str:
    d = (domain or "").lower()
    if GOV_RE.search(d):
        return "government"
    if ACADEMIC_RE.search(d):
        return "academic"
    if d in NEWS_DOMAINS or any(d.endswith("." + n) for n in NEWS_DOMAINS):
        return "news"
    if d in RESEARCH_FIRMS or any(d.endswith("." + n) for n in RESEARCH_FIRMS):
        return "research_firm"
    if d.endswith("wikipedia.org") or d.endswith("wikidata.org"):
        return "encyclopedia"
    if LOW_DOMAINS.search(d):
        return "user_generated"
    return "other"


AUTHORITY = {"government": (0.9, "government or intergovernmental body"), "academic": (0.8, "academic publisher/repository"),
             "research_firm": (0.65, "research/consulting firm (often commercially motivated)"),
             "news": (0.6, "established news outlet (secondary reporting)"), "encyclopedia": (0.5, "tertiary encyclopedia"),
             "user_generated": (0.3, "user-generated or blog platform"), "other": (0.45, "unclassified website")}
PUBTYPE_BONUS = {"meta_analysis": 0.15, "systematic_review": 0.12, "peer_reviewed": 0.1, "conference_paper": 0.05,
                 "government_document": 0.05, "regulatory_filing": 0.08, "preprint": -0.05, "opinion": -0.15,
                 "editorial": -0.15, "retraction": -0.6, "news": 0.0}


def evaluate_source(src: dict[str, Any], *, domain_counts: dict[str, int] | None = None, now_year: int | None = None) -> dict[str, Any]:
    now_year = now_year or datetime.now(UTC).year
    dclass = classify_domain(src.get("domain") or "")
    pub_type = src.get("pub_type") or ("news" if src.get("result_type") == "news" else None)
    if src.get("result_type") == "academic" and dclass in ("other", "news"):
        dclass = "academic"
    if src.get("result_type") in ("government", "filing"):
        dclass = "government"
    base, why = AUTHORITY[dclass]
    bonus = PUBTYPE_BONUS.get(pub_type or "", 0.0)
    authority = max(0.0, min(1.0, base + bonus))
    meta = src.get("metadata") or {}
    if meta.get("is_retracted") or pub_type == "retraction":
        authority, why = 0.05, "retracted publication"
    primary = pub_type in PRIMARY_TYPES or dclass == "government"
    directness = 0.9 if primary else 0.5 if dclass in ("news", "research_firm") else 0.4
    year = src.get("year")
    if year:
        age = max(0, now_year - int(year))
        recency = max(0.1, 1.0 - age / 12)
        recency_why = f"published {year} ({age} years ago)"
    else:
        recency, recency_why = 0.5, "publication date unknown"
    meth_signals = (src.get("methodology") or {}).get("design") if isinstance(src.get("methodology"), dict) else None
    methodology = 0.8 if meth_signals in ("meta_analysis", "systematic_review", "randomized_controlled_trial") else \
        0.65 if meth_signals else (0.55 if dclass == "academic" else 0.4)
    citations = src.get("citations") or 0
    influence = min(1.0, (citations ** 0.5) / 20) if citations else 0.0
    dc = (domain_counts or {}).get(independence_key(src) or "", 1)
    independence = 1.0 if dc <= 2 else max(0.3, 1.0 - 0.1 * (dc - 2))
    relevance = float(src.get("relevance") or 0.0)
    weights = {"authority": 0.32, "directness": 0.2, "methodology": 0.14, "recency": 0.12, "independence": 0.1,
               "relevance": 0.08, "influence": 0.04}
    vals = {"authority": authority, "directness": directness, "methodology": methodology, "recency": recency,
            "independence": independence, "relevance": relevance, "influence": influence}
    score = sum(vals[k] * w for k, w in weights.items())
    tier = "high" if score >= 0.7 else "moderate" if score >= 0.5 else "low"
    return {
        "score": round(score, 3), "tier": tier, "domain_class": dclass, "primary": primary,
        "factors": {k: round(v, 3) for k, v in vals.items()}, "weights": weights,
        "explanation": {
            "authority": f"{why}" + (f"; publication type {pub_type}" if pub_type else ""),
            "directness": "primary source (original data/study/official record)" if primary else "secondary or tertiary reporting",
            "methodology": f"study design: {meth_signals}" if meth_signals else "no explicit methodology detected",
            "recency": recency_why,
            "independence": f"{dc} source(s) from the same origin in this run",
            "relevance": f"lexical relevance to topic/angle {relevance:.2f}",
            "influence": f"{citations} citations" if citations else "citation count unavailable",
        },
    }
