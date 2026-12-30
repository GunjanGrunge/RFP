"""Drafting HTTP routes (sdd/briefs3/_shared-contract.md, sdd/briefs4/_shared-contract.md).

None of these routes finalizes an RFP; only POST /rfps/{id}/finalize in routes.py does.
An AI template becomes approved only through POST /templates/{id}/{version}/approve.
Every human name is checked by the store's one rule (backend.store.validate_name).

Errors: StaleRfpError -> 409, other store ValueErrors -> 400 (the store's message),
an unknown id -> 404 naming it. Chat and slide edits need a draft (400 otherwise).
"""
import dataclasses
import re
import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from backend.llm.base import RequirementsSummary
from backend.models import NormalizedDoc, Rfp, Section, Template
from backend.services.drafting import DraftingService
from backend.store import (RFP_ORDERS, SLIDE_BODY_MAX, SLIDE_TITLE_MAX, StaleRfpError, Store,
                           validate_name)

# Body size limits: generous for the real UI, but every field is bounded.
NAME_MAX = 200            # names, titles, ids
TEXT_MAX = 5000           # prompts, instructions, use_case
# A summary is built from the upload (title from the filename, items from its
# sentences), so its limits exceed anything summarize returns after clamping.
SUMMARY_TITLE_MAX = 1000
SUMMARY_ITEM_MAX = 5000   # one summary list item
SUMMARY_ITEMS_MAX = 200   # summary list length
SECTIONS_MAX = 50         # template structure sections
PROPOSAL_CHARS_MAX = 50_000  # an ai_proposal's name + section titles + prompts
# Parsed uploads (summarize body): one page, slide or docx section is often far
# longer than TEXT_MAX, so the document has its own, larger bounds.
DOC_FILENAME_MAX = 255
DOC_TITLE_MAX = 1000
DOC_REF_MAX = 200
DOC_SECTION_TEXT_MAX = 1_000_000
DOC_SECTIONS_MAX = 10_000
DOC_TEXT_TOTAL_MAX = 5_000_000

RFP_STATUSES = ("draft", "in_review", "final")
STALE_DETAIL = "This RFP changed since it was loaded; reload it and try again"
IN_REVIEW_DETAIL = "This RFP is in review. Return the RFP to draft to edit it"
FINAL_DETAIL = "An approved RFP cannot be edited"
DEFAULT_PROPOSAL_NAME = "AI proposal"

Name = Annotated[str, Field(max_length=NAME_MAX)]
Text = Annotated[str, Field(max_length=TEXT_MAX)]
Item = Annotated[str, Field(max_length=SUMMARY_ITEM_MAX)]
Items = Annotated[list[Item], Field(max_length=SUMMARY_ITEMS_MAX)]


class SectionIn(BaseModel):
    title: Annotated[str, Field(max_length=DOC_TITLE_MAX)]
    text: Annotated[str, Field(max_length=DOC_SECTION_TEXT_MAX)]
    source_ref: Annotated[str, Field(max_length=DOC_REF_MAX)]


class NormalizedDocIn(BaseModel):
    filename: Annotated[str, Field(max_length=DOC_FILENAME_MAX)]
    kind: Literal["pptx", "docx", "pdf"]
    sections: list[SectionIn] = Field(default_factory=list, max_length=DOC_SECTIONS_MAX)

    @model_validator(mode="after")
    def _total_text(self):
        if sum(len(s.text) for s in self.sections) > DOC_TEXT_TOTAL_MAX:
            raise ValueError(f"document text exceeds {DOC_TEXT_TOTAL_MAX} characters")
        return self


class SummaryIn(BaseModel):
    title: Annotated[str, Field(max_length=SUMMARY_TITLE_MAX)]
    use_case: Text
    scope: Items = Field(default_factory=list)
    constraints: Items = Field(default_factory=list)
    evaluation: Items = Field(default_factory=list)


class TemplateSectionIn(BaseModel):
    title: Name
    prompt: Text


class TemplateStructureIn(BaseModel):
    sections: list[TemplateSectionIn] = Field(max_length=SECTIONS_MAX)


class TemplateIn(BaseModel):
    template_id: Name
    version: int
    name: Name
    source: Annotated[str, Field(max_length=20)]
    status: Annotated[str, Field(max_length=20)]
    structure: TemplateStructureIn
    layout_file_ref: Annotated[str, Field(max_length=1000)] | None = None

    @model_validator(mode="after")
    def _total_size(self):
        total = len(self.name) + sum(len(s.title) + len(s.prompt) for s in self.structure.sections)
        if total > PROPOSAL_CHARS_MAX:
            raise ValueError(f"template exceeds {PROPOSAL_CHARS_MAX} characters")
        return self


