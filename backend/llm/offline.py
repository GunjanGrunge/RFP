"""Offline JSON request/response boundary for the local drafting provider."""
from functools import lru_cache

import httpx
from pydantic import TypeAdapter
from pydantic_core import to_json, to_jsonable_python

from backend.llm.base import ChatEditResult, RequirementsSummary, RetrievedPassage
from backend.llm.mock import MockLlmClient
from backend.models import NormalizedDoc, RfpSlide, Template


def offline_client():
    model = MockLlmClient(record_calls=False)
    operations = {
        "summarize": (model.summarize_requirements, tuple[NormalizedDoc]),
        "approach": (model.propose_approach, tuple[RequirementsSummary, list[RetrievedPassage]]),
        "template": (model.propose_template, tuple[RequirementsSummary]),
        "draft": (model.draft_slides, tuple[RequirementsSummary, Template, list[RetrievedPassage]]),
        "edit": (model.chat_edit, tuple[list[RfpSlide], str]),
        "improve": (model.suggest_improvements, tuple[RequirementsSummary, list[RfpSlide]]),
    }
    handlers = {key: (fn, TypeAdapter(schema)) for key, (fn, schema) in operations.items()}

    def respond(request: httpx.Request) -> httpx.Response:
        fn, inputs = handlers[request.url.path.removeprefix("/v1/")]
        args = inputs.validate_json(request.content, strict=True)
        result = fn(*args)
        return httpx.Response(200, content=to_json(result))

    return JsonLlmClient(httpx.MockTransport(respond))


@lru_cache(maxsize=8)
def _decoder(result_type):
    return TypeAdapter(result_type)


class JsonLlmClient:
    """Private operation contract. No network transport is selected by default."""

    def __init__(self, transport: httpx.BaseTransport):
        self.transport = transport

    def _call(self, operation, result_type, *args):
        req = httpx.Request("POST", f"https://offline.invalid/v1/{operation}", json=to_jsonable_python(args))
        response = self.transport.handle_request(req)
        try:
            response.request = req
            response.raise_for_status()
            return _decoder(result_type).validate_json(response.read(), strict=True)
        finally:
            response.close()

    def summarize_requirements(self, doc: NormalizedDoc) -> RequirementsSummary:
        return self._call("summarize", RequirementsSummary, doc)

    def propose_approach(self, summary: RequirementsSummary, passages: list[RetrievedPassage]) -> list[str]:
        return self._call("approach", list[str], summary, passages)

    def propose_template(self, summary: RequirementsSummary) -> Template:
        return self._call("template", Template, summary)

    def draft_slides(self, summary: RequirementsSummary, template: Template,
                     passages: list[RetrievedPassage]) -> list[RfpSlide]:
        return self._call("draft", list[RfpSlide], summary, template, passages)

    def chat_edit(self, slides: list[RfpSlide], instruction: str) -> ChatEditResult:
        return self._call("edit", ChatEditResult, slides, instruction)

    def suggest_improvements(self, summary: RequirementsSummary, slides: list[RfpSlide]) -> list[str]:
        return self._call("improve", list[str], summary, slides)
