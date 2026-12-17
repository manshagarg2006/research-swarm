import httpx
import pytest

from research_swarm.ingestion.fetcher import SafeFetcher
from tests.fixtures import mock_web


def public(_h):
    return ["93.184.216.34"]


def resolver(host):
    return ["10.0.0.7"] if host == "intranet.example" else ["93.184.216.34"]


def handler(request: httpx.Request) -> httpx.Response:
    path, host = request.url.path, request.url.host
    if path == "/robots.txt":
        return mock_web.fetch_handler(request)
    if host == "ok.example" and path == "/to-private":
        return httpx.Response(302, headers={"location": "http://intranet.example/secret"})
    if host == "ok.example" and path == "/to-metadata":
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})
    if host == "ok.example" and path == "/loop":
        return httpx.Response(302, headers={"location": "https://ok.example/loop"})
    if host == "ok.example" and path == "/huge":
        return httpx.Response(200, content=b"<html>" + b"a" * (2 * 1024 * 1024), headers={"content-type": "text/html"})
    if host == "ok.example" and path == "/exe":
        return httpx.Response(200, content=b"MZ\x90\x00" + b"\x00" * 100, headers={"content-type": "application/octet-stream"})
    if host == "intranet.example":
        raise AssertionError("private host must never be contacted")
    return mock_web.fetch_handler(request)


@pytest.fixture
def fetcher(config):
    config.settings["ingestion"]["max_document_mb"] = 1
    f = SafeFetcher(config, transport=httpx.MockTransport(handler), resolver=resolver)
    yield f


async def test_follows_safe_redirect_to_pdf(fetcher):
    r = await fetcher.fetch("https://papers.example.edu/aaas")
    assert r.status == "ok" and r.kind == "pdf" and r.redirects and r.final_url.endswith(".pdf")
    await fetcher.close()


async def test_redirect_to_private_network_is_blocked(fetcher):
    r = await fetcher.fetch("https://ok.example/to-private")
    assert r.status == "unsafe_url"
    r2 = await fetcher.fetch("https://ok.example/to-metadata")
    assert r2.status == "unsafe_url"
    await fetcher.close()


async def test_redirect_loop_is_bounded(fetcher):
    r = await fetcher.fetch("https://ok.example/loop")
    assert r.status in ("http_error", "error") and "redirect" in (r.error or "").lower()
    await fetcher.close()


async def test_robots_txt_is_respected(fetcher):
    r = await fetcher.fetch("https://blog.example.net/robots-blocked")
    assert r.status == "blocked_robots"
    await fetcher.close()


async def test_size_limit(fetcher):
    r = await fetcher.fetch("https://ok.example/huge")
    assert r.status == "too_large"
    await fetcher.close()


async def test_executables_are_refused(fetcher):
    r = await fetcher.fetch("https://ok.example/exe")
    assert r.status == "bad_type" and not r.content
    await fetcher.close()


async def test_non_http_scheme_refused(fetcher):
    r = await fetcher.fetch("file:///etc/passwd")
    assert r.status == "unsafe_url"
    await fetcher.close()
