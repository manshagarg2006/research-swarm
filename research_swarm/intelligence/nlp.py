"""Deterministic NLP primitives (no model downloads required).

Sentence segmentation, keywords, polarity/stance, hedging, negation, numeric
and temporal extraction, study-design cues and geography. spaCy and NLTK are
used opportunistically when installed (see entity_extractor), but nothing here
depends on them, so the whole pipeline runs offline and without Ollama.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

ABBREV = {"e.g", "i.e", "etc", "vs", "al", "fig", "figs", "no", "dr", "mr", "mrs", "ms", "prof", "inc", "ltd", "co",
          "corp", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "approx", "est",
          "u.s", "u.k", "st", "vol", "pp", "ed", "eds", "rev", "dept", "univ", "jr", "sr", "p", "ca", "cf", "resp"}

STOPWORDS = set("""a about above after again against all am an and any are as at be because been before being below between
both but by can could did do does doing down during each few for from further had has have having he her here hers herself
him himself his how i if in into is it its itself just me more most my myself no nor not now of off on once only or other
our ours ourselves out over own same she should so some such than that the their theirs them themselves then there these
they this those through to too under until up very was we were what when where which while who whom why will with would you
your yours yourself yourselves also may might must shall within without across among per via however therefore thus""".split())


def split_sentences(text: str) -> list[str]:
    """Rule-based sentence splitter that respects abbreviations, decimals and initials."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    out, start = [], 0
    for m in re.finditer(r"[.!?]+[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])", text):
        end = m.end()
        prev = text[start:m.start()].split(" ")[-1].lower().rstrip(".")
        if prev in ABBREV or re.fullmatch(r"[a-z]", prev) or re.fullmatch(r"(?:[a-z]\.)+[a-z]?", prev):
            continue
        out.append(text[start:end].strip())
        start = end
    tail = text[start:].strip()
    if tail:
        out.append(tail)
    return [s for s in out if s]


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z][a-z0-9\-]+", (text or "").lower())


def content_terms(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOPWORDS and len(t) > 2]


def keywords(texts: list[str], k: int = 20) -> list[tuple[str, float]]:
    """TF-IDF keywords across ``texts`` (falls back to frequency for 1 text)."""
    if not texts:
        return []
    if len(texts) == 1:
        c = Counter(content_terms(texts[0]))
        total = sum(c.values()) or 1
        return [(w, n / total) for w, n in c.most_common(k)]
    from sklearn.feature_extraction.text import TfidfVectorizer

    vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), max_features=5000, min_df=1, sublinear_tf=True)
    m = vec.fit_transform(texts)
    scores = m.sum(axis=0).A1
    vocab = vec.get_feature_names_out()
    order = scores.argsort()[::-1][:k]
    return [(vocab[i], float(scores[i])) for i in order]


# ---------------------------------------------------------------- polarity
POSITIVE = set("""increase increased increases increasing improving growth grew grow grows growing rise rose rising gain gains improve improved
improves improvement improving benefit benefits beneficial profitable profitability profit profits success successful
succeed succeeded effective effectiveness efficient efficiency outperform outperformed outperforms advantage advantages
opportunity opportunities sustainable viable strong stronger robust boost boosted accelerate accelerated expand expanded
expansion positive positively saves saving savings adoption adopted thrive thriving
promising breakthrough superior enable enables enabled""".split())
NEGATIVE = set("""decrease decreased decreases decline declined declines declining drop dropped fall fell falling loss losses
lose losing lost fail failed fails failure failures unprofitable ineffective inefficient risk risks risky concern concerns
barrier barriers challenge challenges problem problems harm harmful negative negatively weak weaker worse worsen worsened
underperform underperformed unsustainable bubble overhyped hype collapse collapsed shutdown shut bankrupt bankruptcy
layoffs struggle struggled struggling limited limitation limitations threat threats costly expensive burn burned
slowdown slowed stagnant stagnated weakened weakening doubt doubts skeptical criticism criticized bias biased inaccurate""".split())
NEGATORS = {"not", "no", "never", "neither", "nor", "without", "cannot", "can't", "don't", "doesn't", "didn't", "isn't",
            "aren't", "wasn't", "weren't", "hardly", "little", "lack", "lacks", "lacked", "fails", "failed", "failing"}
