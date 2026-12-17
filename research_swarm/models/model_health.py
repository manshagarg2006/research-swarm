"""Health report for the local model runtime (used by `doctor` and the dashboard)."""

from __future__ import annotations

import shutil
from typing import Any

from .ollama_gateway import OllamaGateway

MODEL_FUNCTIONS = {
    "requires_local_model": [],
    "improved_by_local_model": [
        "research angle planning (fallback: mode angle templates + keyword facets)",
        "query expansion (fallback: rule-based synonyms, Boolean and site variants)",
        "alternative hypotheses (fallback: template counter-hypotheses)",
        "contradiction classification (fallback: polarity/numeric/temporal rules)",
        "narrative synthesis (fallback: extractive thematic synthesis)",
    ],
    "never_uses_local_model": [
        "search", "document retrieval and extraction", "claim extraction", "evidence verification",
        "source reliability scoring", "citation verification", "quality scoring", "report citations",
    ],
}


async def model_health_report(gateway: OllamaGateway) -> dict[str, Any]:
    h = await gateway.health(force=True)
    h["ollama_binary"] = shutil.which("ollama")
    h["functions"] = MODEL_FUNCTIONS
    h["stats"] = {
        "calls": gateway.stats.calls, "failures": gateway.stats.failures, "fallbacks": gateway.stats.fallbacks,
        "seconds": round(gateway.stats.seconds, 1), "prompt_tokens": gateway.stats.prompt_tokens,
        "output_tokens": gateway.stats.output_tokens, "by_model": gateway.stats.by_model,
    }
    return h