class ApproveBody(BaseModel):
    approved_by: Name


class DraftBody(BaseModel):
    approach: Text = ""
    summary: SummaryIn
    template_id: Name
    version: int
    created_by: Name
    ai_proposal: TemplateIn | None = None


class ChatBody(BaseModel):
    instruction: Text


class SubmitBody(BaseModel):
    submitted_by: Name


class ReturnBody(BaseModel):
    returned_by: Name


class SlidePatchIn(BaseModel):
    """Only title and body: any other field (notes, edited, position...) is ignored."""
    title: Annotated[str, Field(max_length=SLIDE_TITLE_MAX)] | None = None
    body: Annotated[str, Field(max_length=SLIDE_BODY_MAX)] | None = None


def _summary(s: SummaryIn) -> RequirementsSummary:
    return RequirementsSummary(**s.model_dump())


def _clip(s: str, limit: int) -> str:
    """At most `limit` characters, and always valid UTF-8 (a lone surrogate becomes '?')."""
    s = s.encode("utf-8", "replace").decode("utf-8")
    return s if len(s) <= limit else s[:limit - 1] + "\u2026"


def _clamp_summary(s: RequirementsSummary) -> RequirementsSummary:
    """Never return a summary that suggest/draft (SummaryIn) would reject."""
    def items(xs: list[str]) -> list[str]:
        return [_clip(x, SUMMARY_ITEM_MAX) for x in xs[:SUMMARY_ITEMS_MAX]]
    return RequirementsSummary(_clip(s.title, SUMMARY_TITLE_MAX), _clip(s.use_case, TEXT_MAX),
                               items(s.scope), items(s.constraints), items(s.evaluation))


def _clamp_template(t: Template, store: Store) -> Template:
    """Never propose a template that the draft route (TemplateIn + its identity checks)
    would reject, nor one that silently resolves to a stored template.

    Tolerates an LLM's sloppy proposal: a missing or non-text title becomes
    "Section N", a missing prompt "", a non-object section an empty one. The proposal
    is always a new, unsaved ai/draft v1 with a fresh canonical id, no layout file and
    no audit fields.
    """
    name = _clip(t.name if isinstance(t.name, str) else DEFAULT_PROPOSAL_NAME, NAME_MAX)
    structure = t.structure if isinstance(t.structure, dict) else {}
    raw = structure.get("sections")
    sections = []
    for n, x in enumerate(raw[:SECTIONS_MAX] if isinstance(raw, list) else [], start=1):
        x = x if isinstance(x, dict) else {}
        title, prompt = x.get("title"), x.get("prompt")
        sections.append({"title": _clip(title if isinstance(title, str) else f"Section {n}", NAME_MAX),
                         "prompt": _clip(prompt if isinstance(prompt, str) else "", TEXT_MAX)})
    fixed = len(name) + sum(len(x["title"]) for x in sections)
    if fixed + sum(len(x["prompt"]) for x in sections) > PROPOSAL_CHARS_MAX:
        # Share what is left of the total evenly; >= 796 chars per prompt at the limits.
        each = (PROPOSAL_CHARS_MAX - fixed) // len(sections)
        for x in sections:
            x["prompt"] = _clip(x["prompt"], each)
    tid = t.template_id
    if not (isinstance(tid, str) and _canonical_uuid(tid)) or _template_exists(store, tid):
        tid = str(uuid.uuid4())
    return Template(tid, 1, name, "ai", "draft", {"sections": sections}, None)


def _find_template(store: Store, template_id: str, version: int) -> Template | None:
    for t in store.list_templates(latest_only=False):
        if t.template_id == template_id and t.version == version:
            return t
    return None


def _template_exists(store: Store, template_id: str) -> bool:
    return any(t.template_id == template_id for t in store.list_templates(latest_only=False))


def _canonical_uuid(s: str) -> bool:
    try:
        return str(uuid.UUID(s)) == s
    except ValueError:
        return False


def _template_names(store: Store) -> dict:
    return {(t.template_id, t.version): t.name for t in store.list_templates(latest_only=False)}


def _rfp_summary(r: Rfp, names: dict) -> dict:
    """The list item (RfpSummary): never slide content."""
    return {
        "rfp_id": r.rfp_id, "title": r.title, "use_case": r.use_case, "status": r.status,
        "created_by": r.created_by, "created_at": r.created_at, "updated_at": r.updated_at,
        "slide_count": len(r.slides), "template_id": r.template_id,
        "template_version": r.template_version,
        "template_name": names.get((r.template_id, r.template_version)),
        "submitted_by": r.submitted_by, "submitted_at": r.submitted_at,
        "finalized_by": r.finalized_by, "finalized_at": r.finalized_at,
    }