NULL_RESULT = re.compile(r"no (statistically )?significant|did not (find|show|improve|increase|reduce)|no evidence|"
                         r"not associated|no effect|null result|failed to (replicate|show|find)", re.I)


UP_VERBS = {"increase", "increased", "increases", "increasing", "rose", "rise", "rises", "rising", "grew", "grow", "grows",
            "growing", "higher", "boost", "widened", "widen", "widens", "widening", "expanded", "soared", "boosted", "boosts", "raise", "raised", "doubled", "tripled", "surged", "jumped"}
DOWN_VERBS = {"decrease", "decreased", "decreases", "declined", "decline", "declines", "declining", "fell", "fall", "falls",
              "falling", "reduce", "reduced", "reduces", "reducing", "dropped", "drop", "drops", "lower", "lowered", "cut",
              "cuts", "halved", "shrank", "shrunk", "narrowed", "narrow", "narrows", "narrowing", "shrinking", "contracted",
              "weakened", "weakening", "plunged", "slumped"}
COST_NOUNS = {"cost", "costs", "price", "prices", "loss", "losses", "churn", "risk", "risks", "expense", "expenses",
              "latency", "errors", "error", "emissions", "debt", "burn", "fraud", "barriers", "inflation"}
BENEFIT_NOUNS = {"margin", "margins", "revenue", "revenues", "profit", "profits", "profitability", "growth", "retention",
                 "adoption", "sales", "returns", "productivity", "income", "demand", "valuation", "valuations", "funding",
                 "investment", "earnings", "efficiency", "accuracy", "users", "customers", "market"}


def _directional(toks: list[str], i: int) -> int:
    """+1/-1 if token i is a direction verb applied to a cost/benefit noun nearby, else 0."""
    t = toks[i]
    up, down = t in UP_VERBS, t in DOWN_VERBS
    if not (up or down):
        return 0
    # Bind the verb to the nearest cost/benefit noun ("costs rose, reducing margins": rose->costs,
    # reducing->margins). Ties go to the object after the verb.
    best: tuple[int, str] | None = None
    for d in range(1, 7):
        for j in (i + d, i - d):
            if 0 <= j < len(toks) and (j > i and d <= 4 or j < i):
                w = toks[j]
                if w in COST_NOUNS or w in BENEFIT_NOUNS:
                    best = (d, "cost" if w in COST_NOUNS else "benefit")
                    break
        if best:
            break
    if not best:
        return 0
    cost, benefit = best[1] == "cost", best[1] == "benefit"
    good = (up and benefit) or (down and cost)
    return 1 if good else -1


def polarity(text: str) -> tuple[str, float]:
    """Return (label, score). label in supportive|critical|mixed|neutral.

    Lexicon polarity with negation scope of three tokens, plus directional rules
    ("costs declined" is favourable, "margins declined" unfavourable).
    "Supportive" means the statement reports a favourable outcome for its subject,
    "critical" an unfavourable one. Null results count as critical.
    """
    toks = re.findall(r"[a-z']+", (text or "").lower())
    pos = neg = 0.0
    for i, t in enumerate(toks):
        val = _directional(toks, i)
        if val == 0 and (t in UP_VERBS or t in DOWN_VERBS) and t not in POSITIVE and t not in NEGATIVE:
            continue
        if val == 0:
            val = 1 if t in POSITIVE else -1 if t in NEGATIVE else 0
            if t in COST_NOUNS and t in NEGATIVE:
                continue  # a cost noun alone is not a judgement ("compute costs")
            if (t in BENEFIT_NOUNS or t in COST_NOUNS) and any(
                    w in UP_VERBS or w in DOWN_VERBS for w in toks[max(0, i - 4): i + 5]):
                continue  # governed by a direction verb, which already carries the judgement
        if not val:
            continue
        window = toks[max(0, i - 3):i]
        if any(w in NEGATORS for w in window) and t not in ("fails", "failed", "failing"):
            val = -val
        if val > 0:
            pos += 1
        else:
            neg += 1
    if NULL_RESULT.search(text or ""):
        neg += 2
    if pos == 0 and neg == 0:
        return "neutral", 0.0
    score = (pos - neg) / (pos + neg)
    if pos and neg and abs(score) < 0.34:
        return "mixed", score
    return ("supportive" if score > 0 else "critical"), score


