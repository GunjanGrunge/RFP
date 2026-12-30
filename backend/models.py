"""Core data model shared by all backend services.

Defined by sdd/briefs/_shared-interface.md; other modules import these, never edit them.
"""
from dataclasses import dataclass, field


@dataclass
class Section:            # one parsed chunk of an uploaded document
    title: str
    text: str
    source_ref: str       # e.g. "slide 3" or "page 2"


@dataclass
class NormalizedDoc:
    filename: str
    kind: str             # "pptx" | "docx" | "pdf"
    sections: list[Section] = field(default_factory=list)


@dataclass
class RfpSlide:
    position: int
    title: str
    body: str
    notes: str = ""
    edited: bool = False  # True after a direct edit (store.update_slide)


@dataclass
class Template:
    template_id: str      # uuid4 string, immutable
    version: int          # starts at 1
    name: str
    source: str           # "library" | "upload" | "ai"
    status: str           # "draft" | "approved"
    structure: dict       # ordered section titles + guidance prompts
    layout_file_ref: str | None = None  # opaque name in the template-files dir, never a path
    # Audit trail: assigned by the store only (ISO-8601 UTC, e.g. "2026-12-21T09:30:00Z").
    created_at: str = ""
    approved_by: str | None = None
    approved_at: str | None = None
    created_by: str | None = None  # the uploader (source "upload" only); None otherwise


@dataclass
class Rfp:
    rfp_id: str           # uuid4 string, immutable
    title: str
    use_case: str
    status: str           # "draft" | "in_review" | "final"
    created_by: str
    template_id: str | None = None
    template_version: int | None = None
    slides: list[RfpSlide] = field(default_factory=list)
    final_file_ref: str | None = None
    # Audit trail: assigned by the store only (ISO-8601 UTC, e.g. "2026-12-21T09:30:00Z").
    created_at: str = ""
    updated_at: str = ""
    submitted_by: str | None = None
    submitted_at: str | None = None
    finalized_by: str | None = None
    finalized_at: str | None = None
    # Bumped by the store on every change; save_rfp rejects a copy whose revision is stale.
    revision: int = 0
