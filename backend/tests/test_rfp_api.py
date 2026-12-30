"""HTTP API for the redesign slice (sdd/briefs4/_shared-contract.md, "HTTP additions"):
GET /rfps, submit-for-review, return-to-draft, PATCH slides, citations, plus the
app-wide request rules (422 shape, JSON body cap, UTF-8-only JSON text)."""
import asyncio
import copy
import dataclasses
import io
import itertools
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pptx import Presentation

from backend.api.app import DEFAULT_MAX_JSON_BYTES, create_app
from backend.llm.mock import NO_SOURCE_NOTE, MockLlmClient
from backend.models import Rfp, RfpSlide, Template
from backend.samples.rfps import SAMPLE_RFPS
from backend.samples.seed import seed_store
from backend.samples.templates import SAMPLE_TEMPLATES
from backend.services.drafting import DraftingService
from backend.services.retrieval import index_rfps
from backend.store import InMemoryStore, StaleRfpError
from backend.vector import HashEmbedder, MemoryVectorStore

STANDARD = SAMPLE_TEMPLATES[0]  # library, approved, 7 sections
STALE = "This RFP changed since it was loaded; reload it and try again"
IN_REVIEW = "Return the RFP to draft to edit it"
FINAL = "An approved RFP cannot be edited"
SUMMARY_FIELDS = {"rfp_id", "title", "use_case", "status", "created_by", "created_at", "updated_at",
                  "slide_count", "template_id", "template_version", "template_name", "submitted_by",
                  "submitted_at", "finalized_by", "finalized_at"}
SUMMARY = {"title": "Security tooling and compliance: security-tender",
           "use_case": "Security tooling and compliance", "scope": ["Monitor endpoints"],
           "constraints": ["Budget to be confirmed"], "evaluation": ["Price"]}
DOC = {"filename": "security-tender.pdf", "kind": "pdf",
       "sections": [{"title": "Scope", "text": "We need a security operations service.",
                     "source_ref": "page 1"}]}

# The contract's blank-name list (AR3) plus the empty and spaces-only names.
BLANK_NAMES = ["", "   ", "\u200b", "\ufeff", "\u202e", "\u0000", "\u00a0", "\u3000", "\u2028", "\t",
               "\u3164", "\u2800", "\u115f", "\u1160", "\uffa0", "\u034f", "\ufe0f", "\u180e", "\u00ad",
               "\u0301\u0302"]
VISIBLE_WITH_ZERO_WIDTH = "Ja\u200bne"


def _clock():
    """A strictly increasing clock: every store timestamp is one second later."""
    base = datetime(2026, 12, 21, 9, 0, 0, tzinfo=timezone.utc)
    ticks = itertools.count()
    return lambda: base + timedelta(seconds=next(ticks))


class _RecordingLlm(MockLlmClient):
    pass


def _make(tmp_path, llm=None, clock=None, **app_kwargs):
    store = InMemoryStore(clock=clock or _clock())
    seed_store(store)
    llm = llm or _RecordingLlm()
    emb, vs = HashEmbedder(), MemoryVectorStore()
    index_rfps(store, emb, vs)
    service = DraftingService(store, llm, emb, vs)
    app = create_app(store=store, upload_dir=str(tmp_path / "up"), service=service, **app_kwargs)
    return TestClient(app, raise_server_exceptions=False), store, llm


@pytest.fixture
def env(tmp_path):
    return _make(tmp_path)


def _draft(c, created_by="ann", template_id=STANDARD.template_id):
    r = c.post("/rfps/draft", json={"summary": SUMMARY, "template_id": template_id, "version": 1,
                                    "created_by": created_by})
    assert r.status_code == 200, r.text
    return r.json()


def _assert_detail(r, status):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"detail"} and isinstance(body["detail"], str) and body["detail"]


def _assert_422_list(r):
    assert r.status_code == 422, r.text
    body = r.json()
    assert set(body) == {"detail"} and isinstance(body["detail"], list) and body["detail"]
    for item in body["detail"]:
        assert set(item) == {"loc", "msg", "type"}, item
        assert isinstance(item["loc"], list) and isinstance(item["msg"], str) and isinstance(item["type"], str)


def _snapshot(store):
    return (copy.deepcopy(store.list_templates(latest_only=False)), copy.deepcopy(store.list_rfps()))


def _raw(c, method, path, text, content_type="application/json"):
    headers = {"content-type": content_type} if content_type else {}
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    return c.request(method, path, content=data, headers=headers)


# --- GET /rfps ----------------------------------------------------------------

def test_list_returns_summary_fields_only_and_matches_the_store(env):
    c, store, _ = env
    mine = _draft(c)
    r = c.get("/rfps")
    assert r.status_code == 200
    items = r.json()
    assert len(items) == len(store.list_rfps()) == len(SAMPLE_RFPS) + 1
    names = {(t.template_id, t.version): t.name for t in store.list_templates(latest_only=False)}
    for item in items:
        assert set(item) == SUMMARY_FIELDS
        rfp = store.get_rfp(item["rfp_id"])
        expected = {k: getattr(rfp, k) for k in SUMMARY_FIELDS - {"slide_count", "template_name"}}
        assert {k: item[k] for k in expected} == expected
        assert item["slide_count"] == len(rfp.slides)
        assert item["template_name"] == names[(rfp.template_id, rfp.template_version)]
    # Slide content never leaves through the list.
    first_body = mine["slides"][0]["body"]
    assert first_body and first_body not in r.text
    assert "notes" not in r.text and "slides" not in r.text


def test_list_default_order_is_most_recently_updated_first(env):
    c, store, _ = env
    a, b = _draft(c), _draft(c)
    assert c.patch(f"/rfps/{a['rfp_id']}/slides/1", json={"title": "Touched"}).status_code == 200
    ids = [x["rfp_id"] for x in c.get("/rfps").json()]
    assert ids[:2] == [a["rfp_id"], b["rfp_id"]]
    assert ids == [r.rfp_id for r in store.list_rfps(order="recent")]
    assert c.get("/rfps?order=recent").json() == c.get("/rfps").json()


def test_list_order_id_sorts_by_rfp_id(env):
    c, store, _ = env
    _draft(c)
    newest = "ffffffff-ffff-4fff-bfff-ffffffffffff"  # last by id, first by recency
    store.save_rfp(Rfp(newest, "Newest", "u", "draft", "ann"))
    ids = [x["rfp_id"] for x in c.get("/rfps?order=id").json()]
    assert ids == sorted(ids) == [r.rfp_id for r in store.list_rfps()] and ids[-1] == newest
    assert c.get("/rfps").json()[0]["rfp_id"] == newest  # the default really is "recent"