HEDGES = re.compile(r"\b(may|might|could|possibly|perhaps|likely|unlikely|suggests?|suggested|indicates?|appears?|seems?|"
                    r"potentially|preliminary|estimated|approximately|roughly|around|expected to|projected|forecast|"
                    r"believed|reportedly|allegedly|it is thought|uncertain|tentative|speculat\w*)\b", re.I)


def hedges(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in HEDGES.finditer(text or "")})


def has_negation(text: str) -> bool:
    return any(t in NEGATORS for t in re.findall(r"[a-z']+", (text or "").lower()))


# --------------------------------------------------------------- numerics
SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9, "b": 1e9,
         "trillion": 1e12, "tn": 1e12, "lakh": 1e5, "lakhs": 1e5, "crore": 1e7, "crores": 1e7}
CURRENCY = {"$": "USD", "us$": "USD", "usd": "USD", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "₹": "INR",
            "inr": "INR", "rs": "INR", "rs.": "INR", "¥": "JPY", "yuan": "CNY", "rmb": "CNY"}
NUM_RE = re.compile(
    r"(?P<cur>US\$|\$|€|£|₹|¥|USD|EUR|GBP|INR|Rs\.?)?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?"
    r"(?P<scale>trillion|billion|million|thousand|crores?|lakhs?|bn|mn|tn|[kKmMbB](?![a-zA-Z]))?\s?"
    r"(?P<unit>%|percent|per cent|percentage points?|pp|x|fold|times|years?|months?|days?|hours?|users|customers|"
    r"companies|firms|startups|employees|people|participants|patients|respondents|USD|dollars|euros|rupees|GW|MW|kWh|tons?)?",
    re.I)


def extract_numbers(text: str) -> list[dict[str, Any]]:
    out = []
    for m in NUM_RE.finditer(text or ""):
        raw = m.group(0).strip()
        num_s = m.group("num").replace(",", "")
        try:
            value = float(num_s)
        except ValueError:
            continue
        cur = (m.group("cur") or "").lower()
        scale = (m.group("scale") or "").lower()
        unit = (m.group("unit") or "").lower()
        if not cur and not scale and not unit:
            if 1900 <= value <= 2100 and float(value).is_integer():
                continue  # bare years are temporal, not metrics
            if value < 10 and float(value).is_integer():
                continue  # list numbering, counts like "3 ways" add noise
        kind = "number"
        if unit in ("%", "percent", "per cent"):
            kind, unit = "percent", "%"
        elif unit.startswith("percentage point") or unit == "pp":
            kind, unit = "percentage_points", "pp"
        elif cur or unit in ("usd", "dollars", "euros", "rupees"):
            kind = "currency"
            unit = CURRENCY.get(cur, {"dollars": "USD", "euros": "EUR", "rupees": "INR"}.get(unit, unit.upper() or "USD"))
        elif unit in ("x", "fold", "times"):
            kind, unit = "multiple", "x"
        elif unit.startswith(("year", "month", "day", "hour")):
            kind = "duration"
        elif unit:
            kind = "count"
        mult = SCALE.get(scale, 1.0)
        out.append({"raw": raw, "value": value, "scale": scale or None, "normalized": value * mult, "unit": unit or None,
                    "kind": kind})
    return out


YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-6]\d)\b")
FORECAST_RE = re.compile(r"\b(by|in|until|through)\s+(20[2-6]\d)\b.*\b(will|expected|projected|forecast|could|should)|"
                         r"\b(will|expected to|projected to|forecast to|set to)\b.*\b(by|in)\s+(20[2-6]\d)\b", re.I)


