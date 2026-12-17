"""Report and dataset generation (Outputs A-F) in Markdown, HTML, PDF, DOCX, CSV, JSON and XLSX.

Citations take the form ``[S3 · clm_…]``: ``S3`` is a numbered reference to a
retrieved source record, ``clm_…`` the claim ID in the evidence dossier. Only
sources that were actually retrieved by a search or document fetch can be
referenced; page numbers come only from document extraction.
"""

from __future__ import annotations

import csv
import html
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..intelligence.contradiction_detector import CATEGORIES
from ..intelligence.coverage_analyzer import evidence_bands
from ..intelligence.quantitative_analyzer import group_comparable, metric_records
from ..storage.repositories import Repository
from .debate_matrix import COLUMNS as MATRIX_COLUMNS
from .debate_matrix import matrix_rows
from .evidence_dossier import CLAIM_COLUMNS, dossier_rows
from .literature_review import build_literature_review
from .thematic_synthesis import build_themes, key_findings

ANALYTICAL = "*Analytical interpretation derived from the evidence above; not itself a verified fact.*"


# ------------------------------------------------------------------ data
def collect(repo: Repository, run_id: str) -> dict[str, Any]:
    run = repo.get_run(run_id)
    if not run:
        raise KeyError(f"unknown run {run_id}")
    plan = run.get("plan") or {}
    sources = repo.sources(run_id)
    hits = repo.source_hits(run_id)
    agg: dict[str, dict[str, set]] = {}
    for h in hits:
        a = agg.setdefault(h["source_id"], {"providers": set(), "queries": set(), "agents": set(), "angles": set()})
        a["providers"].add(h["provider"])
        a["queries"].add(h["query"])
        a["agents"].add(h["agent_id"])
        a["angles"].add(h["angle"])
    for s in sources:
        a = agg.get(s["id"], {})
        s["providers"] = sorted(x for x in a.get("providers", []) if x)
        s["queries"] = sorted(x for x in a.get("queries", []) if x)
        s["agents"] = sorted(x for x in a.get("agents", []) if x)
        s["angles"] = sorted(x for x in a.get("angles", []) if x)
    claims = repo.claims(run_id)
    return {
        "run": run, "plan": plan, "sources": sources, "sources_by_id": {s["id"]: s for s in sources}, "claims": claims,
        "claims_by_id": {c["id"]: c for c in claims}, "contradictions": repo.contradictions(run_id), "gaps": repo.gaps(run_id),
        "entities": repo.entities(run_id), "relations": repo.relations(run_id), "documents": repo.documents(run_id),
        "searches": repo.searches(run_id), "findings": repo.findings(run_id), "debates": repo.debates(run_id),
        "verification_log": repo.verification_log(run_id), "agents": repo.agent_states(run_id),
        "quality": run.get("quality") or {}, "counts": repo.run_counts(run_id),
    }


class Citer:
    """Assigns S-numbers to sources in order of first citation."""

    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.order: list[str] = []

    def ref(self, source_id: str) -> str:
        if source_id not in self.order:
            self.order.append(source_id)
        return f"S{self.order.index(source_id) + 1}"

    def cite(self, claim_id: str) -> str:
        c = self.data["claims_by_id"].get(claim_id)
        if not c:
            return ""
        return f"[{self.ref(c['source_id'])} · {claim_id}]"

    def claim_line(self, claim_id: str, with_status: bool = True) -> str:
        c = self.data["claims_by_id"].get(claim_id)
        if not c:
            return ""
        status = f" — *{c.get('verification')}, {c.get('evidence_basis')}*" if with_status else ""
        loc = f", p. {c['page']}" if c.get("page") else ""
        return f"“{c['text']}” {self.cite(claim_id)}{loc}{status}"


def _fmt_authors(authors: list[str] | None) -> str:
    a = [x for x in (authors or []) if x]
    if not a:
        return ""
    return (", ".join(a[:3]) + (" et al." if len(a) > 3 else "")) + ". "


def reference_entry(n: str, s: dict[str, Any]) -> str:
    year = f"({s['year']}). " if s.get("year") else "(n.d.). "
    venue = f"*{s['venue']}*. " if s.get("venue") else ""
    doi = f"https://doi.org/{s['doi']}" if s.get("doi") else ""
    link = doi or s.get("url") or ""
    via = ", ".join(s.get("providers") or []) or "document fetch"
    access = s.get("full_text_status") or "not_attempted"
    return (f'<a id="ref-{n}"></a>**[{n}]** {_fmt_authors(s.get("authors"))}{year}{s.get("title") or s.get("domain")}. {venue}'
            f"{link}  \n  <small>Retrieved via {via}; full text: {access}; type: {s.get('pub_type') or s.get('result_type')}; "
            f"source id `{s['id']}`</small>")


