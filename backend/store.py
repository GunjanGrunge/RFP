"""Persistence for templates and RFPs, with template provenance.

Rules (see .claude/skills/template-provenance/SKILL.md):
- rfp_id / template_id are uuid4 strings, assigned once by the store.
- Editing a template creates a new version; stored versions are never mutated
  (except a human approving a draft). Versions start at 1 and grow by exactly 1.
- A template's source is fixed by version 1; no later version may change it.
- An "ai" or "upload" template (every version) stays "draft" until
  approve_template is called by a human for that version.
- Template.created_by is kept only for source "upload" (validated and trimmed
  like an audit name); for "library" and "ai" it is always None. Like source, it
  is fixed by version 1: later versions inherit it and may not change it.
- Only finalize_rfp makes an RFP "final", and only with a human, a template
  reference and an approved template.
- RFP status: draft -> in_review (submit_for_review) -> draft (return_to_draft);
  draft or in_review -> final (finalize_rfp); final is terminal. Callers may only
  save drafts, and only over a draft.
- Audit fields (created_at, updated_at, submitted_*, finalized_*, approved_*) are
  set by the store only. Every human name (approve, finalize, submit, return and a
  new RFP's created_by) goes through one validator before anything changes: a str
  (exactly str, no subclass) of at most NAME_MAX characters, valid UTF-8 (no lone
  surrogate), not blank (is_blank_name), and, once trimmed, free of control
  characters, line/paragraph separators and bidi override/isolate characters.
  Audit names are stored trimmed (linear time). created_by is stored as sent, so
  it must be free of those characters everywhere, edges included.
- All stored text must be valid UTF-8, or every later JSON read would fail.
- Slide.edited is store-owned: only update_slide sets it; save_rfp derives it from
  the stored slides only (same position or same content), see save_rfp.
- Every RFP change bumps Rfp.revision; save_rfp over an existing RFP raises
  StaleRfpError unless the caller's copy has the stored revision.
- Every public InMemoryStore method runs under one re-entrant lock, so a request
  can never interleave with another (FastAPI runs sync routes in a threadpool).
"""
import copy
import dataclasses
import functools
import threading
import unicodedata
import uuid
from datetime import datetime, timezone
from typing import Callable, Protocol, runtime_checkable

from backend.models import Rfp, Template

TEMPLATE_SOURCES = ("library", "upload", "ai")
# Sources whose templates are drafts until a named human approves them.
_HUMAN_APPROVED_SOURCES = frozenset({"upload", "ai"})
# Fields new_template_version may not change: identity, lineage, approval and the uploader.
_FIXED_TEMPLATE_FIELDS = frozenset({"template_id", "version", "source", "status", "created_by"})
RFP_ORDERS = ("id", "recent")
NAME_MAX = 200            # longest accepted human name, checked before any other work
SLIDE_TITLE_MAX = 200
SLIDE_BODY_MAX = 5000

# Letters that render as empty space; the rest is decided by Unicode category.
_BLANK_LETTERS = frozenset("\u115f\u1160\u3164\uffa0\u2800")
# Control, format (zero-width, BOM, bidi), surrogate, private, unassigned,
# separators and lone combining marks.
_INVISIBLE_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zs", "Zl", "Zp", "Mn", "Me"})
# Bidi embeddings/overrides (U+202A-U+202E) and isolates (U+2066-U+2069): never inside a name.
_BIDI_CONTROLS = frozenset(map(chr, [*range(0x202A, 0x202F), *range(0x2066, 0x206A)]))
# Line and paragraph separators (Zl, Zp) behave like a newline: never inside a name.
_LINE_SEPARATORS = frozenset(map(chr, (0x2028, 0x2029)))


class StaleRfpError(ValueError):
    """save_rfp was given a copy of an RFP that has changed since the copy was loaded."""


def _is_blank_char(ch: str) -> bool:
    return ch.isspace() or ch in _BLANK_LETTERS or unicodedata.category(ch) in _INVISIBLE_CATEGORIES


def is_blank_name(name) -> bool:
    """The one blank-name rule: True when the name has no visible character.

    Same rule as the client's isBlankName (e.g. only U+200B, U+FEFF, NUL, U+3164).
    A non-string is blank. "Ja\u200dne" is not blank: it has visible letters.
    """
    if not isinstance(name, str):
        return True
    return all(_is_blank_char(ch) for ch in name)


