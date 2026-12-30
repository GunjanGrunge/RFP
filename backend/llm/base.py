"""LLM client interface (see sdd/briefs2/_shared-interface.md)."""
from dataclasses import dataclass, field
from typing import Protocol

from backend.models import NormalizedDoc, RfpSlide, Template


@dataclass
class RequirementsSummary:
    title: str
    use_case: str
    scope: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    evaluation: list[str] = field(default_factory=list)

    def as_text(self) -> str:
        parts = [self.title, self.use_case, *self.scope, *self.constraints, *self.evaluation]
        return "\n".join(p for p in parts if p)


@dataclass
class RetrievedPassage:
    rfp_id: str
    slide_title: str
    text: str
    score: float


@dataclass
class ChatEditResult:
    slides: list[RfpSlide]
    reply: str
    suggestions: list[str] = field(default_factory=list)


class LlmClient(Protocol):
    def propose_approach(self, summary: RequirementsSummary,
                         passages: list[RetrievedPassage]) -> list[str]: ...

    def summarize_requirements(self, doc: NormalizedDoc) -> RequirementsSummary: ...

    def propose_template(self, summary: RequirementsSummary) -> Template: ...

    def draft_slides(self, summary: RequirementsSummary, template: Template,
                     passages: list[RetrievedPassage]) -> list[RfpSlide]: ...

    def chat_edit(self, slides: list[RfpSlide], instruction: str) -> ChatEditResult: ...

    def suggest_improvements(self, summary: RequirementsSummary,
                             slides: list[RfpSlide]) -> list[str]: ...