def _table(headers: list[str], rows: list[list[Any]]) -> str:
    def cell(x: Any) -> str:
        return str("" if x is None else x).replace("|", "\\|").replace("\n", " ")
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(cell(x) for x in r) + " |" for r in rows]
    return "\n".join(out)


# --------------------------------------------------------------- sections
def coverage_audit(data: dict[str, Any], availability: dict[str, Any] | None) -> str:
    by: dict[str, Counter] = {}
    for s in data["searches"]:
        by.setdefault(s["provider"], Counter())[s["status"]] += 1
    rows = []
    for p, cnt in sorted(by.items()):
        searched = cnt.get("ok", 0) + cnt.get("empty", 0)
        results = sum(x["n_results"] or 0 for x in data["searches"] if x["provider"] == p)
        rows.append([p, "yes" if searched else "**no**", searched, results,
                     ", ".join(f"{k}: {v}" for k, v in cnt.items() if k not in ("ok", "empty")) or "-"])
    lines = [_table(["Provider", "Searched", "Successful queries", "Results", "Failures"], rows)]
    unconf = (data["plan"].get("provider_availability") or {}).get("unconfigured") or {}
    if unconf:
        lines.append("\n**Not searched (requires configuration):** " + "; ".join(f"{k} — {v}" for k, v in unconf.items()))
    never = sorted(set((availability or {}).keys()) - set(by) - set(unconf)) if availability else []
    if never:
        lines.append(f"\n**Available but not used in this run:** {', '.join(never)}")
    docs = data["documents"]
    dstat = Counter(d["status"] for d in docs)
    lines.append(f"\n**Documents:** {len(docs)} retrieval attempts — " + ", ".join(f"{k}: {v}" for k, v in dstat.items()))
    return "\n".join(lines)


def svg_bar(title: str, items: list[tuple[str, int]], width: int = 640) -> str:
    if not items:
        return ""
    mx = max(v for _, v in items) or 1
    h = 26 * len(items) + 40
    bars = []
    for i, (label, v) in enumerate(items):
        y = 30 + i * 26
        w = int((width - 230) * v / mx)
        bars.append(f'<text x="0" y="{y + 14}" font-size="12">{html.escape(str(label))[:28]}</text>'
                    f'<rect x="200" y="{y}" width="{w}" height="18" rx="3" fill="#4f6bed"/>'
                    f'<text x="{205 + w}" y="{y + 14}" font-size="12">{v}</text>')
    return (f'<svg role="img" aria-label="{html.escape(title)}" width="{width}" height="{h}" xmlns="http://www.w3.org/2000/svg" '
            f'font-family="system-ui, sans-serif"><text x="0" y="16" font-size="14" font-weight="600">{html.escape(title)}</text>'
            + "".join(bars) + "</svg>")