def years(text: str) -> list[int]:
    return sorted({int(y) for y in YEAR_RE.findall(text or "")})


def time_period(text: str) -> str | None:
    m = re.search(r"\b(?:between|from)\s+(19|20)(\d{2})\s+(?:and|to|-|–)\s+(19|20)(\d{2})\b", text or "")
    if m:
        return f"{m.group(1)}{m.group(2)}-{m.group(3)}{m.group(4)}"
    ys = years(text)
    if len(ys) == 1:
        return str(ys[0])
    if ys:
        return f"{ys[0]}-{ys[-1]}"
    return None


def forecast_year(text: str) -> int | None:
    m = FORECAST_RE.search(text or "")
    if not m:
        return None
    ys = [int(g) for g in m.groups() if g and g.isdigit() and len(g) == 4]
    return max(ys) if ys else None


# ------------------------------------------------------- study design & scope
DESIGNS = [
    ("meta_analysis", r"meta-analys[ie]s|meta analys[ie]s"),
    ("systematic_review", r"systematic review|scoping review"),
    ("randomized_controlled_trial", r"randomi[sz]ed (controlled )?trial|\bRCT\b"),
    ("quasi_experimental", r"difference-in-differences|regression discontinuity|instrumental variable|natural experiment|quasi-experiment"),
    ("cohort", r"cohort study|longitudinal|panel data"),
    ("cross_sectional_survey", r"\bsurvey(ed)?\b|questionnaire|respondents"),
    ("case_study", r"case stud(y|ies)"),
    ("qualitative_interviews", r"interviews?|focus groups?|qualitative"),
    ("simulation_modelling", r"simulation|agent-based model|scenario model|forecast model"),
    ("experiment", r"\bexperiment(s|al)?\b|a/b test"),
    ("market_estimate", r"market research|market size|analyst estimate|according to (gartner|idc|mckinsey|statista|forrester)"),
]


def study_design(text: str) -> str | None:
    for name, pat in DESIGNS:
        if re.search(pat, text or "", re.I):
            return name
    return None


SAMPLE_RE = re.compile(r"\b(?:n\s?=\s?(\d[\d,]*)|(?:sample|survey|study) of (\d[\d,]*)\s+(\w+)|(\d[\d,]*)\s+(participants|respondents|"
                       r"firms|companies|patients|subjects|startups|enterprises|users|households|individuals|executives))", re.I)


def sample_size(text: str) -> tuple[int | None, str | None]:
    m = SAMPLE_RE.search(text or "")
    if not m:
        return None, None
    num = next((g for g in (m.group(1), m.group(2), m.group(4)) if g), None)
    pop = m.group(3) or m.group(5)
    try:
        return int(num.replace(",", "")) if num else None, (pop.lower() if pop else None)
    except ValueError:
        return None, None


COUNTRIES = ["India", "China", "United States", "USA", "U.S.", "US", "United Kingdom", "UK", "Germany", "France", "Japan",
             "Brazil", "Canada", "Australia", "Singapore", "Indonesia", "Nigeria", "Kenya", "South Africa", "Mexico",
             "Israel", "South Korea", "Korea", "Europe", "European Union", "EU", "Africa", "Asia", "Latin America",
             "Southeast Asia", "Middle East", "Saudi Arabia", "UAE", "Vietnam", "Bangladesh", "Pakistan", "Italy",
             "Spain", "Netherlands", "Sweden", "Switzerland", "Russia", "Turkey", "Egypt", "Philippines", "Thailand",
             "Malaysia", "Argentina", "Chile", "Colombia", "global", "worldwide", "Bengaluru", "Bangalore", "Mumbai",
             "Delhi", "Silicon Valley", "California", "London", "Beijing", "Shenzhen"]
_COUNTRY_RE = re.compile(r"\b(" + "|".join(re.escape(c) for c in sorted(COUNTRIES, key=len, reverse=True)) + r")\b")
GEO_CANON = {"USA": "United States", "U.S.": "United States", "US": "United States", "UK": "United Kingdom",
             "EU": "European Union", "Korea": "South Korea", "Bangalore": "Bengaluru", "worldwide": "global"}


