"""Citation verification.

1. DOI check: does the DOI resolve (Crossref) to a work whose title matches
   the title we recorded? Retractions are flagged.
2. In-text citation check: does an "(Author, Year)" or "[n]" citation in a
   claim match an entry in the same document's reference list?
3. Support check: when a claim cites a reference that is itself a retrieved
   source, does that source's text contain a similar statement?
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from . import nlp


def title_similarity(a: str, b: str) -> float:
    na = re.sub(r"\W+", " ", (a or "").lower()).strip()
    nb = re.sub(r"\W+", " ", (b or "").lower()).strip()
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb).ratio()


def doi_check(recorded_title: str, crossref_record: Any | None) -> dict[str, Any]:
    if crossref_record is None:
        return {"status": "doi_not_found", "similarity": 0.0}
    sim = title_similarity(recorded_title, crossref_record.title)
    retracted = "retraction" in (crossref_record.metadata.get("update_to") or []) or crossref_record.pub_type == "retraction"
    status = "retracted" if retracted else "doi_matches" if sim >= 0.8 else "doi_title_mismatch" if sim < 0.5 else "doi_partial_match"
    return {"status": status, "similarity": round(sim, 3), "crossref_title": crossref_record.title}


def match_in_text_citation(citation: dict[str, str], references: list[dict[str, Any]]) -> dict[str, Any] | None:
    if citation.get("style") == "numeric":
        nums = [int(n) for n in re.findall(r"\d+", citation.get("ref", ""))]
        for n in nums:
            if 1 <= n <= len(references):
                return references[n - 1]
        return None
    author = (citation.get("author") or "").split()[0].lower()
    year = citation.get("year", "")[:4]
    for ref in references:
        t = ref["text"].lower()
        if author and author in t and year and year in t:
            return ref
    return None


def statement_support(claim_text: str, passages: list[str], threshold: float = 0.35) -> tuple[bool, float, str | None]:
    """Is there a passage in the cited source that expresses a similar statement?"""
    ct = set(nlp.content_terms(claim_text))
    if not ct:
        return False, 0.0, None
    best, best_s = 0.0, None
    for p in passages:
        for s in nlp.split_sentences(p):
            st = set(nlp.content_terms(s))
            if not st:
                continue
            score = len(ct & st) / len(ct | st)
            if score > best:
                best, best_s = score, s
    return best >= threshold, round(best, 3), best_s