def executive_report(data: dict[str, Any], citer: Citer, themes: list[dict[str, Any]], *,
                     availability: dict[str, Any] | None = None) -> str:
    run, plan, counts, q = data["run"], data["plan"], data["counts"], data["quality"]
    cb = data["claims_by_id"]
    kf = key_findings(themes, cb, 10)
    bands = evidence_bands(data["claims"])
    L: list[str] = []
    L.append(f"# Research Report: {run['topic']}\n")
    L.append(f"Run `{run['id']}` · mode **{run['mode']}** · generated "
             f"{datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}\n")
    L.append("> **How to read this report.** Every factual statement quotes a retrieved source and carries a citation "
             "`[S# · claim-id]`. Verification statuses describe how well a claim is grounded and independently corroborated, "
             "not whether it is true. Text marked *analytical interpretation* is reasoning about the evidence. "
             "High-stakes decisions require qualified human review.\n")
    # 1 executive summary
    L.append("## 1. Executive summary\n")
    L.append(f"The investigation examined {counts['sources']} sources ({counts['documents']} documents read in full), "
             f"extracted {counts['claims']} source-grounded claims and identified {counts['contradictions']} disagreements "
             f"between independent sources. Research-process quality: **{q.get('overall', 'n/a')}/100 ({q.get('tier', 'n/a')})** — "
             "a measure of breadth and traceability, not of truth.\n")
    L.append(f"Evidence profile: {bands['high_quality']} high-quality (verified/strongly supported), {bands['moderate_quality']} "
             f"moderate, {bands['conflicting']} conflicting, {bands['weak']} weak/outdated, {bands['unverified']} unverified claims.\n")
    if kf:
        L.append("**Most important findings (by evidence strength):**\n")
        for f in kf[:6]:
            L.append(f"- **{f['label']}** ({f['angle']}): {citer.claim_line(f['claim_id'], with_status=False)}")
    else:
        L.append("No claim reached a level of evidence that could be summarised. See research gaps.")
    L.append(f"\n**Why the run stopped:** {plan.get('stop_reason') or run.get('stop_reason') or 'n/a'}\n")
    # 2 objective
    L.append("## 2. Research objective\n")
    L.append(f"{run['topic']}\n")
    if plan.get("hypotheses"):
        hm = {h.get("method") for h in plan["hypotheses"]}
        L.append("**Competing hypotheses examined** ("
                 + ("proposed by the local model" if hm == {"local_model"} else "generated from the research angles by template")
                 + "):\n")
        for h in plan["hypotheses"]:
            L.append(f"- {h.get('id', '')}: {h.get('statement')} — *alternative:* {h.get('alternative', '')}")
    # 3 methodology
    L.append("\n## 3. Research methodology\n")
    agents = data["agents"]
    ran = [a for a in agents if a.get("status") in ("done", "failed")]
    L.append(f"- Mode `{run['mode']}`; {len(ran)} agents executed ({sum(1 for a in agents if a.get('dynamic'))} dynamically created); "
             f"angles planned by {plan.get('planning_method', 'n/a')}.")
    L.append(f"- Research angles: {', '.join(a['name'] for a in plan.get('angles', []))}.")
    L.append(f"- Waves executed: {', '.join(plan.get('waves_executed', [])) or 'n/a'}.")
    if plan.get("local_model"):
        L.append(f"- Local model: {plan['local_model']} via Ollama (planning, query expansion, debate classification, "
                 "theme drafting; every model output was checked against stored claims).")
    elif plan.get("local_model_unavailable"):
        L.append(f"- Local model: requested but unavailable ({plan['local_model_unavailable']}); "
                 "all steps used the deterministic NLP fallback.")
    else:
        L.append("- Local model: not used; all steps used the deterministic NLP fallback.")
    L.append("- Claims are verbatim sentences from retrieved text; verification checks grounding in the retrieved text and "
             "corroboration by independent origins (a paper by DOI, a record on an aggregator, otherwise a website). "
             "Agent agreement is not counted as evidence. Statements describing a source's own methods are kept in the "
             "evidence dossier but are not presented as findings.")
    mem = plan.get("memory_reuse") or {}
    if mem.get("related_runs"):
        L.append(f"- Research memory: {len(mem['related_runs'])} related earlier run(s); {mem.get('reused_claims', 0)} claims reused "
                 f"with original provenance and re-verified ({mem.get('outdated', 0)} marked outdated).")
    # 4 coverage
    L.append("\n## 4. Search coverage audit\n")
    L.append(coverage_audit(data, availability))
    # 5 key findings
    L.append("\n## 5. Key findings\n")
    for f in kf:
        L.append(f"- **[{f['label']}]** {citer.claim_line(f['claim_id'])}")
    if not kf:
        L.append("_No findings met the evidence threshold._")
    # 6 thematic analysis
    L.append("\n## 6. Detailed thematic analysis\n")
    for t in themes:
        L.append(f"### {t['angle']}\n")
        L.append(t["summary"] + "\n")
        if t.get("paragraph"):
            para = re.sub(r"\[(clm_[0-9a-f]+)\]", lambda m: citer.cite(m.group(1)), t["paragraph"])
            L.append(f"{para}\n\n*Paragraph drafted by the local model from the cited claims only; citations were validated.*\n")
        if t["uncertainty"]:
            L.append(f"*Uncertainty:* {'; '.join(t['uncertainty'])}.\n")
    # 7/8 supporting & opposing
    L.append("## 7. Supporting evidence\n")
    for t in themes:
        if t["supporting"]:
            L.append(f"**{t['angle']}**\n")
            L += [f"- {citer.claim_line(cid)}" for cid in t["supporting"]]
            L.append("")
    L.append("## 8. Opposing evidence\n")
    any_opp = False
    for t in themes:
        if t["opposing"]:
            any_opp = True
            L.append(f"**{t['angle']}**\n")
            L += [f"- {citer.claim_line(cid)}" for cid in t["opposing"]]
            L.append("")
    if not any_opp:
        L.append("_No opposing evidence was found. This may reflect search limits rather than consensus._\n")
    # 9 contradictions
    L.append("## 9. Contradictions and debates\n")
    cts = sorted(data["contradictions"], key=lambda c: {"high": 0, "medium": 1, "low": 2}.get(c["severity"], 3))
    if not cts:
        L.append("_No disagreements with an explicit conflict signal were detected between independent sources._\n")
    for ct in cts[:12]:
        d = ct.get("debate") or {}
        L.append(f"### {CATEGORIES.get(ct['category'], ct['category'])} — severity {ct['severity']}, {ct.get('genuine')}\n")
        L.append(f"- **A:** {citer.claim_line(ct['claim_a'])}")
        L.append(f"- **B:** {citer.claim_line(ct['claim_b'])}")
        L.append(f"- Methods: A={d.get('C_methodologies', {}).get('A')}; B={d.get('C_methodologies', {}).get('B')} · "
                 f"Dates: A={d.get('D_publication_dates', {}).get('A')}; B={d.get('D_publication_dates', {}).get('B')} · "
                 f"Geography: A={d.get('G_geographies', {}).get('A')}; B={d.get('G_geographies', {}).get('B')}")
        if ct.get("debate", {}).get("numeric"):
            n = ct["debate"]["numeric"]
            L.append(f"- Numbers: {n['a']} vs {n['b']} (relative difference {n['relative_difference']:.0%})")
        L.append(f"- Signals: {', '.join(d.get('signals', []))}; resolution: **{ct.get('resolution')}**")
        L.append(f"- Further research: {ct.get('followup')}\n")
    if len(cts) > 12:
        L.append(f"_{len(cts) - 12} further disagreements are listed in the disagreement matrix._\n")
    # 10 quantitative
    L.append("## 10. Quantitative findings\n")
    groups = [g for g in group_comparable(metric_records(data["claims"])) if g["n"] >= 1][:12]
    if groups:
        rows = []
        for g in groups:
            cites = " ".join(citer.cite(i["claim_id"]) for i in g["items"][:3])
            rows.append([g["metric"], g["unit"], g["n"], g["independent_sources"], f"{g['min']:,.4g}", f"{g['max']:,.4g}",
                         "yes" if g["divergent"] else "no", cites])
        L.append(_table(["Metric context", "Unit", "Values", "Sources", "Min", "Max", "Divergent", "Citations"], rows))
        L.append("\n*Values are normalised (e.g. billion → 1e9). Grouping is by shared context words; check definitions before comparing.*\n")
    else:
        L.append("_No numeric evidence was extracted._\n")
    # 11 limitations
    L.append("## 11. Methodological limitations\n")
    unv = bands["unverified"]
    lim = [f"{unv} of {len(data['claims'])} claims are unverified (mostly search snippets or unread sources).",
           "Claim extraction and polarity are rule-based (no model judgement) and can misread complex sentences.",
           "Paywalled, bot-protected or robots-disallowed documents were not retrieved and are reported as such.",
           "Search coverage depends on which providers were reachable (see section 4)."]
    if not plan.get("local_model"):
        lim.append("No local LLM was used; planning and synthesis used deterministic fallbacks.")
    lim += [f"Agent {a['agent_id']} failed: {a.get('last_error')}" for a in agents if a.get("status") == "failed"][:5]
    L += [f"- {x}" for x in lim]
    # 12 gaps
    L.append("\n## 12. Research gaps\n")
    gaps = data["gaps"]
    if gaps:
        L += [f"- **{g.get('kind')}** ({g.get('angle') or 'general'}): {g['description']} — status *{g.get('status')}*" for g in gaps[:15]]
    else:
        L.append("_No gaps recorded._")
    # 13/14 implications & recommendations
    L.append("\n## 13. Strategic implications\n")
    L.append(ANALYTICAL + "\n")
    for t in themes:
        if t["strength"] in ("strong", "moderate") and t["supporting"]:
            L.append(f"- **{t['angle']}**: the evidence base is {t['strength']}; decisions can lean on the supported claims "
                     f"({', '.join(citer.cite(c) for c in t['supporting'][:2])}) while monitoring the opposing evidence.")
        elif t["disputed"]:
            L.append(f"- **{t['angle']}**: sources disagree; treat conclusions as provisional until the disagreement is resolved.")
        elif t["n_claims"] == 0:
            L.append(f"- **{t['angle']}**: no evidence was found; any position here would be speculative.")
        else:
            L.append(f"- **{t['angle']}**: evidence is {t['strength']}; avoid strong commitments based on it.")
    L.append("\n## 14. Recommendations\n")
    L.append(ANALYTICAL + "\n")
    recs = []
    weak = [t["angle"] for t in themes if t["strength"] in ("weak", "none")]
    if weak:
        recs.append(f"Commission further research on: {', '.join(weak)} (evidence currently weak or absent).")
    if data["contradictions"]:
        recs.append("Resolve the high-severity disagreements in section 9 by tracing each figure to its original dataset.")
    if bands["unverified"] > bands["high_quality"]:
        recs.append("Read the primary documents behind unverified claims before relying on them.")
    recs.append("Have a domain expert review the key findings and the evidence dossier before acting.")
    L += [f"{i + 1}. {r}" for i, r in enumerate(recs)]
    # 15 agenda
    L.append("\n## 15. Future research agenda\n")
    agenda = [ct.get("followup") for ct in cts[:5] if ct.get("followup")]
    agenda += [f"{g['description']}" for g in gaps if g.get("status") != "closed"][:6]
    L += [f"- {a}" for a in dict.fromkeys(agenda)] or ["- No open items."]
    # 16 references
    L.append("\n## 16. References\n")
    L.append("_Only sources cited above are listed. The full source database is exported separately._\n")
    for i, sid in enumerate(citer.order):
        s = data["sources_by_id"].get(sid)
        if s:
            L.append(reference_entry(f"S{i + 1}", s) + "\n")
    return "\n".join(L)