@pytest.mark.parametrize("status", ["draft", "in_review", "final"])
def test_list_filters_by_status(env, status):
    c, store, _ = env
    d1, d2, d3 = _draft(c), _draft(c), _draft(c)
    assert c.post(f"/rfps/{d1['rfp_id']}/submit-for-review", json={"submitted_by": "sue"}).status_code == 200
    assert c.post(f"/rfps/{d2['rfp_id']}/finalize", json={"finalized_by": "fay"}).status_code == 200
    items = c.get(f"/rfps?status={status}").json()
    assert items and all(x["status"] == status for x in items)
    assert [x["rfp_id"] for x in items] == [r.rfp_id for r in store.list_rfps(status, order="recent")]
    for order in ("id", "recent"):
        got = [x["rfp_id"] for x in c.get(f"/rfps?status={status}&order={order}").json()]
        assert got == [r.rfp_id for r in store.list_rfps(status, order=order)]
    assert d3["rfp_id"] in [x["rfp_id"] for x in c.get("/rfps?status=draft").json()]


@pytest.mark.parametrize("query", ["status=FINAL", "status=", "status=approved", "status=draft%20",
                                   "order=ID", "order=", "order=newest", "order=recent%20"])
def test_list_rejects_unknown_status_or_order_with_400(env, query):
    c, _, _ = env
    _assert_detail(c.get(f"/rfps?{query}"), 400)


def test_list_template_name_is_null_without_a_known_template(env):
    c, store, _ = env
    bare = store.save_rfp(Rfp("", "No template", "u", "draft", "ann"))
    item = next(x for x in c.get("/rfps").json() if x["rfp_id"] == bare.rfp_id)
    assert item["template_id"] is None and item["template_version"] is None
    assert item["template_name"] is None and item["slide_count"] == 0


def test_list_template_name_is_the_pinned_version_name(env):
    c, store, _ = env
    rfp = _draft(c)
    store.new_template_version(STANDARD.template_id, name="Renamed v2")
    item = next(x for x in c.get("/rfps").json() if x["rfp_id"] == rfp["rfp_id"])
    assert item["template_version"] == 1 and item["template_name"] == STANDARD.name


# --- submit for review / return to draft ----------------------------------------

def test_submit_for_review_freezes_the_draft_with_a_named_human(env):
    c, store, _ = env
    rfp = _draft(c)
    r = c.post(f"/rfps/{rfp['rfp_id']}/submit-for-review", json={"submitted_by": "  Sue  "})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "in_review" and body["submitted_by"] == "Sue" and body["submitted_at"]
    assert body["revision"] == rfp["revision"] + 1
    assert body == dataclasses.asdict(store.get_rfp(rfp["rfp_id"])) == c.get(f"/rfps/{rfp['rfp_id']}").json()