def geographies(text: str) -> list[str]:
    found = []
    for m in _COUNTRY_RE.finditer(text or ""):
        g = GEO_CANON.get(m.group(1), m.group(1))
        if g == "United States" and m.group(1) == "US" and not re.search(r"\bUS\b(?![-\w])", text):
            continue
        if g not in found:
            found.append(g)
    return found


CAUSAL_RE = re.compile(r"\b(due to|because of|because|driven by|caused by|as a result of|owing to|attributed to|leads? to|results? in)\b\s+([^,.;]{3,80})", re.I)
DEFINITION_RE = re.compile(r"\b(is defined as|refers to|we define|defined here as|means)\b", re.I)


def causal_explanations(text: str) -> list[str]:
    return [m.group(2).strip().lower() for m in CAUSAL_RE.finditer(text or "")]


BOILERPLATE = re.compile(r"cookie|subscribe|sign up|newsletter|click here|all rights reserved|privacy policy|terms of (use|service)|"
                         r"javascript|log ?in|download (the )?app|advertisement|related articles|share this|follow us|"
                         r"read more|copyright ©", re.I)


# ---------------------------------------------------------------- headings and claim kind
SECTION_WORDS = {"ABSTRACT", "INTRODUCTION", "BACKGROUND", "METHOD", "METHODS", "METHODOLOGY", "RESULTS", "FINDINGS",
                 "DISCUSSION", "CONCLUSION", "CONCLUSIONS", "SUMMARY", "IMPLICATIONS", "LIMITATIONS", "RECOMMENDATIONS",
                 "KEYWORDS", "OBJECTIVE", "OBJECTIVES", "PURPOSE", "CONTEXT", "AIMS", "OVERVIEW"}
_CAPS_RUN = re.compile(r"^((?:[A-Z][A-Z\-&/]{1,}\s+){1,8})(?=[A-Z][a-z])")
_NUM_HEADING = re.compile(r"^\d+(?:\.\d+)*\.?\s+")
_TITLE_WORD = re.compile(r"^(?:[A-Z][\w\-/:]*|and|of|for|in|the|to|on|with|&|a|an|vs\.?)$")


def strip_heading_prefix(sentence: str) -> str:
    """Remove a section heading that PDF extraction glued to the start of a sentence.

    "CONCLUSION This review ..." -> "This review ..."; "3.2.3 Machine Learning for Governance To predict ..."
    -> "To predict ...". The result is still a verbatim substring of the source text.
    """
    s = sentence
    m = _CAPS_RUN.match(s)
    if m:
        words = m.group(1).split()
        if len(words) >= 2 and sum(len(w) >= 3 for w in words) >= 2 or (len(words) == 1 and words[0].strip(":") in SECTION_WORDS):
            s = s[m.end():]
    m = _NUM_HEADING.match(s)
    if m and not re.match(r"^\d+(?:\.\d+)?\s*(?:%|percent|per cent|million|billion|crore|lakh)", s):
        rest = s[m.end():].split(" ")
        run = 0
        while run < len(rest) and run < 14 and _TITLE_WORD.match(rest[run]):
            run += 1
        if run >= 3:  # heading words, then the sentence starts at the last capitalised word
            last = max(i for i in range(run) if rest[i][:1].isupper())
            s = " ".join(rest[last:])
        else:
            s = s[m.end():]
    return s.strip()


_SELF_REF = re.compile(r"^(?:in )?(?:this|the present|the current|our) (?:systematic |scoping |literature |narrative )?"
                       r"(?:study|paper|review|article|research|work|analysis|chapter|report|survey|thesis|section)\b", re.I)
_FINDING_VERB = re.compile(r"\b(?:find|finds|found|show|shows|showed|shown|reveal|reveals|revealed|indicate|indicates|indicated|"
                           r"suggest|suggests|suggested|conclude|concludes|concluded|demonstrate|demonstrates|demonstrated|"
                           r"confirm|confirms|confirmed|highlight|highlights|evidence that|results? in)\b", re.I)
