"""Atomic claim extraction with full provenance.

A claim is a single factual sentence (or sentence part) copied verbatim from
a retrieved source, never model-generated. Each claim records where it came
from (source, document, page, section, paragraph), what kind of evidence it is
(full text, abstract or search snippet), and qualifiers (hedges, geography,
time period, study design, population, metrics).
"""

from __future__ import annotations

import re
from typing import Any

from ..ingestion.metadata_extractor import extract_in_text_citations
from ..utils.canonicalization import stable_id
from ..utils.security import detect_prompt_injection
from . import nlp

FACT_CUES = re.compile(
    r"\b(is|are|was|were|has|have|had|will|accounts? for|represents?|reached|reach|grew|grow|increased?|decreased?|"
    r"declined?|rose|fell|found|finds|show(s|ed)?|demonstrat\w+|estimat\w+|report(s|ed)?|generat\w+|earn\w*|rais\w+|"
    r"valued|cost(s)?|charg\w+|reduc\w+|improv\w+|lead(s)? to|caus\w+|associated with|correlat\w+|achiev\w+|"
    r"expect\w*|project\w*|predict\w*|account\w*|market|revenue|adopt\w+|use[sd]?|employ\w*|offer\w*)\b", re.I)
SPLIT_ATOMIC = re.compile(r";\s+|,\s+(?:while|whereas|but|although)\s+|\s+whereas\s+")
EVIDENCE_WEIGHT = {"full_text": 1.0, "abstract": 0.8, "snippet": 0.4}


def _clean(s: str) -> str:
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"^[\s\-•·]+|[\s\-•·]+$", "", s)
    return nlp.strip_heading_prefix(s)


def is_candidate(sentence: str) -> bool:
    words = sentence.split()
    if not (7 <= len(words) <= 70):
        return False
    if sentence.endswith("?") or nlp.BOILERPLATE.search(sentence):
        return False
    if detect_prompt_injection(sentence):
        return False  # instructions embedded in retrieved text are never treated as factual claims
    if sum(c.isalpha() for c in sentence) < 0.55 * len(sentence):
        return False
    if sentence[:1].islower() and not sentence[:1].isdigit():
        return False
    if not nlp.is_statement(sentence):
        return False  # titles, figure captions and reference entries are not claims
    return bool(FACT_CUES.search(sentence))


def atomic_parts(sentence: str) -> list[str]:
    parts = [p.strip() for p in SPLIT_ATOMIC.split(sentence) if p and p.strip()]
    good = [p for p in parts if len(p.split()) >= 6 and FACT_CUES.search(p)]
    if len(good) >= 2 and len(good) == len(parts):
        return [p if p.endswith((".", "!")) else p + "." for p in good]
    return [sentence]


def topic_vocabulary(topic: str, angle: str) -> set[str]:
    """Topic + angle terms expanded with domain synonyms, so on-topic sentences that use
    different wording (e.g. 'pricing', 'margins' for 'business models') are recognised."""
    from .query_builder import angle_terms, expand_terms

    base = f"{topic} {angle} {angle_terms(angle)} {' '.join(expand_terms(f'{topic} {angle}', 12))}"
    terms = set(nlp.content_terms(base))
    terms |= {w.lower() for w in re.findall(r"\b[A-Z]{2,}\b", f"{topic} {angle}")}  # acronyms such as AI
    return terms


def factual_score(sentence: str, topic_terms: set[str]) -> float:
    terms = set(nlp.content_terms(sentence)) | {w.lower() for w in re.findall(r"\b[A-Z]{2,}\b", sentence)}
    rel = len(terms & topic_terms) / 3
    nums = 0.25 if nlp.extract_numbers(sentence) else 0.0
    design = 0.15 if nlp.study_design(sentence) else 0.0
    cue = 0.1 if FACT_CUES.search(sentence) else 0.0
    hedge_pen = 0.08 * len(nlp.hedges(sentence))
    return round(min(1.0, 0.55 * min(1.0, rel) + nums + design + cue - hedge_pen), 3)