def test_return_to_draft_unfreezes_and_keeps_the_submission_record(env):
    c, store, _ = env
    rfp = _draft(c)
    c.post(f"/rfps/{rfp['rfp_id']}/submit-for-review", json={"submitted_by": "Sue"})
    r = c.post(f"/rfps/{rfp['rfp_id']}/return-to-draft", json={"returned_by": "Rex"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "draft" and body["submitted_by"] == "Sue"
    assert body == dataclasses.asdict(store.get_rfp(rfp["rfp_id"]))


@pytest.mark.parametrize("name", BLANK_NAMES)
@pytest.mark.parametrize("route,field,start", [("submit-for-review", "submitted_by", "draft"),
                                               ("return-to-draft", "returned_by", "in_review"),
                                               ("finalize", "finalized_by", "draft"),
                                               ("finalize", "finalized_by", "in_review")])
def test_review_transitions_reject_every_blank_name(env, route, field, start, name):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    if start == "in_review":
        store.submit_for_review(rid, "Sue")
    before = store.get_rfp(rid)
    _assert_detail(c.post(f"/rfps/{rid}/{route}", json={field: name}), 400)
    assert store.get_rfp(rid) == before


@pytest.mark.parametrize("name", BLANK_NAMES)
def test_draft_and_approve_reject_every_blank_name(env, name):
    c, store, _ = env
    ai = c.post("/templates/suggest", json=SUMMARY).json()["ai_proposed"]
    before = _snapshot(store)
    _assert_detail(c.post("/rfps/draft", json={"summary": SUMMARY, "template_id": ai["template_id"],
                                               "version": 1, "created_by": name, "ai_proposal": ai}), 400)
    assert _snapshot(store) == before
    draft_ai = store.save_template(Template("", 1, "AI", "ai", "draft", {"sections": []}))
    _assert_detail(c.post(f"/templates/{draft_ai.template_id}/1/approve", json={"approved_by": name}), 400)
    assert [t for t in store.list_templates(False) if t.template_id == draft_ai.template_id][0].status == "draft"


def test_a_visible_name_with_an_internal_zero_width_char_is_accepted_everywhere(env):
    c, store, _ = env
    rid = _draft(c, created_by=VISIBLE_WITH_ZERO_WIDTH)["rfp_id"]
    assert c.post(f"/rfps/{rid}/submit-for-review", json={"submitted_by": VISIBLE_WITH_ZERO_WIDTH}).status_code == 200
    assert c.post(f"/rfps/{rid}/return-to-draft", json={"returned_by": VISIBLE_WITH_ZERO_WIDTH}).status_code == 200
    ai = store.save_template(Template("", 1, "AI", "ai", "draft", {"sections": []}))
    assert c.post(f"/templates/{ai.template_id}/1/approve",
                  json={"approved_by": VISIBLE_WITH_ZERO_WIDTH}).status_code == 200
    r = c.post(f"/rfps/{rid}/finalize", json={"finalized_by": VISIBLE_WITH_ZERO_WIDTH})
    assert r.status_code == 200 and r.json()["finalized_by"] == VISIBLE_WITH_ZERO_WIDTH


@pytest.mark.parametrize("route,field,status", [("submit-for-review", "submitted_by", "in_review"),
                                                ("submit-for-review", "submitted_by", "final"),
                                                ("return-to-draft", "returned_by", "draft"),
                                                ("return-to-draft", "returned_by", "final")])
def test_review_transitions_from_the_wrong_status_are_400(env, route, field, status):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    if status == "in_review":
        store.submit_for_review(rid, "Sue")
    elif status == "final":
        store.finalize_rfp(rid, "Fay")
    before = store.get_rfp(rid)
    _assert_detail(c.post(f"/rfps/{rid}/{route}", json={field: "bob"}), 400)
    assert store.get_rfp(rid) == before


@pytest.mark.parametrize("route,field", [("submit-for-review", "submitted_by"),
                                         ("return-to-draft", "returned_by")])
def test_review_transitions_on_an_unknown_rfp_are_404_naming_it(env, route, field):
    c, _, _ = env
    r = c.post(f"/rfps/no-such-rfp/{route}", json={field: "bob"})
    _assert_detail(r, 404)
    assert "no-such-rfp" in r.json()["detail"]


@pytest.mark.parametrize("route,body", [("submit-for-review", {}), ("submit-for-review", {"submitted_by": 5}),
                                        ("submit-for-review", {"submitted_by": "b" * 201}),
                                        ("return-to-draft", {}), ("return-to-draft", {"returned_by": ["x"]})])
def test_review_transition_bodies_are_validated(env, route, body):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    if route == "return-to-draft":
        store.submit_for_review(rid, "Sue")
    before = store.get_rfp(rid)
    _assert_422_list(c.post(f"/rfps/{rid}/{route}", json=body))
    assert store.get_rfp(rid) == before


def test_finalize_works_from_in_review(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    c.post(f"/rfps/{rid}/submit-for-review", json={"submitted_by": "Sue"})
    r = c.post(f"/rfps/{rid}/finalize", json={"finalized_by": "Fay"})
    assert r.status_code == 200 and r.json()["status"] == "final" and r.json()["finalized_by"] == "Fay"


# --- frozen RFPs reject edits ---------------------------------------------------

def test_in_review_rejects_chat_and_patch_until_returned_to_draft(env):
    c, store, llm = env
    rid = _draft(c)["rfp_id"]
    c.post(f"/rfps/{rid}/submit-for-review", json={"submitted_by": "Sue"})
    before, calls = store.get_rfp(rid), len(llm.calls)
    for r in (c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to X"}),
              c.patch(f"/rfps/{rid}/slides/1", json={"title": "X"})):
        _assert_detail(r, 400)
        assert IN_REVIEW in r.json()["detail"]
    # The frozen state is the reason given, even for an edit that is also incomplete.
    assert IN_REVIEW in c.patch(f"/rfps/{rid}/slides/1", json={}).json()["detail"]
    assert store.get_rfp(rid) == before
    assert len(llm.calls) == calls  # the LLM is not asked to edit a frozen RFP
    c.post(f"/rfps/{rid}/return-to-draft", json={"returned_by": "Rex"})
    assert c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to X"}).status_code == 200
    assert c.patch(f"/rfps/{rid}/slides/2", json={"title": "Y"}).status_code == 200


def test_final_rejects_chat_and_patch_with_a_clear_message(env):
    c, store, llm = env
    final = store.list_rfps("final")[0]
    calls = len(llm.calls)
    for r in (c.post(f"/rfps/{final.rfp_id}/chat", json={"instruction": "remove slide 1"}),
              c.patch(f"/rfps/{final.rfp_id}/slides/1", json={"body": "X"})):
        _assert_detail(r, 400)
        assert FINAL in r.json()["detail"]
    assert FINAL in c.patch(f"/rfps/{final.rfp_id}/slides/1", json={}).json()["detail"]
    assert store.get_rfp(final.rfp_id) == final
    assert len(llm.calls) == calls


class _SubmitDuringChatLlm(MockLlmClient):
    """While the LLM works, someone else sends the RFP for review."""

    def __init__(self):
        super().__init__()
        self.store = None

    def chat_edit(self, slides, instruction):
        rid = next(r.rfp_id for r in self.store.list_rfps("draft"))
        self.store.submit_for_review(rid, "Sue")
        return super().chat_edit(slides, instruction)


def test_review_started_during_a_chat_is_a_409_and_the_review_wins(tmp_path):
    llm = _SubmitDuringChatLlm()
    c, store, _ = _make(tmp_path, llm=llm)
    llm.store = store
    rid = _draft(c)["rfp_id"]
    r = c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to Lost"})
    _assert_detail(r, 409)
    assert r.json()["detail"] == STALE
    got = store.get_rfp(rid)
    assert got.status == "in_review" and got.slides[0].title != "Lost"


# --- PATCH /rfps/{id}/slides/{position} --------------------------------------------

def test_patch_title_changes_only_that_slide_title_and_marks_it_edited(env):
    c, store, _ = env
    rfp = _draft(c)
    r = c.patch(f"/rfps/{rfp['rfp_id']}/slides/2", json={"title": "New title"})
    assert r.status_code == 200, r.text
    body = r.json()
    expected = copy.deepcopy(rfp["slides"])
    expected[1].update(title="New title", edited=True)
    assert body["slides"] == expected
    assert body["revision"] == rfp["revision"] + 1 and body["status"] == "draft"
    assert body == dataclasses.asdict(store.get_rfp(rfp["rfp_id"])) == c.get(f"/rfps/{rfp['rfp_id']}").json()


def test_patch_body_and_both_fields(env):
    c, _, _ = env
    rfp = _draft(c)
    body = c.patch(f"/rfps/{rfp['rfp_id']}/slides/3", json={"body": "Line 1\nLine 2"}).json()
    assert body["slides"][2]["body"] == "Line 1\nLine 2" and body["slides"][2]["title"] == rfp["slides"][2]["title"]
    body = c.patch(f"/rfps/{rfp['rfp_id']}/slides/1", json={"title": "T", "body": "B"}).json()
    assert (body["slides"][0]["title"], body["slides"][0]["body"], body["slides"][0]["edited"]) == ("T", "B", True)
    assert [s["notes"] for s in body["slides"]] == [s["notes"] for s in rfp["slides"]]
    assert [s["edited"] for s in body["slides"]] == [True, False, True] + [False] * (len(rfp["slides"]) - 3)


def test_patch_never_changes_notes_or_other_fields(env):
    c, store, _ = env
    rfp = _draft(c)
    sneaky = {"title": "T", "notes": "HACKED", "edited": False, "position": 9, "status": "final",
              "template_id": "x", "created_by": "mallory"}
    body = c.patch(f"/rfps/{rfp['rfp_id']}/slides/1", json=sneaky).json()
    assert body["slides"][0]["notes"] == rfp["slides"][0]["notes"] and body["slides"][0]["position"] == 1
    assert body["slides"][0]["edited"] is True
    assert (body["status"], body["template_id"], body["created_by"]) == ("draft", STANDARD.template_id, "ann")
    before = store.get_rfp(rfp["rfp_id"])
    _assert_detail(c.patch(f"/rfps/{rfp['rfp_id']}/slides/1", json={"notes": "HACKED"}), 400)
    assert store.get_rfp(rfp["rfp_id"]) == before


@pytest.mark.parametrize("patch", [{}, {"title": None}, {"body": None}, {"title": None, "body": None}])
def test_patch_needs_a_title_or_a_body(env, patch):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    before = store.get_rfp(rid)
    _assert_detail(c.patch(f"/rfps/{rid}/slides/1", json=patch), 400)
    assert store.get_rfp(rid) == before


@pytest.mark.parametrize("patch", [{"title": "t" * 201}, {"body": "b" * 5001}, {"title": 5}, {"body": ["x"]},
                                   {"title": {"a": 1}}])
def test_patch_rejects_oversized_or_wrong_typed_fields(env, patch):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    before = store.get_rfp(rid)
    r = c.patch(f"/rfps/{rid}/slides/1", json=patch)
    if r.status_code == 422:
        _assert_422_list(r)
    else:
        _assert_detail(r, 400)
    assert store.get_rfp(rid) == before


def test_patch_at_the_limits_is_accepted(env):
    c, _, _ = env
    rid = _draft(c)["rfp_id"]
    r = c.patch(f"/rfps/{rid}/slides/1", json={"title": "t" * 200, "body": "b" * 5000})
    assert r.status_code == 200 and r.json()["slides"][0]["title"] == "t" * 200
    assert c.patch(f"/rfps/{rid}/slides/2", json={"title": ""}).status_code == 200


def test_patch_unknown_rfp_or_position_is_404_naming_it(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    before = store.get_rfp(rid)
    r = c.patch("/rfps/no-such-rfp/slides/1", json={"title": "x"})
    _assert_detail(r, 404)
    assert "no-such-rfp" in r.json()["detail"]
    for position in (0, -1, 99, 2 ** 70):
        r = c.patch(f"/rfps/{rid}/slides/{position}", json={"title": "x"})
        _assert_detail(r, 404)
        assert str(position) in r.json()["detail"]
    _assert_422_list(c.patch(f"/rfps/{rid}/slides/first", json={"title": "x"}))
    assert store.get_rfp(rid) == before


# --- chat replies with the stored copy ------------------------------------------------

class _ForgingLlm(MockLlmClient):
    """Claims every slide was human-edited: the stored copy must not believe it."""

    def chat_edit(self, slides, instruction):
        result = super().chat_edit(slides, instruction)
        for s in result.slides:
            s.edited = True
        return result


def test_chat_reply_is_the_stored_copy_with_its_revision(tmp_path):
    c, store, _ = _make(tmp_path, llm=_ForgingLlm())
    rfp = _draft(c)
    r = c.post(f"/rfps/{rfp['rfp_id']}/chat", json={"instruction": "rename slide 1 to Overview"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"slides", "reply", "suggestions", "revision"}
    got = c.get(f"/rfps/{rfp['rfp_id']}").json()
    assert body["slides"] == got["slides"] and body["revision"] == got["revision"] == rfp["revision"] + 1
    assert body["slides"][0]["title"] == "Overview"
    assert not any(s["edited"] for s in body["slides"])  # the LLM cannot mark slides edited
    assert body["reply"].startswith("Renamed slide 1") and body["suggestions"]


def test_chat_reply_matches_the_next_get_after_a_human_edit_and_a_removal(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    assert c.patch(f"/rfps/{rid}/slides/3", json={"title": "HUMAN EDIT"}).status_code == 200
    body = c.post(f"/rfps/{rid}/chat", json={"instruction": "remove slide 2"}).json()
    got = c.get(f"/rfps/{rid}").json()
    assert body["slides"] == got["slides"] and body["revision"] == got["revision"]
    human = next(s for s in body["slides"] if s["title"] == "HUMAN EDIT")
    assert human["position"] == 2 and human["edited"] is True


class _ConcurrentEditLlm(MockLlmClient):
    """While the LLM works, a human edits slide 2 directly."""

    def __init__(self):
        super().__init__()
        self.store = None

    def chat_edit(self, slides, instruction):
        rid = next(r.rfp_id for r in self.store.list_rfps("draft"))
        self.store.update_slide(rid, 2, title="Concurrent human edit")
        return super().chat_edit(slides, instruction)


def test_chat_over_a_concurrent_edit_is_409_and_keeps_the_human_edit(tmp_path):
    llm = _ConcurrentEditLlm()
    c, store, _ = _make(tmp_path, llm=llm)
    llm.store = store
    rid = _draft(c)["rfp_id"]
    r = c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to Lost"})
    _assert_detail(r, 409)
    assert r.json()["detail"] == STALE
    got = store.get_rfp(rid)
    assert got.slides[1].title == "Concurrent human edit" and got.slides[0].title != "Lost"


# --- GET /rfps/{id}/citations -------------------------------------------------------

def test_citations_of_a_mock_draft_name_the_past_rfps_and_templates(env):
    c, store, _ = env
    rfp = _draft(c)
    r = c.get(f"/rfps/{rfp['rfp_id']}/citations")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"total_matches", "slides"}
    assert [s["position"] for s in body["slides"]] == [s["position"] for s in rfp["slides"]]
    past = {p.rfp_id: p for p in SAMPLE_RFPS}
    total = 0
    for slide, src in zip(body["slides"], rfp["slides"]):
        assert set(slide) == {"position", "model_generated", "edited", "citations"}
        assert slide["edited"] is False
        if src["notes"] == NO_SOURCE_NOTE:
            assert slide["model_generated"] is True and slide["citations"] == []
            continue
        assert slide["model_generated"] is False and len(slide["citations"]) == 1
        cit = slide["citations"][0]
        assert set(cit) == {"rfp_id", "rfp_title", "template_name", "excerpt"}
        assert cit["rfp_id"] in past and cit["rfp_title"] == past[cit["rfp_id"]].title
        assert cit["template_name"] == store.template_for_rfp(cit["rfp_id"]).name
        assert src["notes"] == f"Based on past RFP {cit['rfp_id']}: {cit['excerpt']}"
        total += 1
    assert total > 0 and body["total_matches"] == total


def test_citations_parse_sloppy_notes_without_failing(env):
    c, store, _ = env
    p1, p2 = SAMPLE_RFPS[0], SAMPLE_RFPS[1]
    ghost = "11111111-1111-4111-8111-111111111111"
    notes = [
        f"Based on past RFP {p1.rfp_id}: first excerpt\nBased on past RFP {p2.rfp_id}: second excerpt",
        f"Based on past RFP {ghost}: ghost",
        "",
        NO_SOURCE_NOTE,
        f"Model-generated draft.\nBased on past RFP {p1.rfp_id}: mixed",
        "Based on past RFP nope: not an id",
        f"Intro line\n  Based on past RFP {p1.rfp_id.upper()}: spans\ntwo lines",
        None,
        42,
        f"Based on past RFP {p2.rfp_id}:",
        f"Context. Based on past RFP {p2.rfp_id}: inline",
        f"WasBased on past RFP {p1.rfp_id}: glued to a word, not a citation",
    ]
    slides = [RfpSlide(i, f"S{i}", "b", n) for i, n in enumerate(notes, start=1)]
    rfp = store.save_rfp(Rfp("", "Sloppy", "u", "draft", "ann", STANDARD.template_id, 1, slides))
    store.update_slide(rfp.rfp_id, 2, title="human")
    r = c.get(f"/rfps/{rfp.rfp_id}/citations")
    assert r.status_code == 200, r.text
    t1 = store.template_for_rfp(p1.rfp_id).name
    t2 = store.template_for_rfp(p2.rfp_id).name
    # A newer version must not rename the citation: the cited RFP pinned its version.
    store.new_template_version(p1.template_id, name="Renamed later")

    def cit(rid, title, tname, excerpt):
        return {"rfp_id": rid, "rfp_title": title, "template_name": tname, "excerpt": excerpt}

    expected = [
        (False, False, [cit(p1.rfp_id, p1.title, t1, "first excerpt"), cit(p2.rfp_id, p2.title, t2, "second excerpt")]),
        (False, True, [cit(ghost, None, None, "ghost")]),
        (False, False, []),
        (True, False, []),
        (False, False, [cit(p1.rfp_id, p1.title, t1, "mixed")]),
        (False, False, []),
        (False, False, [cit(p1.rfp_id, p1.title, t1, "spans\ntwo lines")]),
        (False, False, []),
        (False, False, []),
        (False, False, [cit(p2.rfp_id, p2.title, t2, "")]),
        (False, False, [cit(p2.rfp_id, p2.title, t2, "inline")]),
        (False, False, []),
    ]
    assert r.json() == {
        "total_matches": 7,
        "slides": [{"position": i, "model_generated": mg, "edited": ed, "citations": cs}
                   for i, (mg, ed, cs) in enumerate(expected, start=1)],
    }


def test_citations_of_a_draft_or_templateless_rfp_give_its_title_and_no_content(env):
    c, store, _ = env
    other = store.save_rfp(Rfp("", "Someone's draft", "u", "draft", "bob",
                               slides=[RfpSlide(1, "Secret", "SECRET BODY", "SECRET NOTES")]))
    rfp = store.save_rfp(Rfp("", "Mine", "u", "draft", "ann", STANDARD.template_id, 1,
                             [RfpSlide(1, "A", "b", f"Based on past RFP {other.rfp_id}: my own words")]))
    r = c.get(f"/rfps/{rfp.rfp_id}/citations")
    assert r.status_code == 200
    assert r.json()["slides"][0]["citations"] == [
        {"rfp_id": other.rfp_id, "rfp_title": "Someone's draft", "template_name": None, "excerpt": "my own words"}]
    assert "SECRET" not in r.text


def test_citations_with_a_missing_cited_template_give_a_null_name(env):
    c, store, _ = env
    past = store.save_rfp(Rfp("", "Past", "u", "draft", "bob", STANDARD.template_id, 1))
    # A cited RFP whose pinned version is gone from the store (sloppy data from another store).
    store._rfps[past.rfp_id].template_version = 99
    rfp = store.save_rfp(Rfp("", "Mine", "u", "draft", "ann", None, None,
                             [RfpSlide(1, "A", "b", f"Based on past RFP {past.rfp_id}: x")]))
    r = c.get(f"/rfps/{rfp.rfp_id}/citations")
    assert r.status_code == 200
    assert r.json()["slides"][0]["citations"][0]["template_name"] is None
    assert r.json()["slides"][0]["citations"][0]["rfp_title"] == "Past"


def test_citations_of_an_unknown_rfp_are_404_naming_it(env):
    c, _, _ = env
    r = c.get("/rfps/no-such-rfp/citations")
    _assert_detail(r, 404)
    assert "no-such-rfp" in r.json()["detail"]


def test_citations_mark_edited_slides(env):
    c, _, _ = env
    rfp = _draft(c)
    c.patch(f"/rfps/{rfp['rfp_id']}/slides/1", json={"body": "rewritten"})
    slides = c.get(f"/rfps/{rfp['rfp_id']}/citations").json()["slides"]
    assert [s["edited"] for s in slides] == [True] + [False] * (len(slides) - 1)


# --- no new route finalizes or approves ----------------------------------------------

def test_no_new_route_finalizes_or_approves(env):
    c, store, _ = env
    ai = c.post("/templates/suggest", json=SUMMARY).json()["ai_proposed"]
    rfp = c.post("/rfps/draft", json={"summary": SUMMARY, "template_id": ai["template_id"], "version": 1,
                                      "created_by": "ann", "ai_proposal": ai}).json()
    rid = rfp["rfp_id"]
    calls = [
        lambda: c.get("/rfps"),
        lambda: c.get("/rfps?status=draft&order=id"),
        lambda: c.patch(f"/rfps/{rid}/slides/1", json={"title": "T"}),
        lambda: c.get(f"/rfps/{rid}/citations"),
        lambda: c.post(f"/rfps/{rid}/chat", json={"instruction": "add a slide about Risks"}),
        lambda: c.post(f"/rfps/{rid}/submit-for-review", json={"submitted_by": "Sue"}),
        lambda: c.post(f"/rfps/{rid}/return-to-draft", json={"returned_by": "Rex"}),
    ]
    for call in calls:
        assert call().status_code == 200
        got = store.get_rfp(rid)
        assert got.status != "final" and got.finalized_by is None
        tpl = [t for t in store.list_templates(False) if t.template_id == ai["template_id"]]
        assert tpl[0].status == "draft" and tpl[0].approved_by is None
    _assert_detail(c.post(f"/rfps/{rid}/finalize", json={"finalized_by": "bob"}), 400)  # template not approved


# --- app-wide request rules ------------------------------------------------------------

def _route_bodies(c, store):
    """Every JSON body of every route, valid, keyed by (method, path)."""
    rid = _draft(c)["rfp_id"]
    in_review = _draft(c)["rfp_id"]
    store.submit_for_review(in_review, "Sue")
    ai = c.post("/templates/suggest", json=SUMMARY).json()["ai_proposed"]
    draft_ai = store.save_template(Template("", 1, "AI", "ai", "draft", {"sections": []}))
    return [
        ("POST", "/requirements/summarize", DOC),
        ("POST", "/templates/suggest", SUMMARY),
        ("POST", f"/templates/{draft_ai.template_id}/1/approve", {"approved_by": "bob"}),
        ("POST", "/rfps/draft", {"summary": SUMMARY, "template_id": ai["template_id"], "version": 1,
                                 "created_by": "ann", "ai_proposal": ai}),
        ("POST", f"/rfps/{rid}/chat", {"instruction": "rename slide 1 to X"}),
        ("PATCH", f"/rfps/{rid}/slides/1", {"title": "X", "body": "Y"}),
        ("POST", f"/rfps/{rid}/submit-for-review", {"submitted_by": "bob"}),
        ("POST", f"/rfps/{in_review}/return-to-draft", {"returned_by": "bob"}),
        ("POST", f"/rfps/{rid}/finalize", {"finalized_by": "bob"}),
    ]


ROUTE_NAMES = ["summarize", "suggest", "approve", "draft", "chat", "patch", "submit", "return", "finalize"]


def _string_paths(value, path=()):
    """Paths to every string leaf in a JSON value."""
    if isinstance(value, str):
        yield path
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _string_paths(v, path + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _string_paths(v, path + (i,))


def _set(value, path, new):
    value = copy.deepcopy(value)
    target = value
    for p in path[:-1]:
        target = target[p]
    target[path[-1]] = new
    return value


@pytest.mark.parametrize("index", range(len(ROUTE_NAMES)), ids=ROUTE_NAMES)
def test_every_route_accepts_its_valid_body(tmp_path, index):
    c, store, _ = _make(tmp_path)
    method, path, body = _route_bodies(c, store)[index]
    r = c.request(method, path, json=body)
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("index", range(len(ROUTE_NAMES)), ids=ROUTE_NAMES)
def test_a_lone_surrogate_anywhere_in_any_body_is_422_before_any_work(tmp_path, index):
    c, store, llm = _make(tmp_path)
    method, path, body = _route_bodies(c, store)[index]
    cases = [_set(body, p, s) for p in _string_paths(body) for s in ("\ud800", "ok\udfffok", "\udc00")]
    cases.append(dict(body, extra_ignored_field="x\ud800"))
    cases.append(dict(body, **{"key\ud800": 1}))
    cases.append(dict(body, **{"k\ud800": ["v\udc00"]}))  # the reported loc would hold the bad key
    cases.append(dict(body, nested=[{"deep": [{"k": ["\udbff"]}]}]))
    before, calls = _snapshot(store), len(llm.calls)
    for case in cases:
        text = json.dumps(case)  # ensure_ascii: a lone surrogate becomes a \udXXX escape
        assert "\\ud" in text
        _assert_422_list(_raw(c, method, path, text))
        assert _snapshot(store) == before and len(llm.calls) == calls, case
    # Raw (not escaped) surrogate bytes, and a body with no content-type header at all.
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    first = next(_string_paths(body))
    marked = json.dumps(_set(body, first, "@@MARK@@"), ensure_ascii=False).encode("utf-8")
    assert raw  # the valid body itself is plain UTF-8
    _assert_422_list(_raw(c, method, path, marked.replace(b"@@MARK@@", b"\xed\xa0\x80")))
    extra = json.dumps(dict(body, ignored="@@MARK@@"), ensure_ascii=False).encode("utf-8")
    _assert_422_list(_raw(c, method, path, extra.replace(b"@@MARK@@", b"\xed\xa0\x80")))
    for bad in (_set(body, first, "\ud800"), dict(body, ignored="\ud800")):
        _assert_422_list(_raw(c, method, path, json.dumps(bad), content_type=None))
        _assert_422_list(_raw(c, method, path, json.dumps(bad), content_type="application/json; charset=utf-8"))
    assert _snapshot(store) == before and len(llm.calls) == calls
    # GETs still work afterwards: nothing unencodable was stored.
    assert c.get("/rfps").status_code == 200 and c.get("/templates").status_code == 200


def test_a_valid_surrogate_pair_is_ordinary_text(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    r = _raw(c, "PATCH", f"/rfps/{rid}/slides/1", '{"title": "Launch \\ud83d\\ude80"}')
    assert r.status_code == 200 and r.json()["slides"][0]["title"] == "Launch \U0001F680"


def test_a_utf16_body_with_a_lone_surrogate_is_422(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    before = store.get_rfp(rid)
    text = '{"title": "a\ud800b"}'.encode("utf-16-le", "surrogatepass")
    r = _raw(c, "PATCH", f"/rfps/{rid}/slides/1", text)
    assert r.status_code in (400, 422) and "detail" in r.json()
    assert store.get_rfp(rid) == before


def _nested(body, depth):
    marked = json.dumps(dict(body, **{next(iter(body)): "@@NEST@@"}))
    return marked.replace('"@@NEST@@"', "[" * depth + "]" * depth)


@pytest.mark.parametrize("depth", [1000, 5000, 100000])
def test_deeply_nested_bodies_never_500_on_any_route(tmp_path, depth):
    c, store, llm = _make(tmp_path)
    bodies = _route_bodies(c, store)
    before, calls = _snapshot(store), len(llm.calls)
    for method, path, body in bodies:
        r = _raw(c, method, path, _nested(body, depth))
        assert r.status_code in (400, 422), (path, r.status_code, r.text[:200])
        if r.status_code == 422:
            _assert_422_list(r)
        else:
            _assert_detail(r, 400)
    assert _snapshot(store) == before and len(llm.calls) == calls


def test_422_never_echoes_the_input(env):
    c, _, _ = env
    rid = _draft(c)["rfp_id"]
    marker = "SECRET-MARKER-" + "x" * 50
    for method, path, body in [("POST", f"/rfps/{rid}/chat", {"instruction": [marker]}),
                               ("POST", "/templates/suggest", {"title": {"k": marker}, "use_case": 5}),
                               ("PATCH", f"/rfps/{rid}/slides/1", {"title": marker * 10}),
                               ("POST", "/requirements/summarize", {"filename": marker, "kind": marker})]:
        r = c.request(method, path, json=body)
        _assert_422_list(r)
        assert marker not in r.text and "input" not in r.text


def test_422_locations_are_short_and_name_the_bad_field(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    key = "k" * 5000
    r = _raw(c, "POST", f"/rfps/{rid}/chat", json.dumps({"instruction": "x", "outer": {key: ["ok", "\ud800"]}}))
    _assert_422_list(r)
    loc = r.json()["detail"][0]["loc"]
    assert loc[:2] == ["body", "outer"] and loc[3] == 1
    assert len(loc[2]) <= 300 and loc[2].startswith("kkk")
    assert len(r.content) < 2000


def test_422_lists_at_most_50_problems(env):
    c, _, _ = env
    r = c.post("/requirements/summarize", json=dict(DOC, sections=[{"title": 1}] * 300))
    _assert_422_list(r)
    assert len(r.json()["detail"]) == 50


def test_422_for_a_non_json_body_and_bad_bytes_is_not_a_500(env):
    c, _, _ = env
    rid = _draft(c)["rfp_id"]
    for data, ctype in [(b"\xff\xfe\xfa", "text/plain"), (b"not json", "application/json"),
                        (b"\xff", "application/json"), (b"[1, 2]", "application/json"),
                        (b'{"instruction": "x", }', "application/json"), (b"1" * 5000, "application/json")]:
        r = _raw(c, "POST", f"/rfps/{rid}/chat", data, content_type=ctype)
        assert r.status_code in (400, 422), (data[:20], r.status_code, r.text)
        assert "detail" in r.json()


def _deep_list(depth):
    value = []
    for _ in range(depth):
        value = [value]
    return value


def test_the_422_handler_itself_never_echoes_or_500s_on_unencodable_or_deep_errors(tmp_path):
    """Defense in depth: even a validation error the body rules cannot see (raised past
    them, e.g. by a route) holding a lone surrogate or a 100000-deep input is a clean 422."""
    app = create_app(store=InMemoryStore(), upload_dir=str(tmp_path))

    @app.post("/probe")
    def probe():
        raise RequestValidationError([
            {"loc": ("body", "k\ud800ey", 3), "msg": "bad\udc00 value", "type": "t\ud800",
             "input": "SECRET\ud800"},
            {"loc": ("body", "deep"), "msg": "too deep", "type": "value_error", "input": _deep_list(100000),
             "ctx": {"error": ValueError("SECRET ctx")}},
        ])

    r = TestClient(app, raise_server_exceptions=False).post("/probe")
    _assert_422_list(r)
    assert r.json()["detail"] == [{"loc": ["body", "k?ey", 3], "msg": "bad? value", "type": "t?"},
                                  {"loc": ["body", "deep"], "msg": "too deep", "type": "value_error"}]
    assert "SECRET" not in r.text and "input" not in r.text and "ctx" not in r.text


def test_store_errors_reach_the_client_as_400_with_the_stores_message(env):
    c, store, _ = env
    rid = _draft(c)["rfp_id"]
    r = c.patch(f"/rfps/{rid}/slides/1", json={})
    _assert_detail(r, 400)
    assert r.json()["detail"] == "a slide edit needs a title or a body"
    store.submit_for_review(rid, "Sue")
    r = c.post(f"/rfps/{rid}/submit-for-review", json={"submitted_by": "bob"})
    _assert_detail(r, 400)
    assert r.json()["detail"] == "only a draft can be sent for review; this RFP is in_review"
    r = c.post(f"/rfps/{rid}/return-to-draft", json={"returned_by": "bo\nb"})
    _assert_detail(r, 400)
    assert "control characters" in r.json()["detail"]
    draft_ai = store.save_template(Template("", 1, "AI", "ai", "draft", {"sections": []}))
    r = c.post(f"/templates/{draft_ai.template_id}/1/approve", json={"approved_by": "​"})
    _assert_detail(r, 400)
    assert "requires a named human" in r.json()["detail"]
    r = c.post(f"/templates/{draft_ai.template_id}/7/approve", json={"approved_by": "bob"})
    _assert_detail(r, 404)
    assert draft_ai.template_id in r.json()["detail"] and "v7" in r.json()["detail"]


class _StaleOnEditStore(InMemoryStore):
    """A store whose slide edit loses a revision race (another writer got there first)."""

    def update_slide(self, rfp_id, position, title=None, body=None):
        raise StaleRfpError(f"rfp {rfp_id} has changed since this copy was loaded (copy revision 1, stored 2)")


def test_a_stale_slide_edit_is_409_with_the_reload_message(tmp_path):
    store = _StaleOnEditStore(clock=_clock())
    seed_store(store)
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path)), raise_server_exceptions=False)
    rid = _draft(c)["rfp_id"]
    r = c.patch(f"/rfps/{rid}/slides/1", json={"title": "Late edit"})
    _assert_detail(r, 409)
    assert r.json()["detail"] == STALE  # the fixed message, not the store's internals


def test_default_json_body_cap_is_6_mib():
    assert DEFAULT_MAX_JSON_BYTES == 6 * 1024 * 1024


def test_json_body_over_the_cap_is_413_and_saves_nothing(tmp_path):
    c, store, llm = _make(tmp_path, max_json_bytes=2000)
    rid = _draft(c)["rfp_id"]
    before, calls = _snapshot(store), len(llm.calls)
    big = {"instruction": "rename slide 1 to " + "x" * 3000}
    r = c.post(f"/rfps/{rid}/chat", json=big)
    _assert_detail(r, 413)
    # Without a Content-Length (chunked), and with a non-JSON content type.
    chunks = (json.dumps(big)[i:i + 500].encode() for i in range(0, 4000, 500))
    _assert_detail(c.post(f"/rfps/{rid}/chat", content=chunks, headers={"content-type": "application/json"}), 413)
    _assert_detail(_raw(c, "POST", f"/rfps/{rid}/chat", "x" * 3000, content_type="text/plain"), 413)
    _assert_detail(_raw(c, "POST", f"/rfps/{rid}/chat", "x" * 3000, content_type="multipart/form-data; boundary=x"), 413)
    assert _snapshot(store) == before and len(llm.calls) == calls
    ok = c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to " + "x" * 1900})
    assert ok.status_code == 200, ok.text


def test_default_cap_rejects_a_7_mb_body_and_keeps_a_5_mb_document(tmp_path):
    c, store, _ = _make(tmp_path)
    sec = DOC["sections"][0]
    big = dict(DOC, sections=[dict(sec, text="We need security. " * 400_000)])  # 7.2 MB
    _assert_detail(c.post("/requirements/summarize", json=big), 413)
    ok = dict(DOC, sections=[dict(sec, text="x" * 1_000_000)] * 5)  # 5 MB: at DOC_TEXT_TOTAL_MAX
    assert c.post("/requirements/summarize", json=ok).status_code == 200


def _pptx_bytes(padding=0):
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Scope"
    s.placeholders[1].text = "Build a portal. " + "x" * padding
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def test_multipart_uploads_keep_their_own_cap(tmp_path):
    c, _, _ = _make(tmp_path, max_json_bytes=1000)
    data = _pptx_bytes(padding=20_000)
    assert len(data) > 1000
    r = c.post("/uploads", files={"file": ("req.pptx", data)})
    assert r.status_code == 200, r.text
    assert r.json()["kind"] == "pptx"
    small_upload_cap = TestClient(create_app(store=InMemoryStore(), upload_dir=str(tmp_path / "u2"),
                                             max_upload_bytes=10))
    _assert_detail(small_upload_cap.post("/uploads", files={"file": ("req.pptx", data)}), 413)


# --- sloppy LLM output and races never become a 500 ----------------------------------

class _SloppyChatLlm(MockLlmClient):
    def __init__(self, reply="ok\ud800", suggestions=("a\udc00", 5, None)):
        super().__init__()
        self.reply, self.suggestions = reply, suggestions

    def chat_edit(self, slides, instruction):
        result = super().chat_edit(slides, instruction)
        result.reply, result.suggestions = self.reply, list(self.suggestions)
        return result


@pytest.mark.parametrize("reply,suggestions,want_reply,want_suggestions", [
    ("ok\ud800", ("a\udc00", 5, None), "ok?", ["a?"]),
    (None, (), "", []),
    ("r" * 6000, ("s" * 6000,), "r" * 4999 + "\u2026", ["s" * 4999 + "\u2026"]),
])
def test_chat_reply_text_from_the_llm_is_always_valid_json(tmp_path, reply, suggestions, want_reply,
                                                         want_suggestions):
    c, store, _ = _make(tmp_path, llm=_SloppyChatLlm(reply, suggestions))
    rid = _draft(c)["rfp_id"]
    r = c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to Overview"})
    assert r.status_code == 200, r.text
    assert (r.json()["reply"], r.json()["suggestions"]) == (want_reply, want_suggestions)
    assert store.get_rfp(rid).slides[0].title == "Overview"


class _NullSuggestionsLlm(MockLlmClient):
    def chat_edit(self, slides, instruction):
        return dataclasses.replace(super().chat_edit(slides, instruction), suggestions=None)


def test_suggestions_null_from_the_llm_is_an_empty_list(tmp_path):
    c, _, _ = _make(tmp_path, llm=_NullSuggestionsLlm())
    rid = _draft(c)["rfp_id"]
    r = c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to Overview"})
    assert r.status_code == 200 and r.json()["suggestions"] == []


class _UnencodableSlidesLlm(MockLlmClient):
    def chat_edit(self, slides, instruction):
        result = super().chat_edit(slides, instruction)
        result.slides[0].title = "bad\ud800"
        return result


def test_chat_whose_llm_slides_the_store_rejects_is_400_and_saves_nothing(tmp_path):
    c, store, _ = _make(tmp_path, llm=_UnencodableSlidesLlm())
    rid = _draft(c)["rfp_id"]
    before = store.get_rfp(rid)
    _assert_detail(c.post(f"/rfps/{rid}/chat", json={"instruction": "rename slide 1 to X"}), 400)
    assert store.get_rfp(rid) == before
    assert c.get(f"/rfps/{rid}").status_code == 200


class _FreezingStore(InMemoryStore):
    """Someone sends the RFP for review (or approves it) just before a slide edit lands."""

    freeze_to = None

    def update_slide(self, rfp_id, position, title=None, body=None):
        if self.freeze_to == "in_review":
            self.submit_for_review(rfp_id, "Sue")
        elif self.freeze_to == "final":
            self.finalize_rfp(rfp_id, "Fay")
        return super().update_slide(rfp_id, position, title=title, body=body)


@pytest.mark.parametrize("freeze_to,detail", [("in_review", IN_REVIEW), ("final", FINAL)])
def test_a_slide_edit_racing_a_review_or_finalize_gets_the_clear_message(tmp_path, freeze_to, detail):
    store = _FreezingStore(clock=_clock())
    seed_store(store)
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path)), raise_server_exceptions=False)
    rid = _draft(c)["rfp_id"]
    store.freeze_to = freeze_to
    r = c.patch(f"/rfps/{rid}/slides/1", json={"title": "Late edit"})
    _assert_detail(r, 400)
    assert detail in r.json()["detail"]
    assert store.get_rfp(rid).slides[0].title != "Late edit"


def _asgi_post(app, headers, messages):
    """Drive the ASGI app directly, so the body really arrives in several messages."""
    sent, pending = [], list(messages)

    async def receive():
        assert pending, "the app read past the end of the body"
        return pending.pop(0)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": "/requirements/summarize", "raw_path": b"/requirements/summarize",
             "query_string": b"", "root_path": "", "headers": headers, "client": ("test", 1),
             "server": ("test", 80)}
    asyncio.run(app(scope, receive, send))
    return sent, pending


def test_a_declared_oversize_body_is_413_without_reading_it(tmp_path):
    app = create_app(store=InMemoryStore(), upload_dir=str(tmp_path), max_json_bytes=1000)
    sent, _ = _asgi_post(app, [(b"content-type", b"application/json"), (b"content-length", b"1000000000")], [])
    assert sent[0]["status"] == 413


def test_a_streamed_body_is_counted_across_messages_and_stopped_at_the_cap(tmp_path):
    app = create_app(store=InMemoryStore(), upload_dir=str(tmp_path), max_json_bytes=1000)
    chunks = [{"type": "http.request", "body": b" " * 400, "more_body": True} for _ in range(5)]
    chunks.append({"type": "http.request", "body": b"{}", "more_body": False})
    sent, pending = _asgi_post(app, [(b"content-type", b"application/json")], chunks)
    assert sent[0]["status"] == 413
    assert len(pending) == 3  # stopped reading at the third message (1200 bytes > 1000)
    small = [{"type": "http.request", "body": b'{"filename": "a.pdf", ', "more_body": True},
             {"type": "http.request", "body": b'"kind": "pdf"}', "more_body": False}]
    sent, _ = _asgi_post(app, [(b"content-type", b"application/json")], small)
    assert sent[0]["status"] == 200
