from typing import Protocol

from backend.models import NormalizedDoc


class Parser(Protocol):
    def parse(self, path: str) -> NormalizedDoc: ...