def literature_report(data: dict[str, Any], citer: Citer) -> str:
    lr = build_literature_review(data["sources"], data["claims"], data["contradictions"], data["gaps"])
    sb = data["sources_by_id"]
    L = [f"# Academic Literature Review: {data['run']['topic']}\n",
         f"{lr['n_papers']} scholarly records retrieved (preprint share {lr['preprint_share']:.0%}).\n"]
    L.append("## Research evolution\n")
    if lr["periods"]:
        L.append(_table(["Period", "Publications"], [[k, v] for k, v in lr["periods"].items()]))
    L.append("\n## Foundational publications\n")
    for p in lr["foundational"]:
        L.append(f"- {p['title']} ({p['year']}; {p.get('citations') or 0} citations) [{citer.ref(p['id'])}]")
    L.append("\n## Important recent findings\n")
    for p in lr["recent"]:
        L.append(f"- {p['title']} ({p['year']}) [{citer.ref(p['id'])}]")
    L.append("\n## Important authors\n")
    L.append(", ".join(f"{a} ({w:.0f})" for a, w in lr["authors"]) or "_n/a_")
    L.append("\n\n*Weight = papers + √citations in this corpus; not a global influence measure.*\n")
    L.append("## Major schools of thought\n")
    if lr["schools"]:
        for s in lr["schools"]:
            reps = "; ".join(f"{r['title']} ({r['year']}) [{citer.ref(r['id'])}]" for r in s["representative"])
            L.append(f"- **{s['label']}** — {s['size']} papers. Representative: {reps}")
        L.append("\n*Clusters are derived from TF-IDF of titles/abstracts (k-means); labels are the top terms.*\n")
    else:
        L.append("_Too few papers to cluster._\n")
    L.append("## Research methodology\n")
    L.append(_table(["Design", "Papers"], [[k, v] for k, v in sorted(lr["designs"].items(), key=lambda x: -x[1])]))
    L.append("\n" + _table(["Publication type", "Papers"], [[k, v] for k, v in sorted(lr["publication_types"].items(), key=lambda x: -x[1])]))
    L.append("\n## Empirical findings\n")
    L += [f"- {citer.claim_line(c)}" for c in lr["empirical_claims"]] or ["_No empirical claims extracted from academic sources._"]
    L.append("\n## Conflicting findings\n")
    cts = {c["id"]: c for c in data["contradictions"]}
    for cid in lr["conflicting"][:8]:
        ct = cts[cid]
        L.append(f"- {CATEGORIES.get(ct['category'])}: {citer.claim_line(ct['claim_a'], False)} **vs** {citer.claim_line(ct['claim_b'], False)}")
    if not lr["conflicting"]:
        L.append("_No conflicts detected among academic claims._")
    L.append("\n## Research limitations (as stated by authors)\n")
    L += [f"- {x}" for x in lr["limitations"]] or ["_No limitation statements were extracted._"]
    L.append("\n## Unanswered questions and future directions\n")
    L += [f"- {x}" for x in lr["open_questions"]] or ["_None recorded._"]
    L.append("\n## References\n")
    for i, sid in enumerate(citer.order):
        if sid in sb:
            L.append(reference_entry(f"S{i + 1}", sb[sid]) + "\n")
    return "\n".join(L)


