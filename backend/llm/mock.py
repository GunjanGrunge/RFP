"""Deterministic, offline LlmClient used for the mock slice and tests."""
import copy
import re
import uuid

from backend.llm.base import ChatEditResult, RequirementsSummary, RetrievedPassage
from backend.models import NormalizedDoc, RfpSlide, Template

NO_SOURCE_NOTE = "Model-generated (no past RFP source)"

# (keyword, use case); first match wins, in this priority order.
_SCENARIOS = [
    ("security", "Security tooling and compliance"),
    ("cloud", "Cloud migration"),
    ("data", "Data platform and analytics"),
    ("software", "Software development"),
]
_DEFAULT_SCENARIO = "General services procurement"

_EXTRA = {
    "Security tooling and compliance": "Security and Compliance",
    "Cloud migration": "Migration Approach",
    "Data platform and analytics": "Data Architecture",
    "Software development": "Delivery Methodology",
}


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


class MockLlmClient:
    def __init__(self, *, record_calls: bool = True) -> None:
        self.record_calls = record_calls
        self.calls: list[tuple[str, tuple]] = []

    def _rec(self, name: str, *args) -> None:
        if self.record_calls:
            self.calls.append((name, args))

    def propose_approach(self, summary: RequirementsSummary,
                         passages: list[RetrievedPassage]) -> list[str]:
        self._rec("propose_approach", summary, passages)
        steps = [f"Confirm the delivery goals for {summary.use_case}."]
        steps.extend(f"Describe how the team will deliver: {item}" for item in summary.scope[:3])
        steps.extend(f"Plan a mitigation for: {item}" for item in summary.constraints[:2])
        steps.extend(f"Show evidence for: {item}" for item in summary.evaluation[:2])
        return steps

    def summarize_requirements(self, doc: NormalizedDoc) -> RequirementsSummary:
        self._rec("summarize_requirements", doc)
        text = " ".join(f"{s.title} {s.text}" for s in doc.sections)
        low = text.lower()
        use_case = next((u for k, u in _SCENARIOS if k in low), _DEFAULT_SCENARIO)
        sents = [x for s in doc.sections for x in _sentences(s.text)]
        stem = doc.filename.rsplit(".", 1)[0]
        return RequirementsSummary(
            title=f"{use_case}: {stem}",
            use_case=use_case,
            scope=sents[:5] or ["Scope to be confirmed"],
            constraints=["Budget and timeline to be confirmed",
                         "Vendor must meet stated compliance requirements"],
            evaluation=["Technical approach", "Price", "Relevant experience"],
        )

    def propose_template(self, summary: RequirementsSummary) -> Template:
        self._rec("propose_template", summary)
        titles = [
            ("Executive Summary", "Summarise the buyer need and our proposed solution."),
            ("Understanding of Requirements", "Restate scope and constraints in our own words."),
            (_EXTRA.get(summary.use_case, "Proposed Approach"),
             f"Describe the approach for: {summary.use_case}."),
            ("Timeline and Milestones", "Phase plan with dates and deliverables."),
            ("Team and Experience", "Key staff and comparable past engagements."),
            ("Pricing", "Pricing model and assumptions."),
        ]
        return Template(
            template_id=str(uuid.uuid4()), version=1,
            name=f"AI proposal: {summary.use_case}", source="ai", status="draft",
            structure={"sections": [{"title": t, "prompt": p} for t, p in titles]},
        )

    def draft_slides(self, summary: RequirementsSummary, template: Template,
                     passages: list[RetrievedPassage]) -> list[RfpSlide]:
        self._rec("draft_slides", summary, template, passages)
        # Each passage is used at most once: first by matching title, then
        # leftovers are handed to still-unmatched sections in order.
        sections = template.structure["sections"]
        assigned: dict[int, RetrievedPassage] = {}
        unused = list(passages)
        for idx, sec in enumerate(sections):
            key = sec["title"].strip().lower()
            hit = next((p for p in unused if p.slide_title.strip().lower() == key), None)
            if hit is not None:
                assigned[idx] = hit
                unused.remove(hit)
        for idx in range(len(sections)):
            if idx not in assigned and unused:
                assigned[idx] = unused.pop(0)
        slides = []
        for i, sec in enumerate(sections, start=1):
            title = sec["title"]
            p = assigned.get(i - 1)
            body = (f"{title} for {summary.title}.\n"
                    f"Use case: {summary.use_case}.\n"
                    f"Guidance: {sec.get('prompt', '')}\n"
                    + "\n".join(f"- {s}" for s in summary.scope[:3]))
            notes = (f"Based on past RFP {p.rfp_id}: {p.text}" if p else NO_SOURCE_NOTE)
            slides.append(RfpSlide(i, title, body, notes))
        return slides

    def chat_edit(self, slides: list[RfpSlide], instruction: str) -> ChatEditResult:
        self._rec("chat_edit", slides, instruction)
        new = copy.deepcopy(slides)
        text = instruction.strip()

        def renumber() -> None:
            for i, s in enumerate(new, start=1):
                s.position = i

        m = re.fullmatch(r"rename slide (\d+) to (.+)", text, re.I)
        if m and 1 <= int(m[1]) <= len(new):
            n, name = int(m[1]), m[2].strip()
            new[n - 1].title = name
            return ChatEditResult(new, f"Renamed slide {n} to '{name}'.",
                                  ["Review the body text of the renamed slide."])
        m = re.fullmatch(r"add a slide about (.+)", text, re.I)
        if m:
            topic = m[1].strip().rstrip(".")
            new.append(RfpSlide(len(new) + 1, topic.title(),
                                f"Draft content about {topic}.", NO_SOURCE_NOTE))
            renumber()
            return ChatEditResult(new, f"Added slide {len(new)} about {topic}.",
                                  [f"Add specifics to the new '{topic}' slide."])
        m = re.fullmatch(r"remove slide (\d+)", text, re.I)
        if m and 1 <= int(m[1]) <= len(new):
            n = int(m[1])
            gone = new.pop(n - 1)
            renumber()
            return ChatEditResult(new, f"Removed slide {n} ('{gone.title}').",
                                  ["Check the deck still covers all required sections."])
        reason = "no slide with that number" if m else "I did not understand that"
        return ChatEditResult(
            new,
            f"No changes made ({reason}). Try: 'rename slide 2 to X', "
            "'add a slide about Y', or 'remove slide 3'.",
            ["rename slide 1 to Overview", "add a slide about Risks", "remove slide 2"],
        )

    def suggest_improvements(self, summary: RequirementsSummary,
                             slides: list[RfpSlide]) -> list[str]:
        self._rec("suggest_improvements", summary, slides)
        out = [f"Tie each slide back to the evaluation criterion: {e}."
               for e in summary.evaluation[:2]]
        out += [f"Slide {s.position} ('{s.title}') has no cited past RFP; add evidence."
                for s in slides if s.notes == NO_SOURCE_NOTE][:3]
        return out or ["Review the deck for consistency of terminology."]