def _is_invisible_mark(ch: str) -> bool:
    """CGJ and variation selectors: marks that never show, even on a letter."""
    o = ord(ch)
    return o == 0x034F or 0xFE00 <= o <= 0xFE0F or 0xE0100 <= o <= 0xE01EF


def _is_visible_mark(ch: str) -> bool:
    return unicodedata.category(ch) in ("Mn", "Me") and not _is_invisible_mark(ch)


def _trim_name(name: str) -> str:
    """Strip blank-set characters (whitespace, zero-width, BOM, bidi controls, CGJ,
    variation selectors, ...) from both ends, in one linear pass per end. Internal
    characters stay, and so does a run of combining marks at the end that sits on a
    visible character (e.g. "e" + U+0301)."""
    start, end = 0, len(name)
    while start < end and _is_blank_char(name[start]):
        start += 1
    while end > start and _is_blank_char(name[end - 1]):
        if not _is_visible_mark(name[end - 1]):
            end -= 1
            continue
        k = end - 1  # name[start] is not blank, so this run of marks stops after start
        while k > start and _is_visible_mark(name[k - 1]):
            k -= 1
        if not _is_blank_char(name[k - 1]):
            break    # the marks sit on a visible character: keep them
        end = k      # the marks sit on a blank character: drop the whole run at once
    return name[start:end]


def _utf8_ok(s: str) -> bool:
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate
        return False
    return True


def _require_utf8(value, what: str) -> None:
    """Every str inside value (dict keys and values, lists) must encode as UTF-8."""
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, str):
            if not _utf8_ok(v):
                raise ValueError(f"{what} contains text that is not valid UTF-8 (a lone surrogate)")
        elif isinstance(v, dict):
            stack.extend(v.keys())
            stack.extend(v.values())
        elif isinstance(v, (list, tuple)):
            stack.extend(v)


@runtime_checkable
class Store(Protocol):
    def save_template(self, t: Template) -> Template: ...
    def new_template_version(self, template_id: str, **changes) -> Template: ...
    def approve_template(self, template_id: str, version: int, approved_by: str) -> Template: ...
    def save_rfp(self, r: Rfp) -> Rfp: ...
    def finalize_rfp(self, rfp_id: str, finalized_by: str) -> Rfp: ...
    def rfps_for_template(self, template_id: str, version: int | None = None) -> list[Rfp]: ...
    def template_for_rfp(self, rfp_id: str) -> Template: ...
    def get_rfp(self, rfp_id: str) -> Rfp: ...
    def list_templates(self, latest_only: bool = True) -> list[Template]: ...
    def list_rfps(self, status: str | None = None, order: str = "id") -> list[Rfp]: ...
    def submit_for_review(self, rfp_id: str, submitted_by: str) -> Rfp: ...
    def return_to_draft(self, rfp_id: str, returned_by: str) -> Rfp: ...
    def update_slide(self, rfp_id: str, position: int, title: str | None = None,
                     body: str | None = None) -> Rfp: ...


def validate_name(name, what: str = "name", *, for_created_by: bool = False) -> str:
    """The one name validator, used by every store method that takes a human name.

    Public so routes can check a name first with exactly the store's rule. Raises
    ValueError (messages start with `what`, e.g. "finalizing an RFP"). Returns the
    trimmed name (audit-name rule: approve, finalize, submit, return), or with
    for_created_by=True the name exactly as sent, after rejecting control, bidi and
    line-separator characters anywhere in it (it is stored untrimmed).

    Cheap checks come first, so an oversized name costs O(1) under the store lock.
    A str subclass is rejected: its len()/iteration could lie.
    """
    who, action = name, what
    if type(who) is not str:
        raise ValueError(f"{action} requires a named human (a text name)")
    if len(who) > NAME_MAX:
        raise ValueError(f"{action}: a name must be at most {NAME_MAX} characters")
    if not _utf8_ok(who):
        raise ValueError(f"{action}: the name is not valid UTF-8 text (it contains a lone surrogate)")
    if is_blank_name(who):
        raise ValueError(f"{action} requires a named human")
    name = _trim_name(who)
    for ch in (who if for_created_by else name):
        if unicodedata.category(ch) == "Cc":
            raise ValueError(f"{action}: a name may not contain control characters such as newline or tab")
        if ch in _LINE_SEPARATORS:
            raise ValueError(f"{action}: a name may not contain control characters such as a line separator")
        if ch in _BIDI_CONTROLS:
            raise ValueError(f"{action}: a name may not contain bidi override or isolate characters")
    return who if for_created_by else name