def dossier_report(data: dict[str, Any], citer: Citer) -> str:
    L = [f"# Evidence Dossier: {data['run']['topic']}\n",
         "Each claim is quoted verbatim from its source with location, evidence access, verification status and assessment.\n"]
    by_angle: dict[str, list[dict[str, Any]]] = {}
    for c in data["claims"]:
        by_angle.setdefault(c.get("angle") or "general", []).append(c)
    for angle, cl in by_angle.items():
        L.append(f"## {angle} ({len(cl)} claims)\n")
        for c in sorted(cl, key=lambda c: -(c.get("importance") or 0))[:40]:
            s = data["sources_by_id"].get(c["source_id"], {})
            a = c.get("assessment") or {}
            loc = ", ".join(x for x in [f"p. {c['page']}" if c.get("page") else "", c.get("section") or "",
                                         f"para {c['paragraph']}" if c.get("paragraph") else ""] if x) or "location n/a"
            L.append(f"**{c['id']}** — {c.get('verification')} · {c.get('polarity')} · {c.get('evidence_basis')} · confidence {c.get('confidence')}")
            L.append(f"> {c['text']}\n")
            L.append(f"- Source: [{citer.ref(c['source_id'])}] {s.get('title')} ({loc})")
            if a:
                L.append(f"- Corroborated by: {', '.join(a.get('independent_corroboration') or []) or 'none'}; "
                         f"conflicts: {', '.join(a.get('conflicting_claims') or []) or 'none'}; reliability {a.get('source_reliability')}")
            fl = [f for f in (c.get("flags") or []) if not f.startswith("source_discovered_by")]
            if fl:
                L.append(f"- Flags: {', '.join(fl)}")
            L.append("")
    L.append("## References\n")
    for i, sid in enumerate(citer.order):
        if sid in data["sources_by_id"]:
            L.append(reference_entry(f"S{i + 1}", data["sources_by_id"][sid]) + "\n")
    return "\n".join(L)


