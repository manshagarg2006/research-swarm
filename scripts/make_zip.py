"""Build research_swarm_complete.zip from the working tree.

Excludes virtual environments, runtime data (database, cache, run folders), caches, build
artefacts, editor/agent folders, model weights and anything that looks like a secret.
Aborts if a file that would be included contains a credential-like string.

Usage: python scripts/make_zip.py [--out ../research_swarm_complete.zip]
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCLUDE_DIRS = {".venv", "venv", "env", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", "build", "dist",
                ".git", ".idea", ".vscode", ".claude", "node_modules"}
TOP_LEVEL_EXCLUDE = {"data"}  # runtime database, cache and memory (benchmarks/data is kept)
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".log", ".gguf", ".safetensors", ".bin", ".pt", ".onnx", ".db", ".sqlite",
                    ".sqlite3", ".db-wal", ".db-shm", ".key", ".pem", ".tmp"}
EXCLUDE_NAMES = {".env", ".DS_Store"}
MAX_FILE_MB = 15
SECRET_PATTERNS = [
    re.compile(rb"sk-[A-Za-z0-9]{20,}"),                 # OpenAI-style
    re.compile(rb"sk-ant-[A-Za-z0-9\-_]{20,}"),          # Anthropic-style
    re.compile(rb"AKIA[0-9A-Z]{16}"),                    # AWS access key id
    re.compile(rb"AIza[0-9A-Za-z\-_]{35}"),              # Google API key
    re.compile(rb"ghp_[A-Za-z0-9]{36}"),                 # GitHub token
    re.compile(rb"xox[abp]-[A-Za-z0-9\-]{10,}"),         # Slack token
    re.compile(rb"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]


def included(path: Path) -> bool:
    rel = path.relative_to(ROOT)
    parts = set(rel.parts[:-1])
    if parts & EXCLUDE_DIRS or any(p.endswith(".egg-info") for p in rel.parts):
        return False
    if rel.parts[0] in TOP_LEVEL_EXCLUDE:
        return False
    if rel.parts[0] == "runs" and rel.name != ".gitkeep":
        return False
    if path.name in EXCLUDE_NAMES or path.suffix in EXCLUDE_SUFFIXES:
        return False
    if rel.parts[0] == "benchmarks" and "results" in rel.parts and path.suffix != ".json":
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT.parent / "research_swarm_complete.zip"))
    a = ap.parse_args()
    files = sorted(p for p in ROOT.rglob("*") if p.is_file() and included(p))
    problems = []
    for f in files:
        if f.stat().st_size > MAX_FILE_MB * 1024 * 1024:
            problems.append(f"{f.relative_to(ROOT)}: larger than {MAX_FILE_MB} MB")
            continue
        data = f.read_bytes()
        for pat in SECRET_PATTERNS:
            if pat.search(data) and "tests" not in f.relative_to(ROOT).parts:
                problems.append(f"{f.relative_to(ROOT)}: matches secret pattern {pat.pattern[:30]!r}")
    if problems:
        print("refusing to build the archive:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 1
    out = Path(a.out)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in files:
            z.write(f, Path("research_swarm") / f.relative_to(ROOT))
    total = sum(f.stat().st_size for f in files)
    print(f"wrote {out} ({out.stat().st_size / 1e6:.2f} MB compressed, {len(files)} files, {total / 1e6:.2f} MB raw)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
