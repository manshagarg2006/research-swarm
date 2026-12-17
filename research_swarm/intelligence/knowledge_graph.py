"""Knowledge graph construction from sources, claims, entities and angles.

Node ids are prefixed by type (src_, clm_, ent_, ang_). Every edge stores the
source and/or claim that justifies it (provenance).
"""

from __future__ import annotations

import re
from typing import Any

from ..utils.canonicalization import normalize_doi, stable_id

REL_PATTERNS = [
    ("founded_by", re.compile(r"founded by|co-founded by", re.I)),
    ("competes_with", re.compile(r"compet\w+ with|rival|versus|vs\.?", re.I)),
    ("operates_in", re.compile(r"operat\w+ in|present in|launched in|expanded (in)?to", re.I)),
    ("supersedes", re.compile(r"replac\w+|supersed\w+|successor to", re.I)),
    ("published_by", re.compile(r"published by|released by|report by", re.I)),
]


def rel_id(src: str, dst: str, type_: str, prov: str | None) -> str:
    return stable_id(src, dst, type_, prov or "", prefix="rel_")


def build_graph_edges(*, sources: list[dict[str, Any]], claims: list[dict[str, Any]], mentions: list[dict[str, Any]],
                      entities: dict[str, dict[str, Any]], contradictions: list[dict[str, Any]], angles: list[str],
                      references_by_source: dict[str, list[dict[str, Any]]] | None = None) -> list[dict[str, Any]]:
    edges: list[dict[str, Any]] = []
    angle_ids = {a: stable_id("angle", a, prefix="ang_") for a in angles}
    for s in sources:
        for a in (s.get("authors") or [])[:8]:
            eid = stable_id("person", re.sub(r"\W+", " ", a.lower()).strip(), prefix="ent_")
            edges.append({"id": rel_id(s["id"], eid, "authored_by", s["id"]), "src": s["id"], "src_type": "source",
                          "dst": eid, "dst_type": "person", "type": "authored_by", "source_id": s["id"]})
        if s.get("venue"):
            eid = stable_id("publication", re.sub(r"\W+", " ", s["venue"].lower()).strip(), prefix="ent_")
            edges.append({"id": rel_id(s["id"], eid, "published_by", s["id"]), "src": s["id"], "src_type": "source",
                          "dst": eid, "dst_type": "publication", "type": "published_by", "source_id": s["id"]})
    doi_to_src = {normalize_doi(s.get("doi")): s["id"] for s in sources if s.get("doi")}
    for sid, refs in (references_by_source or {}).items():
        for ref in refs:
            target = doi_to_src.get(normalize_doi(ref.get("doi"))) if ref.get("doi") else None
            if target and target != sid:
                edges.append({"id": rel_id(sid, target, "cites", sid), "src": sid, "src_type": "source", "dst": target,
                              "dst_type": "source", "type": "cites", "source_id": sid})
    claim_by_id = {c["id"]: c for c in claims}
    for c in claims:
        edges.append({"id": rel_id(c["id"], c["source_id"], "derived_from", c["id"]), "src": c["id"], "src_type": "claim",
                      "dst": c["source_id"], "dst_type": "source", "type": "derived_from", "source_id": c["source_id"],
                      "claim_id": c["id"]})
        if c.get("angle") in angle_ids:
            edges.append({"id": rel_id(c["id"], angle_ids[c["angle"]], "investigates", c["id"]), "src": c["id"],
                          "src_type": "claim", "dst": angle_ids[c["angle"]], "dst_type": "angle", "type": "investigates",
                          "source_id": c["source_id"], "claim_id": c["id"]})
    by_claim: dict[str, list[str]] = {}
    for m in mentions:
        if m.get("claim_id"):
            by_claim.setdefault(m["claim_id"], []).append(m["entity_id"])
    for cid, eids in by_claim.items():
        c = claim_by_id.get(cid)
        if not c:
            continue
        uniq = list(dict.fromkeys(eids))[:8]
        for eid in uniq:
            edges.append({"id": rel_id(cid, eid, "mentions", cid), "src": cid, "src_type": "claim", "dst": eid,
                          "dst_type": (entities.get(eid) or {}).get("type", "entity"), "type": "mentions",
                          "source_id": c["source_id"], "claim_id": cid})
        rtype = next((name for name, rx in REL_PATTERNS if rx.search(c["text"])), "associated_with")
        orgs = [e for e in uniq if (entities.get(e) or {}).get("type") in ("organization", "person", "technology", "location", "business_model")]
        for i in range(len(orgs)):
            for j in range(i + 1, min(len(orgs), i + 4)):
                a, b = orgs[i], orgs[j]
                t = rtype
                if t == "operates_in" and (entities.get(b) or {}).get("type") != "location":
                    t = "associated_with"
                edges.append({"id": rel_id(a, b, t, cid), "src": a, "src_type": (entities.get(a) or {}).get("type"),
                              "dst": b, "dst_type": (entities.get(b) or {}).get("type"), "type": t,
                              "source_id": c["source_id"], "claim_id": cid, "weight": 0.5})
        pol = c.get("polarity")
        if pol in ("supportive", "critical"):
            pass  # polarity is relative to the claim's subject; supports/contradicts edges come from claim-claim analysis
    for ct in contradictions:
        a, b = claim_by_id.get(ct["claim_a"]), claim_by_id.get(ct["claim_b"])
        if a and b:
            edges.append({"id": rel_id(a["id"], b["id"], "contradicts", ct["id"]), "src": a["id"], "src_type": "claim",
                          "dst": b["id"], "dst_type": "claim", "type": "contradicts", "source_id": a["source_id"],
                          "claim_id": a["id"], "weight": 1.0})
    for c in claims:
        for oid in ((c.get("assessment") or {}).get("corroborating_claims") or [])[:3]:
            if oid in claim_by_id and c["id"] < oid:
                edges.append({"id": rel_id(c["id"], oid, "supports", c["id"]), "src": c["id"], "src_type": "claim",
                              "dst": oid, "dst_type": "claim", "type": "supports", "source_id": c["source_id"],
                              "claim_id": c["id"], "weight": 0.7})
    dedup = {e["id"]: e for e in edges}
    return list(dedup.values())