_METHOD_CUES = re.compile(
    r"\b(?:search strateg(?:y|ies)|were (?:searched|screened|included|excluded|collected|coded|interviewed|surveyed|recruited)|"
    r"was (?:collected|obtained|coded|conducted)|data (?:were|was) (?:collected|obtained|gathered|analy[sz]ed)|"
    r"(?:k-fold )?cross-validation|is (?:performed|employed|used|applied) (?:over|to|for|on)|are employed|"
    r"we (?:use|used|employ|employed|propose|proposed|conduct|conducted|develop|developed|present|presented|adopt|adopted)|"
    r"(?:the|this|our) (?:methodology|approach|framework|model) (?:offers|uses|employs|involves|combines|is based)|"
    r"boolean operators|inclusion criteria|exclusion criteria|semi-structured interviews were|"
    r"the remainder of (?:this|the) paper|is organi[sz]ed as follows|the following sections?|research design|"
    r"(?:study|research|paper|review|analysis) (?:employed|employs|used|uses|adopted|adopts|applied|applies|utili[sz]ed))\b",
    re.I)


def claim_kind(sentence: str) -> str:
    """'methodology' for a source describing its own design or procedure; otherwise 'finding'.

    Self-descriptions are valid provenance but do not answer the research question.
    A self-reference that reports a result ("This study finds that ...") is a finding.
    """
    if _METHOD_CUES.search(sentence) and not _FINDING_VERB.search(sentence):
        return "methodology"
    if _SELF_REF.search(sentence) and not _FINDING_VERB.search(sentence):
        return "methodology"
    return "finding"


_VERB = re.compile(
    r"\b(?:is|are|was|were|be|been|being|has|have|had|will|would|can|could|may|might|should|must|shall|does|do|did|"
    r"\w{3,}ed|(?:show|increase|decrease|reduce|grow|rise|fall|lead|account|remain|reach|represent|offer|require|"
    r"provide|enable|drive|generate|use|make|help|allow|cost|earn|raise|cut|create|capture|depend|compete|replicate|"
    r"exceed|outperform|achieve|charge|sell|serve|face|lack|need|struggle|scale|adopt|deploy|invest|spend|pay|save|"
    r"indicate|suggest|find|reveal|estimate|expect|project|report|note|argue|claim)s?|grew|rose|fell|led|made|paid|"
    r"cut|spent|sold|found|drove|took|gave|won|lost|met|held|kept|saw|became|began)\b", re.I)
_CAPTION = re.compile(r"^(?:Figure|Fig\.|Exhibit|Chart|Source)\s*\d*[:.]", re.I)


_REFERENCE_ENTRY = re.compile(
    r"https?://|\bdoi:\s*10\.|\b10\.\d{4,9}/\S+|\b\d+\(\d+\),?\s*\d+[-–]\d+|"   # URL, DOI, volume(issue), pages
    r"\b[A-Z][a-z]+,\s(?:[A-Z]\.\s?){1,3}(?:,|\(|&|and)|\bet al\.,?\s*\(?\d{4}")       # "Sharma, M. (" / "et al. 2021"
REFERENCE_SECTIONS = re.compile(r"^\s*(?:\d+\.?\s*)?(?:references|bibliography|works cited|literature cited|notes|endnotes)\b", re.I)


def is_reference_entry(sentence: str) -> bool:
    """Bibliography entries: two or more citation markers (URL, DOI, volume/pages, author initials)."""
    return len(_REFERENCE_ENTRY.findall(sentence)) >= 2


def is_statement(sentence: str) -> bool:
    """A claim must be a statement: not a title, caption or reference entry without a verb."""
    return bool(_VERB.search(sentence)) and not _CAPTION.match(sentence) and not is_reference_entry(sentence)


def is_garbled_table_row(text: str) -> bool:
    """Table rows that PDF extraction mangled (two or more empty cells)."""
    cells = [c.strip() for c in text.split("|")]
    return text.count("|") >= 2 and sum(1 for c in cells[1:-1] if not c) >= 2
