"""Near-duplicate detection for text (documents, claims) via shingling."""

from __future__ import annotations

import hashlib
import re


def normalize_text(text: str) -> str:
    t = re.sub(r"[^\w\s%.]", " ", text.lower())
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)  # keep decimal points, drop sentence full stops
    t = t.replace("%", " % ")
    return re.sub(r"\s+", " ", t).strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def shingles(text: str, k: int = 5) -> set[str]:
    words = normalize_text(text).split()
    if len(words) <= k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def near_duplicate(a: str, b: str, threshold: float = 0.8, k: int = 5) -> bool:
    return jaccard(shingles(a, k), shingles(b, k)) >= threshold