def disagreement_report(data: dict[str, Any], citer: Citer) -> str:
    rows = matrix_rows(data["contradictions"])
    L = [f"# Disagreement Matrix: {data['run']['topic']}\n",
         "Pairs of claims from independent sources with an explicit conflict signal. 'contextual' means both may hold in their own scope.\n"]
    if not rows:
        L.append("_No disagreements detected._")
    else:
        L.append(_table(["Category", "Severity", "Genuine?", "Claim A", "Claim B", "Resolution", "Follow-up"],
                        [[r["category"], r["severity"], r["genuine"], f"{(r['claim_a'] or '')[:140]} {citer.cite(r['claim_a_id'])}",
                          f"{(r['claim_b'] or '')[:140]} {citer.cite(r['claim_b_id'])}", r["resolution"], r["followup"]] for r in rows]))
    L.append("\n## References\n")
    for i, sid in enumerate(citer.order):
        if sid in data["sources_by_id"]:
            L.append(reference_entry(f"S{i + 1}", data["sources_by_id"][sid]) + "\n")
    return "\n".join(L)


# ---------------------------------------------------------------- render
CSS = """body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;
line-height:1.55;color:#1d2330}h1{font-size:1.8rem;border-bottom:2px solid #4f6bed;padding-bottom:.3rem}h2{margin-top:2rem;color:#2b3a8c}
table{border-collapse:collapse;width:100%;font-size:.85rem;margin:1rem 0}th,td{border:1px solid #d6dae5;padding:.35rem .5rem;vertical-align:top}
th{background:#eef1fb}blockquote{border-left:4px solid #4f6bed;margin:1rem 0;padding:.5rem 1rem;background:#f6f7fc}
code{background:#f0f1f5;padding:0 .25rem;border-radius:3px;font-size:.85em}small{color:#5b6275}.charts svg{margin:1rem 0}"""


def to_html(md_text: str, title: str, charts: str = "") -> str:
    import markdown

    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])
    if charts:
        body = body.replace("<h2>2.", f'<div class="charts">{charts}</div>\n<h2>2.', 1) if "<h2>2." in body else charts + body
    return (f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<meta name='viewport' content='width=device-width,initial-scale=1'><style>{CSS}</style></head><body>{body}</body></html>")


def to_pdf(html_text: str, path: Path) -> None:
    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise RuntimeError("PDF export needs the optional 'pdf' extra: pip install 'research-swarm[pdf]' "
                           "(PyMuPDF, AGPL-3.0)") from exc

    clean = re.sub(r"<svg.*?</svg>", "", html_text, flags=re.S)
    clean = re.sub(r"<style>.*?</style>", "", clean, flags=re.S)
    story = fitz.Story(html=clean, user_css="body{font-family:sans-serif;font-size:10pt} h1{font-size:16pt} h2{font-size:13pt} "
                                            "td,th{font-size:8pt;border:1px solid #999} table{border-collapse:collapse}")
    writer = fitz.DocumentWriter(str(path))
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (40, 40, -40, -40)
    more = True
    while more:
        dev = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()


# Characters XML 1.0 forbids (C0 controls except tab/newline/CR, plus U+FFFE/U+FFFF).
# Extracted PDF text sometimes contains them; DOCX/XLSX writers reject them.
XML_ILLEGAL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def to_docx(md_text: str, path: Path) -> None:
    import docx

    md_text = XML_ILLEGAL_RE.sub(" ", md_text)
    d = docx.Document()
    table_buf: list[list[str]] = []

    def flush_table() -> None:
        if len(table_buf) >= 2:
            rows = [r for r in table_buf if not re.match(r"^\|?\s*-+", "|".join(r))]
            t = d.add_table(rows=len(rows), cols=len(rows[0]))
            t.style = "Table Grid"
            for i, r in enumerate(rows):
                for j, cell in enumerate(r[: len(rows[0])]):
                    t.cell(i, j).text = cell
        table_buf.clear()

    for line in md_text.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split(" | ")]
            if not all(re.fullmatch(r"-+", c.replace("|", "").strip() or "-") for c in cells):
                table_buf.append(cells)
            continue
        flush_table()
        text = re.sub(r"<[^>]+>", "", line)
        text = re.sub(r"\*\*|__|`", "", text).strip()
        if not text:
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", text)
        if m:
            d.add_heading(m.group(2), level=min(len(m.group(1)), 3))
        elif text.startswith(("- ", "* ")):
            d.add_paragraph(text[2:], style="List Bullet")
        elif re.match(r"^\d+\.\s", text):
            d.add_paragraph(re.sub(r"^\d+\.\s", "", text), style="List Number")
        elif text.startswith(">"):
            d.add_paragraph(text.lstrip("> "), style="Intense Quote")
        else:
            d.add_paragraph(text.replace("*", ""))
    flush_table()
    d.save(str(path))


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str] | None = None) -> None:
    columns = columns or (list(rows[0].keys()) if rows else ["empty"])
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in r.items()})


