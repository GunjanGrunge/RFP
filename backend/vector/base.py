from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class VectorHit:
    id: str
    score: float  # cosine similarity, higher is better
    metadata: dict = field(default_factory=dict)


class Embedder(Protocol):
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorStore(Protocol):
    def upsert(self, id: str, vector: list[float], metadata: dict) -> None: ...

    def query(self, vector: list[float], top_k: int = 5,
              where: dict | None = None) -> list[VectorHit]: ...

    def delete(self, id: str) -> None: ...

    def count(self) -> int: ...
