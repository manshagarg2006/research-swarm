from research_swarm.intelligence import nlp
from research_swarm.intelligence.claim_extractor import build_claim
from research_swarm.intelligence.contradiction_detector import detect_contradictions

TERMS = {"pricing", "margins", "market", "ai"}


def claim(text, sid, **over):
    src = {"id": sid, "url": f"https://{sid}.example.org", "domain": f"{sid}.example.org", "year": over.pop("year", 2024)}
    c = build_claim(text, source=src, passage=None, basis="full_text", agent_id="t", angle="economics", topic_terms=TERMS)
    c.update(over)
    return c


def run(claims):
    return detect_contradictions(claims, source_domains={c["source_id"]: f"{c['source_id']}.example.org" for c in claims})


def test_direct_outcome_conflict():
    a = claim("Usage-based pricing increased gross margins for AI software companies in 2024.", "s1")
    b = claim("Usage-based pricing did not increase gross margins for AI software companies in 2024.", "s2")
    out = run([a, b])
    assert len(out) == 1 and out[0]["category"] == "direct_outcome_conflict" and out[0]["genuine"] == "genuine"


def test_numeric_conflict():
    a = claim("The global market for generative AI software was estimated at $45 billion in 2024.", "s1")
    b = claim("The global market for generative AI software was estimated at $25 billion in 2024.", "s2")
    out = run([a, b])
    assert out and out[0]["category"] == "conflicting_numerical_estimates" and out[0]["numeric"]


def test_numeric_values_within_tolerance_are_not_conflicts():
    a = claim("The global market for generative AI software was estimated at $45 billion in 2024.", "s1")
    b = claim("The global market for generative AI software was estimated at $46 billion in 2024.", "s2")
    assert run([a, b]) == []


def test_agreeing_claims_are_not_contradictions():
    a = claim("Usage-based pricing increased gross margins for AI software companies.", "s1")
    b = claim("Gross margins of AI software companies rose after they adopted usage-based pricing.", "s2")
    assert run([a, b]) == []


def test_unrelated_claims_are_not_paired():
    a = claim("Usage-based pricing increased gross margins for AI software companies.", "s1")
    b = claim("Rainfall in Kerala declined sharply during the monsoon season.", "s2")
    assert run([a, b]) == []


def test_same_source_pairs_are_ignored():
    a = claim("Usage-based pricing increased gross margins for AI software companies in 2024.", "s1")
    b = claim("Usage-based pricing did not increase gross margins for AI software companies in 2024.", "s1")
    assert run([a, b]) == []


def test_scope_difference_is_flagged_not_genuine():
    a = claim("AI startups in India increased revenue in 2024 through usage-based pricing.", "s1")
    b = claim("AI startups in Germany saw revenue decline in 2024 despite usage-based pricing.", "s2")
    out = run([a, b])
    assert out, "opposite outcomes on the same subject should be examined"
    assert out[0]["context"]["geography_differs"]
    assert out[0]["genuine"] != "genuine" or out[0]["category"] in ("scope_difference", "population_difference")


def test_temporal_difference():
    a = claim("Inference costs increased for AI startups in 2019.", "s1", year=2019)
    b = claim("Inference costs decreased for AI startups in 2024.", "s2", year=2024)
    out = run([a, b])
    assert out and (out[0]["context"]["period_differs"] or out[0]["category"] == "temporal_difference")


def test_polarity_used_in_pairs_is_recomputed():
    assert nlp.polarity("did not increase gross margins")[0] == "critical"
