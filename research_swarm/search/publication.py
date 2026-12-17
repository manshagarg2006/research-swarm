"""Publication-type classification and abstract reconstruction."""

from __future__ import annotations

import re

PUB_TYPES = ["peer_reviewed", "preprint", "working_paper", "conference_paper", "systematic_review", "meta_analysis",
             "opinion", "editorial", "technical_report", "book", "dataset", "thesis", "retraction", "other"]


def classify_pub_type(title: str = "", raw_type: str | None = None, venue: str | None = None,
                      abstract: str | None = None, source_hint: str | None = None) -> str:
    t = f"{title} {abstract or ''}".lower()
    rt = (raw_type or "").lower()
    v = (venue or "").lower()
    if "retract" in rt or t.startswith("retracted") or "retraction notice" in t:
        return "retraction"
    if "meta-analys" in t or "meta analys" in t:
        return "meta_analysis"
    if "systematic review" in t or "scoping review" in t or rt in ("review", "systematic-review"):
        return "systematic_review"
    if source_hint == "arxiv" or "preprint" in rt or rt == "posted-content" or any(
            s in v for s in ("arxiv", "biorxiv", "medrxiv", "ssrn", "research square", "preprints")):
        return "preprint"
    if rt in ("editorial",) or t.startswith("editorial"):
        return "editorial"
    if rt in ("letter", "comment", "erratum") or re.match(r"^(commentary|opinion|perspective|viewpoint)\b", t):
        return "opinion"
    if "working paper" in t or "nber" in v or rt in ("report-series",) and "working" in v:
        return "working_paper"
    if rt in ("proceedings-article", "proceedings", "conference-paper") or "proceedings" in v or "conference" in v:
        return "conference_paper"
    if rt in ("report", "report-component", "standard"):
        return "technical_report"
    if rt in ("book", "book-chapter", "monograph", "edited-book", "reference-entry"):
        return "book"
    if rt in ("dataset",):
        return "dataset"
    if rt in ("dissertation",):
        return "thesis"
    if rt in ("article", "journal-article", "research-article") or source_hint in ("pubmed", "europe_pmc", "doaj"):
        return "peer_reviewed" if v else "other"
    return "other"


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str | None:
    """Rebuild an OpenAlex abstract from its inverted index."""
    if not inverted_index:
        return None
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        for i in idxs:
            positions[i] = word
    if not positions:
        return None
    return " ".join(positions[i] for i in sorted(positions))
