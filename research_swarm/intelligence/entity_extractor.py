"""Entity extraction: spaCy NER when installed, deterministic rules otherwise."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

from ..utils.canonicalization import stable_id
from . import nlp

ORG_SUFFIX = r"(Inc\.?|Ltd\.?|LLC|Corp\.?|Corporation|Company|Group|Holdings|Technologies|Labs|AI|Bank|Capital|Ventures|" \
             r"Partners|Foundation|Institute|University|College|Ministry|Commission|Agency|Authority|Council|Association|" \
             r"Organisation|Organization|Fund|Forum|Systems|Networks|Software|Solutions|Platforms|Analytics|Research)"
ORG_RE = re.compile(rf"\b((?:[A-Z][A-Za-z0-9&'\-.]+\s){{0,4}}{ORG_SUFFIX})\b")
KNOWN_ORGS = ["OpenAI", "Anthropic", "Google", "Microsoft", "Amazon", "AWS", "Meta", "Apple", "Nvidia", "NVIDIA", "IBM",
              "Salesforce", "Oracle", "Infosys", "TCS", "Wipro", "Reliance", "Tata", "Flipkart", "Paytm", "Zomato", "Swiggy",
              "Mistral", "Cohere", "Hugging Face", "DeepMind", "Baidu", "Alibaba", "Tencent", "ByteDance", "Databricks",
              "Snowflake", "Palantir", "Accenture", "McKinsey", "Gartner", "IDC", "Deloitte", "PwC", "KPMG", "EY", "BCG",
              "World Bank", "IMF", "OECD", "NITI Aayog", "NASSCOM", "MeitY", "RBI", "SEBI", "SEC", "European Commission",
              "Stanford", "MIT", "Harvard", "UNESCO", "UNCTAD", "WEF", "Y Combinator", "Sequoia", "SoftBank", "xAI", "Perplexity",
              "Midjourney", "Stability AI", "Scale AI", "Inflection", "Character.AI", "GitHub", "Adobe", "Shopify", "Stripe"]
_KNOWN_RE = re.compile(r"\b(" + "|".join(re.escape(o) for o in sorted(KNOWN_ORGS, key=len, reverse=True)) + r")\b")
TECHNOLOGIES = ["generative AI", "GenAI", "large language model", "LLM", "LLMs", "machine learning", "deep learning",
                "computer vision", "natural language processing", "NLP", "reinforcement learning", "foundation model",
                "AI agents", "agentic AI", "chatbot", "copilot", "SaaS", "API", "cloud computing", "GPU", "transformer",
                "retrieval-augmented generation", "RAG", "fine-tuning", "open-source model", "speech recognition",
                "robotics", "autonomous vehicles", "blockchain", "edge AI", "vector database", "MLOps"]
_TECH_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in sorted(TECHNOLOGIES, key=len, reverse=True)) + r")\b", re.I)
BUSINESS_MODELS = ["subscription", "freemium", "usage-based pricing", "pay-per-use", "marketplace", "platform",
                   "API-as-a-service", "licensing", "outcome-based pricing", "advertising", "data monetization",
                   "AI-as-a-service", "consulting", "open core", "enterprise licence", "transaction fee", "seat-based pricing"]
_BM_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in sorted(BUSINESS_MODELS, key=len, reverse=True)) + r")\b", re.I)
PERSON_ROLE = re.compile(r"\b([A-Z][a-z]+(?:\s[A-Z]\.)?\s[A-Z][a-z]+(?:-[A-Z][a-z]+)?),?\s(?:the\s)?(?:CEO|founder|co-founder|"
                         r"chief executive|president|professor|chairman|chairperson|minister|director|researcher|economist|analyst)\b")
TITLE_PERSON = re.compile(r"\b(?:Dr\.|Prof\.|Mr\.|Ms\.|Mrs\.|CEO|founder|Minister)\s([A-Z][a-z]+(?:\s[A-Z][a-z]+){1,2})")


@lru_cache(maxsize=1)
def _spacy():
    try:
        import spacy

        return spacy.load("en_core_web_sm", disable=["lemmatizer"])
    except Exception:  # noqa: BLE001 - spaCy or model not installed
        return None


SPACY_MAP = {"ORG": "organization", "PERSON": "person", "GPE": "location", "LOC": "location", "PRODUCT": "product",
             "EVENT": "event", "LAW": "law", "NORP": "group"}


def entity_id(name: str, type_: str) -> str:
    return stable_id(type_, re.sub(r"\W+", " ", name.lower()).strip(), prefix="ent_")


def extract_entities(text: str) -> list[dict[str, str]]:
    found: dict[tuple[str, str], dict[str, str]] = {}

    def add(name: str, type_: str) -> None:
        name = re.sub(r"\s+", " ", name).strip(" .,'\"")
        if len(name) < 2 or len(name) > 80 or name.lower() in nlp.STOPWORDS:
            return
        key = (name.lower(), type_)
        if key not in found:
            found[key] = {"id": entity_id(name, type_), "name": name, "type": type_}

    nlp_model = _spacy()
    if nlp_model is not None:
        for ent in nlp_model(text[:20000]).ents:
            if ent.label_ in SPACY_MAP:
                add(ent.text, SPACY_MAP[ent.label_])
    for m in _KNOWN_RE.finditer(text):
        add(m.group(1), "organization")
    for m in ORG_RE.finditer(text):
        name = m.group(1)
        if name.split()[0] in ("The", "A", "An", "This", "Our", "Their") and len(name.split()) > 1:
            name = " ".join(name.split()[1:])
        if len(name.split()) >= 2 or name in KNOWN_ORGS:
            add(name, "organization")
    for rx in (PERSON_ROLE, TITLE_PERSON):
        for m in rx.finditer(text):
            add(m.group(1), "person")
    for m in _TECH_RE.finditer(text):
        add(m.group(1), "technology")
    for m in _BM_RE.finditer(text):
        add(m.group(1).lower(), "business_model")
    for g in nlp.geographies(text):
        add(g, "location")
    d = nlp.study_design(text)
    if d:
        add(d.replace("_", " "), "method")
    return list(found.values())


def entities_from_source(src: dict[str, Any]) -> list[dict[str, str]]:
    out = []
    for a in (src.get("authors") or [])[:10]:
        if a and len(a) < 80:
            out.append({"id": entity_id(a, "person"), "name": a, "type": "person", "role": "author"})
    if src.get("venue"):
        out.append({"id": entity_id(src["venue"], "publication"), "name": src["venue"], "type": "publication", "role": "venue"})
    for inst in (src.get("institutions") or [])[:10]:
        out.append({"id": entity_id(inst, "institution"), "name": inst, "type": "institution", "role": "affiliation"})
    return out


def spacy_available() -> bool:
    return _spacy() is not None