def datasets(data: dict[str, Any], out: Path, formats: list[str]) -> dict[str, Path]:
    files: dict[str, Path] = {}
    src_rows = [{"id": s["id"], "title": s.get("title"), "authors": "; ".join(s.get("authors") or []), "year": s.get("year"),
                 "published": s.get("published"), "doi": s.get("doi"), "url": s.get("url"), "domain": s.get("domain"),
                 "venue": s.get("venue"), "result_type": s.get("result_type"), "pub_type": s.get("pub_type"),
                 "citations": s.get("citations"), "full_text_status": s.get("full_text_status"), "relevance": s.get("relevance"),
                 "reliability": (s.get("reliability") or {}).get("score"), "reliability_tier": (s.get("reliability") or {}).get("tier"),
                 "search_engines": "; ".join(s.get("providers") or []), "queries": " || ".join(s.get("queries") or [])[:2000],
                 "agents": "; ".join(s.get("agents") or []), "angles": "; ".join(s.get("angles") or []),
                 "first_seen": s.get("first_seen"), "reused_from": s.get("reused_from")} for s in data["sources"]]
    claim_rows = dossier_rows(data["claims"], data["sources_by_id"])
    matrix = matrix_rows(data["contradictions"])
    entity_rows = data["entities"]
    rel_rows = data["relations"]
    metric_rows = [{k: v for k, v in r.items() if k != "terms"} for r in metric_records(data["claims"])]
    ver_rows = data["verification_log"]
    agent_rows = [{k: v for k, v in a.items() if k != "memory"} for a in data["agents"]]
    search_rows = data["searches"]
    citation_rows = [{"claim_id": c["id"], **cit} for c in data["claims"] for q in (c.get("qualifiers") or [])
                     if q.get("type") == "in_text_citation" for cit in q["citations"]]
    tables = {"sources": (src_rows, None), "claims": (claim_rows, CLAIM_COLUMNS), "debate_matrix": (matrix, MATRIX_COLUMNS),
              "entities": (entity_rows, None), "relationships": (rel_rows, None), "metrics": (metric_rows, None),
              "verification_history": (ver_rows, None), "agent_activity": (agent_rows, None), "searches": (search_rows, None),
              "citations": (citation_rows, None)}
    if "csv" in formats:
        for name, (rows, cols) in tables.items():
            p = out / f"{name}.csv"
            write_csv(p, rows, cols)
            files[f"{name}.csv"] = p
    if "json" in formats:
        p = out / "disagreements.json"
        p.write_text(json.dumps(data["contradictions"], indent=2, ensure_ascii=False, default=str), "utf-8")
        files["disagreements.json"] = p
        p = out / "sources.json"
        p.write_text(json.dumps(data["sources"], indent=2, ensure_ascii=False, default=str), "utf-8")
        files["sources.json"] = p
        p = out / "intelligence_dataset.json"
        p.write_text(json.dumps({"run": {k: data["run"].get(k) for k in ("id", "topic", "mode", "status", "created_at")},
                                 "sources": data["sources"], "claims": data["claims"],
                                 "contradictions": data["contradictions"], "gaps": data.get("gaps", []), "entities": entity_rows, "relationships": rel_rows,
                                 "metrics": metric_rows, "citations": citation_rows, "verification_history": ver_rows,
                                 "agent_activity": agent_rows, "findings": data["findings"], "debates": data["debates"]},
                                indent=2, ensure_ascii=False, default=str), "utf-8")
        files["intelligence_dataset.json"] = p
    if "xlsx" in formats:
        import openpyxl

        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

        def cell(v: Any) -> Any:
            if isinstance(v, (list, dict)):
                v = json.dumps(v, default=str)
            if isinstance(v, str):
                v = ILLEGAL_CHARACTERS_RE.sub(" ", v)[:32000]  # control characters from extracted text are illegal in XLSX
            return v

        for name, (rows, cols) in tables.items():
            ws = wb.create_sheet(name[:31])
            cols = cols or (list(rows[0].keys()) if rows else ["empty"])
            ws.append(cols)
            for r in rows[:50000]:
                ws.append([cell(r.get(c)) for c in cols])
        p = out / "intelligence_dataset.xlsx"
        wb.save(str(p))
        files["intelligence_dataset.xlsx"] = p
    return files


