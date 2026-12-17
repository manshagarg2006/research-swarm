"""Academic literature review: evolution, foundations, authors, schools of thought, methods, findings."""

from __future__ import annotations

from collections import Counter
from typing import Any

from sklearn.cluster import KMeans
from sklearn.feature_extraction.text import TfidfVectorizer


def schools_of_thought(papers: list[dict[str, Any]], k: int | None = None) -> list[dict[str, Any]]:
    docs = [f"{p.get('title') or ''}. {p.get('abstract') or ''}" for p in papers]
    if len(docs) < 6:
        return []
    k = k or min(5, max(2, len(docs) // 6))
    vec = TfidfVectorizer(stop_words="english", max_features=3000, ngram_range=(1, 2), min_df=1)
    X = vec.fit_transform(docs)
    km = KMeans(n_clusters=k, n_init=10, random_state=42).fit(X)
    terms = vec.get_feature_names_out()
    out = []
    for i in range(k):
        idx = [j for j, lab in enumerate(km.labels_) if lab == i]
        if not idx:
            continue
        top = km.cluster_centers_[i].argsort()[::-1][:6]
        members = sorted((papers[j] for j in idx), key=lambda p: -(p.get("citations") or 0))
        out.append({"label": ", ".join(terms[t] for t in top[:4]), "terms": [terms[t] for t in top], "size": len(idx),
                    "representative": [{"id": p["id"], "title": p.get("title"), "year": p.get("year")} for p in members[:3]]})
    out.sort(key=lambda c: -c["size"])
    return out


def build_literature_review(sources: list[dict[str, Any]], claims: list[dict[str, Any]],
                            contradictions: list[dict[str, Any]], gaps: list[dict[str, Any]]) -> dict[str, Any]:
    papers = [s for s in sources if s.get("result_type") == "academic"]
    years = Counter(int(p["year"]) for p in papers if p.get("year"))
    foundational = sorted([p for p in papers if p.get("year")], key=lambda p: (-(p.get("citations") or 0), p["year"]))[:8]
    foundational = sorted(foundational, key=lambda p: p["year"])
    recent = sorted([p for p in papers if p.get("year") and p["year"] >= max(years or [0]) - 2],
                    key=lambda p: -(p.get("relevance") or 0))[:8]
    authors: Counter = Counter()
    for p in papers:
        for a in (p.get("authors") or [])[:6]:
            authors[a] += 1 + (p.get("citations") or 0) ** 0.5
    pubtypes = Counter(p.get("pub_type") or "other" for p in papers)
    designs = Counter(((p.get("methodology") or {}).get("design") or "not_stated") for p in papers)
    pids = {p["id"] for p in papers}
    acad_claims = [c for c in claims if c["source_id"] in pids]
    empirical = sorted([c for c in acad_claims if c.get("metrics") or c.get("study_design")],
                       key=lambda c: -(c.get("importance") or 0))[:10]
    acad_claim_ids = {c["id"] for c in acad_claims}
    conflicts = [ct for ct in contradictions if ct["claim_a"] in acad_claim_ids or ct["claim_b"] in acad_claim_ids]
    limitations = [lim for p in papers for lim in ((p.get("methodology") or {}).get("limitations") or [])][:10]
    decades: dict[str, int] = {}
    for y, n in years.items():
        decades[f"{y // 5 * 5}-{y // 5 * 5 + 4}"] = decades.get(f"{y // 5 * 5}-{y // 5 * 5 + 4}", 0) + n
    return {
        "n_papers": len(papers), "timeline": dict(sorted(years.items())), "periods": dict(sorted(decades.items())),
        "foundational": [{"id": p["id"], "title": p.get("title"), "year": p.get("year"), "citations": p.get("citations")} for p in foundational],
        "recent": [{"id": p["id"], "title": p.get("title"), "year": p.get("year")} for p in recent],
        "authors": authors.most_common(12), "publication_types": dict(pubtypes), "designs": dict(designs),
        "schools": schools_of_thought(papers), "empirical_claims": [c["id"] for c in empirical],
        "conflicting": [ct["id"] for ct in conflicts], "limitations": limitations,
        "open_questions": [g["description"] for g in gaps if g.get("status") != "closed"][:10],
        "preprint_share": round(pubtypes.get("preprint", 0) / max(1, len(papers)), 2),
    }
