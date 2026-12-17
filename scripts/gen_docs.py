"""Regenerate the generated parts of docs/AGENTS.md and docs/SEARCH_SOURCES.md from config/*.yaml."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
MARK = "<!-- generated below by scripts/gen_docs.py: do not edit by hand -->"


def write(path: Path, generated: str) -> None:
    text = path.read_text() if path.exists() else MARK + "\n"
    head = text.split(MARK)[0]
    path.write_text(head + MARK + "\n\n" + generated)


def agents() -> str:
    cfg = yaml.safe_load((ROOT / "config" / "agents.yaml").read_text())
    from research_swarm.agents import AGENT_CLASSES

    out = []
    for dep, name in cfg["departments"].items():
        out.append(f"## {dep}. {name}\n")
        out.append("| # | Agent (id) | Implementation | Waves | Tools | Instruction |\n|---|---|---|---|---|---|")
        for a in cfg["agents"]:
            if a["department"] != dep:
                continue
            assert a["class"] in AGENT_CLASSES, a["class"]
            out.append(f"| {a['number']} | **{a['name']}** (`{a['id']}`) | `{a['class']}` | {', '.join(a['waves'])} | "
                       f"{', '.join(a.get('tools') or [])} | {' '.join(a['instruction'].split())} |")
        out.append("")
    out.append(f"Total configured agents: **{len(cfg['agents'])}** (plus dynamic specialists created at run time).\n")
    return "\n".join(out)


def sources() -> str:
    cfg = yaml.safe_load((ROOT / "config" / "search_sources.yaml").read_text())
    out = ["| Provider | Kind | Access | Client rate limit (req/min) | Enabled | Terms / notes |", "|---|---|---|---|---|---|"]
    for name, p in cfg["providers"].items():
        out.append(f"| `{name}` | {p.get('kind')} | {p.get('access')} | {p.get('rate_per_minute')} | "
                   f"{'yes' if p.get('enabled', True) else 'no'} | {' '.join(str(p.get('terms', '')).split())} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    write(ROOT / "docs" / "AGENTS.md", agents())
    write(ROOT / "docs" / "SEARCH_SOURCES.md", sources())
    print("docs regenerated")