def generate_reports(repo: Repository, run_id: str, out_dir: Path, *, kinds: list[str] | None = None,
                     formats: list[str] | None = None, model_paragraphs: dict[str, str] | None = None,
                     availability: dict[str, Any] | None = None) -> dict[str, str]:
    data = collect(repo, run_id)
    kinds = kinds or ["executive", "literature", "dossier", "disagreements", "datasets"]
    formats = formats or ["md", "html", "json", "csv"]
    out_dir.mkdir(parents=True, exist_ok=True)
    angles = [a["name"] for a in data["plan"].get("angles", [])]
    model_paragraphs = model_paragraphs or (data["plan"].get("synthesis") or {}).get("model_paragraphs") or {}
    themes = build_themes(angles, data["claims"], data["sources_by_id"], data["contradictions"], model_paragraphs)
    written: dict[str, str] = {}
    builders = {"executive": lambda c: executive_report(data, c, themes, availability=availability),
                "literature": lambda c: literature_report(data, c), "dossier": lambda c: dossier_report(data, c),
                "disagreements": lambda c: disagreement_report(data, c)}
    names = {"executive": "executive_report", "literature": "literature_review", "dossier": "evidence_dossier",
             "disagreements": "disagreement_matrix"}
    ver = Counter(c.get("verification") for c in data["claims"])
    prov = Counter(p for s in data["sources"] for p in (s.get("providers") or []))
    charts = svg_bar("Claims by verification status", ver.most_common()) + svg_bar("Sources by search provider", prov.most_common(12))
    for kind in kinds:
        if kind not in builders:
            continue
        citer = Citer(data)
        md = builders[kind](citer)
        base = out_dir / names[kind]
        # Markdown is always written: it is the canonical form the other formats derive from.
        base.with_suffix(".md").write_text(md, "utf-8")
        written[f"{kind}.md"] = str(base.with_suffix(".md"))
        html_text = to_html(md, f"{names[kind]} – {data['run']['topic'][:80]}", charts if kind == "executive" else "")
        if "html" in formats or "pdf" in formats:
            base.with_suffix(".html").write_text(html_text, "utf-8")
            written[f"{kind}.html"] = str(base.with_suffix(".html"))
        if "pdf" in formats:
            try:
                to_pdf(html_text, base.with_suffix(".pdf"))
                written[f"{kind}.pdf"] = str(base.with_suffix(".pdf"))
            except Exception as exc:  # noqa: BLE001
                written[f"{kind}.pdf.error"] = f"{exc.__class__.__name__}: {exc}"
        if "docx" in formats:
            try:
                to_docx(md, base.with_suffix(".docx"))
                written[f"{kind}.docx"] = str(base.with_suffix(".docx"))
            except Exception as exc:  # noqa: BLE001
                written[f"{kind}.docx.error"] = f"{exc.__class__.__name__}: {exc}"
        if kind == "executive":
            written["_citations_executive"] = json.dumps(citer.order)
    if "datasets" in kinds:
        try:
            for name, p in datasets(data, out_dir, formats).items():
                written[name] = str(p)
        except Exception as exc:  # noqa: BLE001
            written["datasets.error"] = f"{exc.__class__.__name__}: {str(exc)[:300]}"
    if "json" in formats:
        p = out_dir / "themes.json"
        p.write_text(json.dumps(themes, indent=2, ensure_ascii=False), "utf-8")
        written["themes.json"] = str(p)
    for k, v in written.items():
        if not k.startswith("_") and not k.endswith(".error"):
            repo.add_report(run_id, k.split(".")[0], k.rsplit(".", 1)[-1], v)
    return written
