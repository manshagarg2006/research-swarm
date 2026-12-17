import json

import httpx

from research_swarm.models import local_inference as li
from research_swarm.models.ollama_gateway import OllamaGateway, parse_json_loose
from tests.fixtures import mock_web

MODELS_CFG = {"preferred": ["qwen2.5", "gemma"], "max_prompt_chars": 2000, "default_context_tokens": 8192}


def gateway(handler=None, available=True):
    transport = httpx.MockTransport(handler) if handler else mock_web.ollama_transport(available)
    return OllamaGateway("http://127.0.0.1:11434", MODELS_CFG, transport=transport, max_retries=0)


def tags_and(gen):
    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "gemma4:latest", "size": 1, "details": {}},
                                                        {"name": "qwen2.5:7b", "size": 1, "details": {}}]})
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "t"})
        return gen(request)
    return handler


async def test_unavailable_ollama_returns_none_and_counts_fallback():
    gw = gateway(available=False)
    assert (await gw.health(force=True))["available"] is False
    assert await gw.generate_json("x") is None
    assert gw.stats.fallbacks >= 1


async def test_preference_order_selects_model():
    gw = gateway(tags_and(lambda r: httpx.Response(404)))
    await gw.health(force=True)
    assert gw.registry.select() == "qwen2.5:7b"
    assert gw.registry.select("gemma4:latest") == "gemma4:latest"


async def test_truncated_json_is_rejected_with_reason():
    def gen(request):
        return httpx.Response(200, json={"response": '{"angles": [{"name": "a", "question": "unfinished', "done_reason": "length"})
    gw = gateway(tags_and(gen))
    assert await gw.generate_json("plan", required_keys=["angles"]) is None
    assert "truncated" in gw.last_failure


async def test_missing_required_keys_rejected():
    gw = gateway(tags_and(lambda r: httpx.Response(200, json={"response": json.dumps({"other": 1})})))
    assert await gw.generate_json("x", required_keys=["angles"]) is None
    assert "missing keys" in gw.last_failure


async def test_second_model_used_when_first_fails():
    seen = []

    def gen(request):
        body = json.loads(request.content)
        seen.append(body["model"])
        if body["model"] == "qwen2.5:7b":
            return httpx.Response(500)
        return httpx.Response(200, json={"response": '{"ok": true}'})
    gw = gateway(tags_and(gen))
    assert await gw.generate_json("x") == {"ok": True}
    assert seen == ["qwen2.5:7b", "gemma4:latest"]


def test_prompt_is_trimmed_to_budget():
    gw = gateway()
    out = gw.fit_prompt("A" * 1000 + "B" * 10000 + "C" * 1000, "qwen2.5:7b")
    assert len(out) <= 2100 and out.startswith("A") and out.endswith("C")


def test_parse_json_loose():
    assert parse_json_loose('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_loose('Sure! {"a": [1, 2]} hope that helps') == {"a": [1, 2]}
    assert parse_json_loose("not json") is None


async def test_synthesis_rejects_paragraph_citing_unknown_claims():
    def gen(request):
        return httpx.Response(200, json={"response": json.dumps({"paragraph": "Margins rose [clm_deadbeefdeadbeef]."})})
    gw = gateway(tags_and(gen))
    claims = [{"id": "clm_1111111111111111", "text": "Usage-based pricing increased margins by 18%.", "verification": "partially_supported"}]
    text, used = await li.synthesise_theme(gw, "AI business models", "pricing", claims, "system")
    assert not used and "clm_deadbeefdeadbeef" not in (text or "")


async def test_deterministic_angles_without_model():
    base = li.deterministic_angles("AI business models in India", ["overview", "economics"], ["pricing"])
    names = [a["name"] for a in base]
    assert "pricing" in names and "overview" in names and "economics" in names
