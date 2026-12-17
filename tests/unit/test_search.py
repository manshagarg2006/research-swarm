import httpx
import pytest

from research_swarm.search.duckduckgo import parse_ddg_html, parse_ddg_lite
from research_swarm.search.search_engine import SearchEngine, relevance
from research_swarm.storage.cache import Cache
from tests.fixtures import mock_web


@pytest.fixture
def engine(config, repo):
    repo.create_run("r1", "AI business models", "deep", {})
    e = SearchEngine(config, repo, Cache(repo.db), transport=mock_web.search_transport())
    yield e


async def test_academic_normalisation_openalex(engine):
    r = await engine.search("openalex", "ai business models")
    assert r.status == "ok" and r.results
    top = r.results[0]
    assert top.doi and top.year and top.authors and top.result_type == "academic"
    assert top.abstract, "OpenAlex inverted-index abstracts are reconstructed"
    src = top.to_source(query="ai business models", agent_id="academic_scout", angle="economics")
    for key in ("id", "url", "canonical_url", "domain", "doi", "title", "year", "authors", "venue", "pub_type", "abstract"):
        assert key in src
    prov = src["metadata"]["provenance"]
    assert prov["provider"] == "openalex" and prov["agent_id"] == "academic_scout" and prov["angle"] == "economics"
    assert prov["query"] == "ai business models" and prov["retrieved_at"]
    await engine.close()


async def test_arxiv_is_preprint_and_crossref_normalised(engine):
    a = await engine.search("arxiv", "llm pricing")
    assert a.status == "ok" and a.results[0].pub_type == "preprint"
    c = await engine.search("crossref", "ai pricing")
    assert c.status == "ok" and all(x.doi for x in c.results)
    await engine.close()


async def test_rate_limited_provider_is_reported_not_retried_forever(engine, repo):
    r = await engine.search("semantic_scholar", "ai")
    assert r.status == "rate_limited" and not r.results
    assert any(s["provider"] == "semantic_scholar" and s["status"] == "rate_limited" for s in repo.provider_statuses())
    await engine.close()


async def test_blocked_provider_is_disabled_for_session(engine):
    r1 = await engine.search("sec_edgar", "openai 10-k")
    assert r1.status == "blocked"
    r2 = await engine.search("sec_edgar", "another query")
    assert r2.status == "blocked" and "earlier failure" in (r2.error or "")
    assert not engine.usable("sec_edgar")
    await engine.close()


async def test_unconfigured_engines_are_never_claimed_as_searched(engine):
    for name in ("searxng", "google", "bing", "brave"):
        r = await engine.search(name, "ai")
        assert r.status == "unconfigured" and not r.results
        assert not engine.usable(name)
    av = engine.availability()
    assert av["google"]["configured"] is False and av["google"]["reason"]
    await engine.close()


async def test_results_are_cached(engine):
    r1 = await engine.search("wikipedia", "generative ai")
    r2 = await engine.search("wikipedia", "generative ai")
    assert r1.status == "ok" and not r1.cached and r2.cached
    await engine.close()


async def test_network_errors_become_error_status_then_unavailable(config, repo):
    def boom(_req):
        raise httpx.ConnectError("no route")

    e = SearchEngine(config, repo, Cache(repo.db), transport=httpx.MockTransport(boom))
    statuses = [(await e.search("wikipedia", f"q{i}")).status for i in range(5)]
    assert statuses[0] == "error"
    assert statuses[-1] == "unavailable"
    await e.close()


async def test_offline_mode_never_touches_network(config, repo):
    def fail(_req):
        raise AssertionError("network used in offline mode")

    e = SearchEngine(config, repo, Cache(repo.db), transport=httpx.MockTransport(fail), offline=True)
    r = await e.search("wikipedia", "x")
    assert r.status == "unavailable"
    await e.close()


def test_duckduckgo_parsers():
    res = parse_ddg_html(mock_web._ddg_html())
    assert res and res[0].url.startswith("https://") and "duckduckgo.com/l/" not in res[0].url
    lite = """<table><tr><td><a class="result-link" href="https://example.org/a">AI pricing</a></td></tr>
    <tr><td class="result-snippet">Usage-based pricing for AI.</td></tr></table>"""
    r = parse_ddg_lite(lite)
    assert r[0].title == "AI pricing" and r[0].snippet.startswith("Usage-based")


def test_relevance_scoring():
    hi = relevance("AI business models", "pricing", "Pricing of AI business models", "usage-based pricing for AI firms")
    lo = relevance("AI business models", "pricing", "Kerala monsoon rainfall", "weather report")
    assert hi > lo


def test_source_dedup_merges_and_keeps_provenance(repo):
    repo.create_run("r1", "t", "deep", {})
    a = {"id": "src_x", "url": "https://example.org/a", "title": "A", "doi": None, "abstract": None, "snippet": "short"}
    b = {"id": "src_x", "url": "https://example.org/a", "title": "A", "doi": "10.1/abc", "abstract": "Full abstract here.",
         "snippet": "a much longer snippet"}
    assert repo.upsert_source("r1", a) is True
    assert repo.upsert_source("r1", b) is False
    repo.add_source_hit("r1", "src_x", "openalex", "q1", 1, "academic_scout", "economics")
    repo.add_source_hit("r1", "src_x", "duckduckgo", "q2", 3, "duckduckgo_scout", "overview")
    s = repo.source("r1", "src_x")
    assert s["doi"] == "10.1/abc" and s["abstract"] == "Full abstract here." and s["snippet"] == "a much longer snippet"
    hits = repo.source_hits("r1", "src_x")
    assert {h["agent_id"] for h in hits} == {"academic_scout", "duckduckgo_scout"}
    assert len(repo.sources("r1")) == 1
