"""Local vector retrieval.

Default backend is a TF-IDF matrix (scikit-learn): no downloads, deterministic.
If ``chromadb`` is installed and RS_VECTOR__BACKEND=chroma is set, a
persistent Chroma collection with its default local embedding function is used
instead. Both expose the same ``add``/``search`` interface.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import linear_kernel


@dataclass
class TfidfVectorStore:
    ids: list[str] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    metas: list[dict[str, Any]] = field(default_factory=list)
    _vec: TfidfVectorizer | None = None
    _matrix: Any = None

    def add(self, ids: list[str], texts: list[str], metas: list[dict[str, Any]] | None = None) -> None:
        self.ids.extend(ids)
        self.texts.extend(texts)
        self.metas.extend(metas or [{} for _ in ids])
        self._matrix = None

    def _build(self) -> None:
        if self._matrix is None and self.texts:
            self._vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2), min_df=1, sublinear_tf=True)
            self._matrix = self._vec.fit_transform(self.texts)

    def search(self, query: str, k: int = 10, min_score: float = 0.05) -> list[dict[str, Any]]:
        if not self.texts:
            return []
        self._build()
        assert self._vec is not None
        q = self._vec.transform([query])
        scores = linear_kernel(q, self._matrix).ravel()
        order = scores.argsort()[::-1][:k]
        # The store's key wins over any "id" field in the metadata.
        return [{**self.metas[i], "id": self.ids[i], "text": self.texts[i], "score": float(scores[i])}
                for i in order if scores[i] >= min_score]


class ChromaVectorStore:  # pragma: no cover - optional dependency
    def __init__(self, path: str, collection: str = "research_memory"):
        import chromadb

        self._client = chromadb.PersistentClient(path=path)
        self._col = self._client.get_or_create_collection(collection)

    def add(self, ids: list[str], texts: list[str], metas: list[dict[str, Any]] | None = None) -> None:
        self._col.upsert(ids=ids, documents=texts, metadatas=metas)

    def search(self, query: str, k: int = 10, min_score: float = 0.0) -> list[dict[str, Any]]:
        res = self._col.query(query_texts=[query], n_results=k)
        out = []
        for i, doc, meta, dist in zip(res["ids"][0], res["documents"][0], res["metadatas"][0], res["distances"][0], strict=False):
            score = 1.0 / (1.0 + dist)
            if score >= min_score:
                out.append({"id": i, "text": doc, "score": score, **(meta or {})})
        return out


def make_vector_store(data_dir: str) -> TfidfVectorStore | ChromaVectorStore:
    if os.environ.get("RS_VECTOR__BACKEND", "").lower() == "chroma":
        try:
            return ChromaVectorStore(os.path.join(data_dir, "chroma"))
        except ImportError:
            pass
    return TfidfVectorStore()
