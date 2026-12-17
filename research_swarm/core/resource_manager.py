"""Resource management: hardware profile, concurrency, budgets and usage sampling."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any

import psutil


def hardware_info() -> dict[str, Any]:
    vm = psutil.virtual_memory()
    info = {"platform": platform.platform(), "machine": platform.machine(), "cpu_count": os.cpu_count() or 1,
            "ram_gb": round(vm.total / 1e9, 1), "ram_available_gb": round(vm.available / 1e9, 1),
            "python": platform.python_version(), "apple_silicon": platform.machine() == "arm64" and platform.system() == "Darwin"}
    if platform.system() == "Darwin":
        try:
            out = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=3).stdout
            info["cpu"] = out.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    info["gpu"] = "Apple Metal (unified memory)" if info["apple_silicon"] else ("NVIDIA" if shutil.which("nvidia-smi") else "none detected")
    return info


def auto_profile(info: dict[str, Any] | None = None) -> str:
    info = info or hardware_info()
    if info["ram_gb"] >= 32 and info["cpu_count"] >= 10:
        return "high_capacity"
    if info["ram_gb"] >= 16 and info["cpu_count"] >= 8:
        return "balanced"
    return "lightweight"


@dataclass
class Budget:
    max_queries: int = 120
    max_queries_per_agent: int = 4
    max_documents: int = 25
    max_minutes: float = 30.0
    queries_used: int = 0
    documents_used: int = 0
    per_agent: dict[str, int] = field(default_factory=dict)
    started: float = field(default_factory=time.monotonic)
    elapsed_offset: float = 0.0  # time used by earlier sessions of a resumed run

    def elapsed_minutes(self) -> float:
        return (time.monotonic() - self.started + self.elapsed_offset) / 60

    def time_left(self) -> bool:
        return self.elapsed_minutes() < self.max_minutes

    def can_query(self, agent_id: str, per_agent_limit: int | None = None) -> bool:
        limit = per_agent_limit if per_agent_limit is not None else self.max_queries_per_agent
        return self.queries_used < self.max_queries and self.per_agent.get(agent_id, 0) < limit and self.time_left()

    def use_query(self, agent_id: str) -> None:
        self.queries_used += 1
        self.per_agent[agent_id] = self.per_agent.get(agent_id, 0) + 1

    def can_fetch(self) -> bool:
        return self.documents_used < self.max_documents and self.time_left()

    def as_dict(self) -> dict[str, Any]:
        return {"max_queries": self.max_queries, "queries_used": self.queries_used, "max_documents": self.max_documents,
                "documents_used": self.documents_used, "max_minutes": self.max_minutes,
                "elapsed_minutes": round(self.elapsed_minutes(), 2), "per_agent": dict(self.per_agent)}


class ResourceManager:
    def __init__(self, settings: Any, profile: str | None = None):
        self.hw = hardware_info()
        requested = profile or settings.get("performance.profile", "auto")
        self.profile = auto_profile(self.hw) if requested in (None, "", "auto") else requested
        prof = (settings.get("performance.profiles", {}) or {}).get(self.profile, {})
        self.max_concurrent_agents = int(prof.get("max_concurrent_agents", 4))
        self.max_concurrent_fetches = int(prof.get("max_concurrent_fetches", 4))
        self.max_local_model_calls = int(prof.get("max_local_model_calls", 1))
        # Never run more local generations than memory can hold: one from 8 GB (small models), then ~1 per 16 GB.
        ram = float(self.hw["ram_gb"])
        mem_cap = 0 if ram < 7.5 else max(1, int(ram // 16))
        self.max_local_model_calls = max(0, min(self.max_local_model_calls, mem_cap))
        self._proc = psutil.Process()
        self.failed_requests = 0

    def sample(self) -> dict[str, Any]:
        vm = psutil.virtual_memory()
        return {"cpu_percent": psutil.cpu_percent(interval=None), "ram_percent": vm.percent,
                "process_rss_mb": round(self._proc.memory_info().rss / 1e6, 1)}

    def under_pressure(self) -> bool:
        return psutil.virtual_memory().percent > 92

    def describe(self) -> dict[str, Any]:
        return {"profile": self.profile, "max_concurrent_agents": self.max_concurrent_agents,
                "max_concurrent_fetches": self.max_concurrent_fetches, "max_local_model_calls": self.max_local_model_calls,
                "hardware": self.hw}
