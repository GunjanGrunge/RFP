"""LLM interface and deterministic mock."""
from backend.llm.base import (
    ChatEditResult,
    LlmClient,
    RequirementsSummary,
    RetrievedPassage,
)
from backend.llm.mock import MockLlmClient

__all__ = ["ChatEditResult", "LlmClient", "MockLlmClient",
           "RequirementsSummary", "RetrievedPassage"]