def _content_key(slide):
    """(title, body) when both are str, else None (never matches)."""
    if type(slide.title) is str and type(slide.body) is str:
        return slide.title, slide.body
    return None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _atomic(method):
    """Run a public InMemoryStore method, copies and timestamp included, under the store lock."""
    @functools.wraps(method)
    def locked(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return locked


class InMemoryStore(Store):
    """Dict-backed Store. Returns copies so callers cannot mutate stored state.

    `clock` (default: the current UTC time) exists so tests can pin timestamps.
    Every public method holds self._lock (re-entrant: methods call each other).
    Mutations validate first, then take the timestamp, then write.
    """

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._lock = threading.RLock()
        self._templates: dict[tuple[str, int], Template] = {}
        self._rfps: dict[str, Rfp] = {}
        self._clock = clock or _utc_now
        self._last_stamp = ""

    def _now(self) -> str:
        """ISO-8601 UTC with a 'Z' suffix; never earlier than a stamp already issued."""
        dt = self._clock()
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        self._last_stamp = max(dt.strftime("%Y-%m-%dT%H:%M:%SZ"), self._last_stamp)
        return self._last_stamp

    # --- templates ------------------------------------------------------

    @_atomic
    def save_template(self, t: Template) -> Template:
        # Exactly str: a subclass could compare equal to one source and hold another.
        if type(t.source) is not str or t.source not in TEMPLATE_SOURCES:
            raise ValueError(f"unknown template source {t.source!r}")
        # created_by is the uploader's name, for uploads only; any other source's is dropped.
        uploader = None
        if t.source == "upload" and t.created_by is not None:
            uploader = validate_name(t.created_by, "uploading a template")
        t = dataclasses.replace(t, created_by=uploader)
        _require_utf8(dataclasses.asdict(t), "the template")
        t = copy.deepcopy(t)
        if not t.template_id:
            t.template_id = str(uuid.uuid4())
        if (t.template_id, t.version) in self._templates:
            raise ValueError("template version already exists; use new_template_version")
        if self._has_template(t.template_id):
            # A template's source is fixed by version 1; versions only grow by one.
            latest = self._latest_template(t.template_id)
            if t.version != latest.version + 1:
                raise ValueError(f"next version of template {t.template_id} must be {latest.version + 1}")
            if t.source != latest.source:
                raise ValueError(f"template source is fixed as {latest.source!r}")
            if t.created_by is None:
                t.created_by = latest.created_by
            elif t.created_by != latest.created_by:
                raise ValueError("template created_by is fixed by version 1 and cannot change")
        elif t.version != 1:
            raise ValueError("a new template must start at version 1")
        if t.source in _HUMAN_APPROVED_SOURCES:
            t.status = "draft"
        # Audit fields are the store's: a caller (or a parent version) cannot supply them.
        t.created_at, t.approved_by, t.approved_at = self._now(), None, None
        self._templates[(t.template_id, t.version)] = t
        return copy.deepcopy(t)

    @_atomic
    def new_template_version(self, template_id: str, **changes) -> Template:
        fixed = sorted(_FIXED_TEMPLATE_FIELDS & changes.keys())
        if fixed:
            raise ValueError(f"new_template_version cannot change {', '.join(fixed)}")
        latest = self._latest_template(template_id)
        # Library versions inherit the parent's status; save_template resets ai and upload to draft.
        t = dataclasses.replace(copy.deepcopy(latest), version=latest.version + 1, **changes)
        return self.save_template(t)

    @_atomic
    def approve_template(self, template_id: str, version: int, approved_by: str) -> Template:
        who = validate_name(approved_by, "approving a template")
        t = self._get_template(template_id, version)
        if t.status != "approved" or t.approved_by is None:
            # Re-approving keeps the original approval record.
            t.status, t.approved_by, t.approved_at = "approved", who, self._now()
        return copy.deepcopy(t)

    @_atomic
    def list_templates(self, latest_only: bool = True) -> list[Template]:
        if latest_only:
            latest: dict[str, int] = {}
            for tid, v in self._templates:
                latest[tid] = max(v, latest.get(tid, v))
            found = [self._templates[(tid, v)] for tid, v in latest.items()]
        else:
            found = list(self._templates.values())
        # Sorted by (name, version); template_id breaks ties between same-named templates.
        return [copy.deepcopy(t) for t in sorted(found, key=lambda t: (t.name, t.version, t.template_id))]

    def _get_template(self, template_id: str, version: int) -> Template:
        try:
            return self._templates[(template_id, version)]
        except KeyError:
            raise KeyError(f"template {template_id} v{version} not found") from None

    def _has_template(self, template_id: str) -> bool:
        return any(tid == template_id for (tid, _) in self._templates)

    def _latest_template(self, template_id: str) -> Template:
        versions = [v for (tid, v) in self._templates if tid == template_id]
        if not versions:
            raise KeyError(f"template {template_id} not found")
        return self._templates[(template_id, max(versions))]

    # --- rfps -----------------------------------------------------------

    @_atomic
    def save_rfp(self, r: Rfp) -> Rfp:
        if r.status != "draft":
            raise ValueError("callers may only save draft RFPs; in_review and final are set "
                             "only by submit_for_review and finalize_rfp")
        existing = self._rfps.get(r.rfp_id) if r.rfp_id else None
        if existing is not None and r.revision != existing.revision:
            raise StaleRfpError(f"rfp {r.rfp_id} has changed since this copy was loaded (copy revision "
                                f"{r.revision}, stored revision {existing.revision}); reload it and try again")
        if existing is not None and existing.status != "draft":
            raise ValueError(f"an RFP that is {existing.status} cannot be changed")
        if (r.template_id is None) != (r.template_version is None):
            raise ValueError("template_id and template_version must be set together")
        if r.template_id is not None and (r.template_id, r.template_version) not in self._templates:
            raise ValueError(f"template {r.template_id} v{r.template_version} does not exist")
        if existing is None:
            validate_name(r.created_by, "starting an RFP", for_created_by=True)  # the draft route echoes it
        r = copy.deepcopy(r)
        if not r.rfp_id:
            r.rfp_id = str(uuid.uuid4())
        if existing is not None:
            r.created_by = existing.created_by  # the creator never changes
        # edited is the store's (only update_slide sets it). Each incoming slide's flag
        # comes ONLY from the stored slides: True if the stored slide at the same position
        # was edited, OR a stored edited slide has the same (title, body), i.e. the
        # human-edited content moved (a chat removed or inserted a slide). This
        # over-approximates on purpose: a stale True only flags citations as possibly out
        # of date (safe); a lost True would show a human-rewritten slide's citations as
        # current (unsafe). The caller's own flags are ignored, so it can neither set
        # nor clear a mark.
        marked = [s for s in existing.slides if s.edited] if existing is not None else []
        positions = {s.position for s in marked}
        contents = {k for k in map(_content_key, marked) if k is not None}
        for s in r.slides:
            s.edited = s.position in positions or (_content_key(s) or ()) in contents
        # Audit fields are the store's: keep the stored ones, ignore the caller's.
        audit = existing or Rfp("", "", "", "draft", "")
        r.submitted_by, r.submitted_at = audit.submitted_by, audit.submitted_at
        r.finalized_by, r.finalized_at = audit.finalized_by, audit.finalized_at
        r.created_at, r.updated_at = audit.created_at, audit.updated_at
        # Checked after the store-owned fields replaced the caller's, before the clock and the write.
        _require_utf8(dataclasses.asdict(r), "the RFP")
        r.revision = (existing.revision if existing is not None else 0) + 1
        r.updated_at = self._now()
        r.created_at = existing.created_at if existing is not None else r.updated_at
        self._rfps[r.rfp_id] = r
        return copy.deepcopy(r)

    @_atomic
    def submit_for_review(self, rfp_id: str, submitted_by: str) -> Rfp:
        r = self._get_rfp(rfp_id)
        who = validate_name(submitted_by, "sending an RFP for review")
        if r.status != "draft":
            raise ValueError(f"only a draft can be sent for review; this RFP is {r.status}")
        now = self._now()
        r.status, r.submitted_by = "in_review", who
        r.submitted_at = r.updated_at = now
        r.revision += 1
        return copy.deepcopy(r)

    @_atomic
    def return_to_draft(self, rfp_id: str, returned_by: str) -> Rfp:
        r = self._get_rfp(rfp_id)
        validate_name(returned_by, "returning an RFP to draft")
        if r.status != "in_review":
            raise ValueError(f"only an RFP in review can be returned to draft; this RFP is {r.status}")
        # submitted_by/at stay: they record the last submission.
        now = self._now()
        r.status, r.updated_at = "draft", now
        r.revision += 1
        return copy.deepcopy(r)

    @_atomic
    def update_slide(self, rfp_id: str, position: int, title: str | None = None,
                     body: str | None = None) -> Rfp:
        r = self._get_rfp(rfp_id)
        if r.status != "draft":
            raise ValueError(f"slides can only be edited on a draft; this RFP is {r.status}")
        if title is None and body is None:
            raise ValueError("a slide edit needs a title or a body")
        for value, label, limit in ((title, "title", SLIDE_TITLE_MAX), (body, "body", SLIDE_BODY_MAX)):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"slide {label} must be a string")
            if value is not None and len(value) > limit:
                raise ValueError(f"slide {label} must be at most {limit} characters")
            if value is not None and not _utf8_ok(value):
                raise ValueError(f"slide {label} is not valid UTF-8 text (it contains a lone surrogate)")
        if isinstance(position, bool) or not isinstance(position, int):
            raise ValueError("slide position must be an int")
        slide = next((s for s in r.slides if s.position == position), None)
        if slide is None:
            raise KeyError(f"rfp {rfp_id} has no slide at position {position}")
        now = self._now()
        if title is not None:
            slide.title = title
        if body is not None:
            slide.body = body
        slide.edited = True  # notes are never touched here
        r.updated_at = now
        r.revision += 1
        return copy.deepcopy(r)

    @_atomic
    def finalize_rfp(self, rfp_id: str, finalized_by: str) -> Rfp:
        r = self._get_rfp(rfp_id)
        who = validate_name(finalized_by, "finalizing an RFP")
        if r.status == "final":
            raise ValueError("RFP is already final")
        if r.status not in ("draft", "in_review"):
            raise ValueError(f"an RFP that is {r.status} cannot be finalized")
        if r.template_id is None or r.template_version is None:
            raise ValueError("cannot finalize an RFP without template_id and template_version")
        if self._get_template(r.template_id, r.template_version).status != "approved":
            raise ValueError("cannot finalize an RFP on a template that is not approved")
        now = self._now()
        r.status, r.finalized_by = "final", who
        r.finalized_at = r.updated_at = now
        r.revision += 1
        return copy.deepcopy(r)

    @_atomic
    def get_rfp(self, rfp_id: str) -> Rfp:
        return copy.deepcopy(self._get_rfp(rfp_id))

    @_atomic
    def list_rfps(self, status: str | None = None, order: str = "id") -> list[Rfp]:
        """order "id": by rfp_id; "recent": updated_at newest first, rfp_id breaking ties."""
        if order not in RFP_ORDERS:
            raise ValueError(f"unknown order {order!r}; use one of {', '.join(RFP_ORDERS)}")
        found = [self._rfps[rid] for rid in sorted(self._rfps)
                 if status is None or self._rfps[rid].status == status]
        if order == "recent":
            found.sort(key=lambda r: r.updated_at, reverse=True)  # stable: rfp_id order kept on ties
        return [copy.deepcopy(r) for r in found]

    def _get_rfp(self, rfp_id: str) -> Rfp:
        try:
            return self._rfps[rfp_id]
        except KeyError:
            raise KeyError(f"rfp {rfp_id} not found") from None

    # --- provenance -----------------------------------------------------

    @_atomic
    def rfps_for_template(self, template_id: str, version: int | None = None) -> list[Rfp]:
        return [
            copy.deepcopy(r)
            for r in self._rfps.values()
            if r.template_id == template_id and (version is None or r.template_version == version)
        ]

    @_atomic
    def template_for_rfp(self, rfp_id: str) -> Template:
        r = self._get_rfp(rfp_id)
        if r.template_id is None or r.template_version is None:
            raise ValueError(f"rfp {rfp_id} has no template")
        return copy.deepcopy(self._get_template(r.template_id, r.template_version))