def graph_payload(run_id: str, repo: Any, limit_nodes: int = 400) -> dict[str, Any]:
    """Nodes/edges for the dashboard graph explorer."""
    rels = repo.relations(run_id)
    entities = {e["id"]: e for e in repo.entities(run_id)}
    sources = {s["id"]: s for s in repo.sources(run_id)}
    claims = {c["id"]: c for c in repo.claims(run_id)}
    plan = (repo.get_run(run_id) or {}).get("plan") or {}
    angles = {stable_id("angle", a["name"], prefix="ang_"): a["name"] for a in plan.get("angles", [])}
    degree: dict[str, int] = {}
    for r in rels:
        degree[r["src"]] = degree.get(r["src"], 0) + 1
        degree[r["dst"]] = degree.get(r["dst"], 0) + 1
    keep = set(sorted(degree, key=lambda n: -degree[n])[:limit_nodes])

    def node(nid: str) -> dict[str, Any] | None:
        if nid in entities:
            e = entities[nid]
            return {"id": nid, "label": e["name"], "type": e["type"], "mentions": e["mentions"]}
        if nid in sources:
            s = sources[nid]
            return {"id": nid, "label": (s.get("title") or s.get("domain") or nid)[:70], "type": "source", "url": s.get("url")}
        if nid in claims:
            c = claims[nid]
            return {"id": nid, "label": c["text"][:70], "type": "claim", "verification": c.get("verification")}
        if nid in angles:
            return {"id": nid, "label": angles[nid], "type": "angle"}
        return None

    nodes = {n: node(n) for n in keep}
    nodes = {k: v for k, v in nodes.items() if v}
    edges = [{"source": r["src"], "target": r["dst"], "type": r["type"], "provenance": {"source_id": r["source_id"],
              "claim_id": r["claim_id"]}} for r in rels if r["src"] in nodes and r["dst"] in nodes]
    return {"nodes": list(nodes.values()), "edges": edges}
