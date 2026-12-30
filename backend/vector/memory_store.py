from __future__ import annotations

import copy
import math

from backend.vector.base import VectorHit


def _norm(v: list[float]) -> float:
    return math.sqrt(sum(x * x for x in v))


class MemoryVectorStore:
    """In-memory cosine-similarity store."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[list[float], dict]] = {}
        self._dim: int | None = None

    def _check(self, vector: list[float]) -> None:
        if self._dim is not None and len(vector) != self._dim:
            raise ValueError(f"dimension mismatch: expected {self._dim}, got {len(vector)}")

    def upsert(self, id: str, vector: list[float], metadata: dict) -> None:
        self._check(vector)
        self._dim = len(vector)
        self._items[id] = (list(vector), copy.deepcopy(metadata))

    def query(self, vector: list[float], top_k: int = 5,
              where: dict | None = None) -> list[VectorHit]:
        self._check(vector)
        qn = _norm(vector)
        hits = []
        for id_, (vec, md) in self._items.items():
            if where and any(k not in md or md[k] != v for k, v in where.items()):
                continue
            vn = _norm(vec)
            score = sum(a * b for a, b in zip(vector, vec)) / (qn * vn) if qn and vn else 0.0
            hits.append(VectorHit(id_, score, copy.deepcopy(md)))
        hits.sort(key=lambda h: (-h.score, h.id))
        return hits[:top_k]

    def delete(self, id: str) -> None:
        self._items.pop(id, None)

    def count(self) -> int:
        return len(self._items)