def build_claim(text: str, *, source: dict[str, Any], passage: dict[str, Any] | None, basis: str, agent_id: str,
                angle: str, topic_terms: set[str], doc_id: str | None = None) -> dict[str, Any]:
    pol, pscore = nlp.polarity(text)
    hed = nlp.hedges(text)
    n, pop = nlp.sample_size(text)
    geo = nlp.geographies(text)
    metrics = nlp.extract_numbers(text)
    design = nlp.study_design(text)
    cites = extract_in_text_citations(text)
    qualifiers = []
    if hed:
        qualifiers.append({"type": "hedge", "terms": hed})
    if nlp.forecast_year(text):
        qualifiers.append({"type": "forecast", "year": nlp.forecast_year(text)})
    if re.search(r"\b(some|many|most|few|several)\b", text, re.I):
        qualifiers.append({"type": "quantifier", "terms": re.findall(r"\b(some|many|most|few|several)\b", text, re.I)})
    if cites:
        qualifiers.append({"type": "in_text_citation", "citations": cites})
    method_cues = [c for c in (design, f"n={n}" if n else None) if c]
    # Confidence = how strongly this *source text* asserts the claim, scaled by evidence access.
    # It is not a probability that the claim is true.
    conf = EVIDENCE_WEIGHT[basis] * (1.0 - min(0.5, 0.15 * len(hed)))
    importance = factual_score(text, topic_terms) * (0.6 + 0.4 * (source.get("relevance") or 0.0))
    return {
        "id": stable_id(source["id"], re.sub(r"\W+", " ", text.lower()), prefix="clm_"),
        "source_id": source["id"], "doc_id": doc_id, "text": text,
        "excerpt": (passage or {}).get("text", text)[:1200],
        "page": (passage or {}).get("page"), "section": (passage or {}).get("section"),
        "paragraph": (passage or {}).get("paragraph"), "agent_id": agent_id, "angle": angle,
        "polarity": pol, "polarity_score": pscore, "hedged": bool(hed), "confidence": round(conf, 3),
        "verification": "unverified", "evidence_basis": basis, "metrics": metrics, "study_design": design,
        "population": pop, "sample_size": n, "geography": ", ".join(geo) or None, "time_period": nlp.time_period(text),
        "qualifiers": qualifiers, "method_cues": method_cues, "importance": round(importance, 3),
        "flags": ["kind:methodology"] if nlp.claim_kind(text) == "methodology" else [],
    }


def extract_from_passages(passages: list[dict[str, Any]], *, source: dict[str, Any], basis: str, agent_id: str,
                          angle: str, topic: str, doc_id: str | None = None, max_claims: int = 25,
                          min_score: float = 0.15) -> list[dict[str, Any]]:
    topic_terms = topic_vocabulary(topic, angle)
    candidates: list[tuple[float, dict[str, Any]]] = []
    seen: set[str] = set()
    for p in passages:
        if p.get("kind") == "heading" or nlp.REFERENCE_SECTIONS.match(p.get("section") or ""):
            continue  # headings and reference lists are not evidence
        sentences = [p["text"]] if p.get("kind") == "table" else nlp.split_sentences(p["text"])
        for s in sentences:
            if p.get("kind") == "table":
                lines = s.split("\n")
                header = lines[0] if lines and not nlp.extract_numbers(lines[0]) else ""
                rows = [r for r in lines[1:] if nlp.extract_numbers(r) and len(r.split()) >= 3 and not nlp.is_garbled_table_row(r)]
                parts = [f"{p.get('section') or 'Table'}: {header + ' = ' if header else ''}{r}" for r in rows[:5]]
            else:
                s = _clean(s)
                if not is_candidate(s):
                    continue
                parts = atomic_parts(s)
            for part in parts:
                key = re.sub(r"\W+", " ", part.lower()).strip()
                if key in seen:
                    continue
                seen.add(key)
                score = factual_score(part, topic_terms)
                if score < min_score:
                    continue
                candidates.append((score, build_claim(part, source=source, passage=p, basis=basis, agent_id=agent_id,
                                                      angle=angle, topic_terms=topic_terms, doc_id=doc_id)))
    candidates.sort(key=lambda x: -x[0])
    return [c for _, c in candidates[:max_claims]]


def extract_from_source_record(source: dict[str, Any], *, agent_id: str, angle: str, topic: str,
                               max_claims: int = 6) -> list[dict[str, Any]]:
    """Claims from an abstract (preferred) or a search snippet when no document was retrieved."""
    if source.get("abstract") and len(source["abstract"]) > 80:
        passage = {"text": source["abstract"], "section": "Abstract", "page": None, "paragraph": 1, "kind": "text"}
        return extract_from_passages([passage], source=source, basis="abstract", agent_id=agent_id, angle=angle,
                                     topic=topic, max_claims=max_claims, min_score=0.15)
    if source.get("snippet") and len(source["snippet"]) > 60:
        passage = {"text": source["snippet"], "section": "Search snippet", "page": None, "paragraph": None, "kind": "text"}
        return extract_from_passages([passage], source=source, basis="snippet", agent_id=agent_id, angle=angle,
                                     topic=topic, max_claims=2, min_score=0.25)
    return []
