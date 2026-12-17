"""Local model gateway for Ollama.

Features: model discovery and health, per-agent model selection, structured
JSON generation with schema-key validation, streaming, timeouts, retries,
model fallback, context-window management, token estimation and performance
accounting. Every caller must handle ``None`` (model unavailable) by falling
back to deterministic logic; the gateway never raises into agent code.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..utils.logging import get_logger
from .model_registry import ModelRegistry

log = get_logger(__name__)


def estimate_tokens(text: str) -> int:
    """Rough token estimate (≈4 characters per token for English)."""
    return max(1, len(text) // 4)


@dataclass
class ModelStats:
    calls: int = 0
    failures: int = 0
    fallbacks: int = 0
    seconds: float = 0.0
    prompt_tokens: int = 0
    output_tokens: int = 0
    by_model: dict[str, dict[str, float]] = field(default_factory=dict)

    def record(self, model: str, seconds: float, ptok: int, otok: int, ok: bool) -> None:
        self.calls += 1
        self.seconds += seconds
        self.prompt_tokens += ptok
        self.output_tokens += otok
        if not ok:
            self.failures += 1
        m = self.by_model.setdefault(model, {"calls": 0, "seconds": 0.0, "failures": 0})
        m["calls"] += 1
        m["seconds"] += seconds
        m["failures"] += 0 if ok else 1


class OllamaGateway:
    def __init__(self, base_url: str, models_cfg: dict[str, Any], *, enabled: bool = True, timeout: float = 180,
                 max_retries: int = 1, max_concurrent: int = 1, transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.enabled = enabled
        self.timeout = timeout
        self.max_retries = max_retries
        self.registry = ModelRegistry(models_cfg)
        self.max_prompt_chars = int(models_cfg.get("max_prompt_chars", 16000))
        self.stats = ModelStats()
        self._sem = asyncio.Semaphore(max(1, max_concurrent))
        self._transport = transport
        self._healthy: bool | None = None
        self.last_failure: str | None = None
        self.last_done_reason: str | None = None
        self._last_check = 0.0
        self.forced_model: str | None = None
        self.disabled_reason: str | None = None

    def _client(self, timeout: float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=timeout or self.timeout, transport=self._transport)

    async def health(self, force: bool = False) -> dict[str, Any]:
        if not self.enabled:
            return {"available": False, "reason": self.disabled_reason or "disabled by configuration", "models": []}
        if not force and self._healthy is not None and time.monotonic() - self._last_check < 60:
            return {"available": self._healthy, "models": self.registry.as_list()}
        try:
            async with self._client(5) as c:
                r = await c.get("/api/tags")
                r.raise_for_status()
                self.registry.register_installed(r.json())
                try:
                    v = (await c.get("/api/version")).json().get("version")
                except Exception:  # noqa: BLE001
                    v = None
            self._healthy = bool(self.registry.installed)
            reason = None if self._healthy else "Ollama running but no models installed"
        except (httpx.HTTPError, ValueError) as exc:
            self._healthy, v, reason = False, None, f"Ollama not reachable at {self.base_url}: {exc.__class__.__name__}"
        self._last_check = time.monotonic()
        return {"available": self._healthy, "version": v, "reason": reason, "base_url": self.base_url,
                "models": self.registry.as_list(), "selected": self.registry.select(self.forced_model) if self._healthy else None}

    def disable(self, reason: str) -> None:
        self.enabled = False
        self.disabled_reason = reason
        self._healthy = False
        log.info("local model disabled: %s", reason)

    async def available(self) -> bool:
        return bool((await self.health())["available"])

    def fit_prompt(self, prompt: str, model: str) -> str:
        """Trim the prompt to the model's context window (keeps head and tail)."""
        limit = min(self.max_prompt_chars, self.registry.context_tokens(model) * 4 // 2)
        if len(prompt) <= limit:
            return prompt
        head = prompt[: int(limit * 0.7)]
        tail = prompt[-int(limit * 0.3):]
        return head + "\n...[truncated to fit context window]...\n" + tail

    async def generate(self, prompt: str, *, system: str = "", model: str | None = None, agent_id: str | None = None,
                       json_mode: bool = False, temperature: float = 0.2, max_tokens: int = 1024) -> str | None:
        if not await self.available():
            self.stats.fallbacks += 1
            return None
        chosen = self.registry.select(model or self.forced_model, agent_id)
        tried: list[str] = []
        candidates = [chosen] + [n for n in self.registry.installed if n != chosen and "embed" not in n.lower()]
        for name in [c for c in candidates if c][:2]:  # primary + one fallback model
            tried.append(name)
            body: dict[str, Any] = {
                "model": name, "prompt": self.fit_prompt(prompt, name), "system": system, "stream": False,
                "options": {"temperature": temperature, "num_predict": max_tokens},
                "keep_alive": "10m",
            }
            if json_mode:
                body["format"] = "json"
            # Reasoning models: skip the hidden thinking phase to keep latency bounded.
            body["think"] = False
            for attempt in range(self.max_retries + 1):
                t0 = time.monotonic()
                try:
                    async with self._sem:
                        async with self._client() as c:
                            r = await c.post("/api/generate", json=body)
                    if r.status_code == 400 and "think" in r.text:
                        body.pop("think", None)
                        continue
                    r.raise_for_status()
                    data = r.json()
                    text = data.get("response", "")
                    self.last_done_reason = data.get("done_reason")
                    self.stats.record(name, time.monotonic() - t0, data.get("prompt_eval_count") or estimate_tokens(prompt),
                                      data.get("eval_count") or estimate_tokens(text), True)
                    return text
                except (httpx.HTTPError, ValueError) as exc:
                    self.stats.record(name, time.monotonic() - t0, estimate_tokens(prompt), 0, False)
                    log.warning("model %s call failed (attempt %d): %s", name, attempt + 1, exc.__class__.__name__)
                    await asyncio.sleep(1.5 * (attempt + 1))
        self.stats.fallbacks += 1
        self.last_failure = f"all models failed ({', '.join(tried)})"
        log.warning("all local models failed (%s); falling back to deterministic processing", ", ".join(tried))
        return None

    async def generate_json(self, prompt: str, *, required_keys: list[str] | None = None, **kw: Any) -> dict[str, Any] | None:
        self.last_failure = None
        self.last_done_reason = None
        text = await self.generate(prompt, json_mode=True, **kw)
        if text is None:
            self.last_failure = self.last_failure or "model unavailable"
            return None
        data = parse_json_loose(text)
        if not isinstance(data, dict):
            self.stats.fallbacks += 1
            self.last_failure = ("output truncated at the token limit (invalid JSON)" if self.last_done_reason == "length"
                                 else "invalid JSON in model output")
            return None
        if required_keys and not all(k in data for k in required_keys):
            self.stats.fallbacks += 1
            self.last_failure = f"model JSON missing keys {required_keys}"
            return None
        return data

    async def stream(self, prompt: str, *, system: str = "", model: str | None = None) -> AsyncIterator[str]:
        if not await self.available():
            return
        name = self.registry.select(model or self.forced_model)
        body = {"model": name, "prompt": self.fit_prompt(prompt, name or ""), "system": system, "stream": True, "think": False}
        async with self._sem, self._client() as c, c.stream("POST", "/api/generate", json=body) as r:
            async for line in r.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                if chunk.get("response"):
                    yield chunk["response"]
                if chunk.get("done"):
                    break

    async def pull(self, name: str) -> AsyncIterator[dict[str, Any]]:
        async with self._client(None) as c, c.stream("POST", "/api/pull", json={"model": name, "stream": True}, timeout=None) as r:
            async for line in r.aiter_lines():
                if line:
                    yield json.loads(line)


def parse_json_loose(text: str) -> Any:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                return None
    return None
