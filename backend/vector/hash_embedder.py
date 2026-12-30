from __future__ import annotations

import hashlib
import math
import re

_TOKEN = re.compile(r"[a-z0-9]+")


class HashEmbedder:
    """Deterministic bag-of-words embedder (hashlib, never Python hash())."""

    def __init__(self, dim: int = 64) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        self.dim = dim

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for tok in _TOKEN.findall(text.lower()):
            idx = int.from_bytes(hashlib.sha256(tok.encode("utf-8")).digest()[:8], "big")
            vec[idx % self.dim] += 1.0
        n = math.sqrt(sum(x * x for x in vec))
        return [x / n for x in vec] if n else vec

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]
