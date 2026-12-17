from research_swarm.utils.canonicalization import (
    canonicalize_url,
    domain_of,
    normalize_doi,
    source_key,
    stable_id,
)
from research_swarm.utils.deduplication import content_hash, jaccard, near_duplicate, shingles


def test_url_canonicalization_removes_tracking_and_fragments():
    a = canonicalize_url("HTTPS://Example.COM/Path/?utm_source=x&b=2&a=1&fbclid=zz#section")
    b = canonicalize_url("https://example.com/Path?a=1&b=2")
    assert a == b
    assert "utm_source" not in a and "#" not in a


def test_url_canonicalization_keeps_meaningful_query():
    assert canonicalize_url("https://example.com/search?q=ai") != canonicalize_url("https://example.com/search?q=ml")


def test_domain_of_strips_www():
    assert domain_of("https://www.Example.org/a") == "example.org"


def test_doi_normalisation_variants():
    expected = "10.1000/xyz123"
    for raw in ["10.1000/XYZ123", "https://doi.org/10.1000/xyz123", "doi:10.1000/xyz123", "http://dx.doi.org/10.1000/xyz123."]:
        assert normalize_doi(raw) == expected
    assert normalize_doi("not a doi") is None
    assert normalize_doi(None) is None


def test_source_key_prefers_doi_over_url():
    k1 = source_key("https://publisher.com/article/1", "10.1000/abc")
    k2 = source_key("https://mirror.org/copy", "https://doi.org/10.1000/ABC")
    assert k1 == k2


def test_source_key_same_url_variants():
    assert source_key("https://example.com/a?utm_medium=x") == source_key("https://example.com/a")


def test_stable_id_is_deterministic_and_prefixed():
    assert stable_id("a", "b", prefix="clm_") == stable_id("a", "b", prefix="clm_")
    assert stable_id("a", "b", prefix="clm_").startswith("clm_")
    assert stable_id("a", "b") != stable_id("a", "c")


def test_near_duplicate_detection():
    a = "Usage-based pricing increased gross margins by 18% for AI software companies between 2021 and 2023."
    b = "Usage based pricing increased gross margins by 18 % for AI software companies between 2021 and 2023"
    c = "Several generative AI startups in India shut down in 2024 after failing to reach profitability."
    assert near_duplicate(a, b, threshold=0.6)
    assert not near_duplicate(a, c)
    assert jaccard(shingles(a), shingles(a)) == 1.0
    assert content_hash("Hello  World") == content_hash("hello world")


def test_independence_key_treats_papers_behind_resolvers_as_independent():
    from research_swarm.utils.canonicalization import independence_key

    p1 = {"id": "s1", "url": "https://doi.org/10.1016/a.1", "domain": "doi.org", "doi": "10.1016/A.1"}
    p2 = {"id": "s2", "url": "https://doi.org/10.1145/b.2", "domain": "doi.org", "doi": "10.1145/b.2"}
    p1_again = {"id": "s3", "url": "https://publisher.com/a1", "domain": "publisher.com", "doi": "10.1016/a.1"}
    assert independence_key(p1) != independence_key(p2)
    assert independence_key(p1) == independence_key(p1_again), "same paper via two URLs is one origin"
    e1 = {"id": "s4", "url": "https://europepmc.org/article/1", "domain": "europepmc.org"}
    e2 = {"id": "s5", "url": "https://europepmc.org/article/2", "domain": "europepmc.org"}
    assert independence_key(e1) != independence_key(e2)
    b1 = {"id": "s6", "url": "https://blog.example.com/a", "domain": "blog.example.com"}
    b2 = {"id": "s7", "url": "https://blog.example.com/b", "domain": "blog.example.com"}
    assert independence_key(b1) == independence_key(b2), "pages of one website are one origin"