# "Based on past RFP <uuid>: <excerpt>"; the excerpt runs to the next citation or the end.
_CITATION = re.compile(r"(?<![\w-])Based on past RFP "
                       r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}):")
_MODEL_GENERATED = "model-generated"


def _parse_citations(notes) -> list[tuple[str, str]]:
    """(lower-case rfp_id, excerpt) per citation in the notes; [] for missing or non-text notes."""
    if not isinstance(notes, str):
        return []
    found = list(_CITATION.finditer(notes))
    ends = [m.start() for m in found[1:]] + [len(notes)]
    return [(m.group(1).lower(), notes[m.end():end].strip()) for m, end in zip(found, ends)]


def _text_or_none(v):
    return v if isinstance(v, str) else None


def build_drafting_router(store: Store, service: DraftingService) -> APIRouter:
    router = APIRouter()

    def get_or_404(rfp_id: str) -> Rfp:
        try:
            return store.get_rfp(rfp_id)
        except KeyError:
            raise HTTPException(404, f"rfp {rfp_id} not found") from None

    def require_draft(status) -> None:
        if status == "in_review":
            raise HTTPException(400, IN_REVIEW_DETAIL)
        if status == "final":
            raise HTTPException(400, FINAL_DETAIL)
        if status != "draft":
            raise HTTPException(400, "Only a draft RFP can be edited")

    def edit_error(rfp_id: str, e: Exception) -> HTTPException:
        """The HTTP error for a failed chat save or slide edit."""
        if isinstance(e, StaleRfpError):
            return HTTPException(409, STALE_DETAIL)
        try:
            require_draft(get_or_404(rfp_id).status)  # frozen meanwhile: say so clearly
        except HTTPException as frozen:
            return frozen
        return HTTPException(400, str(e))

    @router.post("/requirements/summarize")
    def summarize(body: NormalizedDocIn):
        doc = NormalizedDoc(body.filename, body.kind,
                            [Section(**s.model_dump()) for s in body.sections])
        return dataclasses.asdict(_clamp_summary(service.summarize(doc)))

    @router.post("/approach/suggest")
    def suggest_approach(body: SummaryIn):
        steps, passages = service.suggest_approach(_summary(body))
        return {"steps": steps, "source": "model-generated",
                "related_rfp_ids": list(dict.fromkeys(p.rfp_id for p in passages))}

    @router.post("/templates/suggest")
    def suggest(body: SummaryIn):
        # Saves nothing and never picks: the user chooses from the returned options.
        choices = service.suggest_templates(_summary(body))
        choices.ai_proposed = _clamp_template(choices.ai_proposed, store)
        return dataclasses.asdict(choices)

    @router.get("/templates/{template_id}/{version}")
    def get_template(template_id: str, version: int):
        t = _find_template(store, template_id, version)
        if t is None:
            raise HTTPException(404, f"template {template_id} v{version} not found")
        return dataclasses.asdict(t)

    @router.post("/templates/{template_id}/{version}/approve")
    def approve_template(template_id: str, version: int, body: ApproveBody):
        try:  # the store checks the name (validate_name) before looking up the template
            return dataclasses.asdict(store.approve_template(template_id, version, body.approved_by))
        except KeyError:
            raise HTTPException(404, f"template {template_id} v{version} not found") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @router.post("/rfps/draft")
    def draft(body: DraftBody):
        # The store's own rule, checked before anything (e.g. a new AI template) is saved.
        try:
            validate_name(body.created_by, "starting an RFP", for_created_by=True)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        template = _find_template(store, body.template_id, body.version)
        if template is None:
            # Only a not-yet-saved proposal may come from the caller; an existing
            # template is always the stored copy and the caller's copy is ignored.
            p = body.ai_proposal
            if p is None:
                raise HTTPException(404, f"template {body.template_id} v{body.version} not found")
            if (p.template_id, p.version) != (body.template_id, body.version):
                raise HTTPException(400, "ai_proposal does not match template_id and version")
            # A new proposal's id is server-shaped; never echo the caller's id back.
            if not _canonical_uuid(p.template_id):
                raise HTTPException(400, "a new ai_proposal template_id must be a canonical lowercase UUID")
            # New versions of a stored template are never created through this route.
            if _template_exists(store, p.template_id):
                raise HTTPException(400, f"template {p.template_id} already exists; new versions "
                                         "cannot be created through the draft route")
            if p.version != 1:
                raise HTTPException(400, "a new ai_proposal must be version 1")
            # layout_file_ref is a server file path; never accept one from the caller.
            template = Template(p.template_id, p.version, p.name, p.source, p.status,
                                p.structure.model_dump(), None)
        try:
            # The service saves an "ai" proposal as draft and rejects any other unsaved template.
            rfp = service.start_draft(_summary(body.summary), template, body.created_by,
                                      approach=body.approach.strip())
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        return dataclasses.asdict(rfp)

    @router.get("/rfps")
    def list_rfps(status: str | None = None, order: str = "recent"):
        if status is not None and status not in RFP_STATUSES:
            raise HTTPException(400, f"status must be one of: {', '.join(RFP_STATUSES)}")
        if order not in RFP_ORDERS:
            raise HTTPException(400, f"order must be one of: {', '.join(RFP_ORDERS)}")
        names = _template_names(store)
        return [_rfp_summary(r, names) for r in store.list_rfps(status, order=order)]

    @router.get("/rfps/{rfp_id}")
    def get_rfp(rfp_id: str):
        return dataclasses.asdict(get_or_404(rfp_id))

    @router.post("/rfps/{rfp_id}/chat")
    def chat(rfp_id: str, body: ChatBody):
        require_draft(get_or_404(rfp_id).status)  # never ask the LLM to edit a frozen RFP
        try:
            result = service.chat(rfp_id, body.instruction)
        except KeyError:
            raise HTTPException(404, f"rfp {rfp_id} not found") from None
        except ValueError as e:
            raise edit_error(rfp_id, e) from None
        # The stored copy, so `edited` and `revision` agree with the next GET /rfps/{id}.
        stored = get_or_404(rfp_id)
        suggestions = result.suggestions if isinstance(result.suggestions, list) else []
        return {
            "slides": [dataclasses.asdict(s) for s in stored.slides],
            "reply": _clip(result.reply if isinstance(result.reply, str) else "", TEXT_MAX),
            "suggestions": [_clip(s, TEXT_MAX) for s in suggestions if isinstance(s, str)],
            "revision": stored.revision,
        }

    @router.post("/rfps/{rfp_id}/submit-for-review")
    def submit_for_review(rfp_id: str, body: SubmitBody):
        try:  # the store checks the name and the draft status
            return dataclasses.asdict(store.submit_for_review(rfp_id, body.submitted_by))
        except KeyError:
            raise HTTPException(404, f"rfp {rfp_id} not found") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @router.post("/rfps/{rfp_id}/return-to-draft")
    def return_to_draft(rfp_id: str, body: ReturnBody):
        try:  # the store checks the name and the in_review status
            return dataclasses.asdict(store.return_to_draft(rfp_id, body.returned_by))
        except KeyError:
            raise HTTPException(404, f"rfp {rfp_id} not found") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @router.patch("/rfps/{rfp_id}/slides/{position}")
    def patch_slide(rfp_id: str, position: int, body: SlidePatchIn):
        require_draft(get_or_404(rfp_id).status)
        # The store needs a title or a body, changes only this slide's title/body and
        # marks it edited; notes never change.
        try:
            return dataclasses.asdict(store.update_slide(rfp_id, position, title=body.title, body=body.body))
        except KeyError:
            get_or_404(rfp_id)
            raise HTTPException(404, f"rfp {rfp_id} has no slide at position {position}") from None
        except ValueError as e:
            raise edit_error(rfp_id, e) from None

    @router.get("/rfps/{rfp_id}/citations")
    def citations(rfp_id: str):
        rfp = get_or_404(rfp_id)
        names = _template_names(store)
        cited: dict[str, tuple] = {}

        def source(rid: str) -> tuple:
            """(title, template name) of a cited RFP; (None, None) if it is unknown."""
            if rid not in cited:
                try:
                    past = store.get_rfp(rid)
                    cited[rid] = (_text_or_none(past.title),
                                  _text_or_none(names.get((past.template_id, past.template_version))))
                except KeyError:
                    cited[rid] = (None, None)
            return cited[rid]

        slides, total = [], 0
        for s in rfp.slides:
            notes = getattr(s, "notes", None)
            found = _parse_citations(notes)
            total += len(found)
            slides.append({
                "position": getattr(s, "position", None),
                "model_generated": not found and isinstance(notes, str) and _MODEL_GENERATED in notes.lower(),
                "edited": getattr(s, "edited", False) is True,
                "citations": [{"rfp_id": rid, "rfp_title": source(rid)[0], "template_name": source(rid)[1],
                               "excerpt": excerpt} for rid, excerpt in found],
            })
        return {"total_matches": total, "slides": slides}

    return router
