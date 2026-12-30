"""HTTP drafting API (sdd/briefs3/_shared-contract.md): summarize, suggest, template
get/approve, draft, get rfp, chat. Only POST /rfps/{id}/finalize may finalize."""
import copy
import dataclasses
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.llm.mock import MockLlmClient
from backend.models import Template
from backend.samples.seed import seed_store
from backend.samples.templates import SAMPLE_TEMPLATES
from backend.services.drafting import DraftingService
from backend.services.retrieval import index_rfps
from backend.store import InMemoryStore
from backend.vector import HashEmbedder, MemoryVectorStore

STANDARD = SAMPLE_TEMPLATES[0]  # library, approved, 7 sections

DOC = {
    "filename": "security-tender.pdf",
    "kind": "pdf",
    "sections": [
        {"title": "Scope", "text": "We need a security operations service. Monitor endpoints.",
         "source_ref": "page 1"},
    ],
}

SUMMARY = {
    "title": "Security tooling and compliance: security-tender",
    "use_case": "Security tooling and compliance",
    "scope": ["Monitor endpoints"],
    "constraints": ["Budget to be confirmed"],
    "evaluation": ["Price"],
}


@pytest.fixture
def env(tmp_path):
    store = InMemoryStore()
    seed_store(store)
    app = create_app(store=store, upload_dir=str(tmp_path / "up"))
    return TestClient(app), store


def _snapshot(store):
    return (copy.deepcopy(store.list_templates(latest_only=False)),
            copy.deepcopy(store.list_rfps()))


def _assert_detail(r, status):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"detail"} and isinstance(body["detail"], str) and body["detail"]


def _draft_body(template_id, version, created_by="ann", ai_proposal=None):
    body = {"summary": SUMMARY, "template_id": template_id, "version": version,
            "created_by": created_by}
    if ai_proposal is not None:
        body["ai_proposal"] = ai_proposal
    return body


def _ai_proposal(c):
    r = c.post("/templates/suggest", json=SUMMARY)
    assert r.status_code == 200
    return r.json()["ai_proposed"]


# --- summarize ----------------------------------------------------------

def test_summarize_returns_requirements_summary(env):
    c, _ = env
    r = c.post("/requirements/summarize", json=DOC)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"title", "use_case", "scope", "constraints", "evaluation"}
    assert body["use_case"] == "Security tooling and compliance"
    assert body["title"] == "Security tooling and compliance: security-tender"


def test_summarize_validation_error_is_422_list(env):
    c, _ = env
    r = c.post("/requirements/summarize", json={"filename": "x.pdf"})
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], list)


# --- suggest ------------------------------------------------------------

def test_suggest_offers_choices_and_saves_nothing(env):
    c, store = env
    before = _snapshot(store)
    r = c.post("/templates/suggest", json=SUMMARY)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"existing", "ai_proposed", "upload_prompt"}
    # Index was built at app creation: ranked suggestions cite past rfp_ids.
    assert body["existing"] and any(s["rfp_ids"] for s in body["existing"])
    assert {"template_id", "version", "name", "score", "rfp_ids"} == set(body["existing"][0])
    ai = body["ai_proposed"]
    assert ai["source"] == "ai" and ai["status"] == "draft"
    assert body["upload_prompt"]
    assert _snapshot(store) == before
    # The proposal is not in the store.
    _assert_detail(c.get(f"/templates/{ai['template_id']}/{ai['version']}"), 404)


# --- get / approve template ----------------------------------------------

_AUDIT = ("created_at", "approved_by", "approved_at")  # assigned by the store, not the sample


def test_get_template_by_id_and_version(env):
    c, store = env
    r = c.get(f"/templates/{STANDARD.template_id}/1")
    assert r.status_code == 200
    stored = [t for t in store.list_templates(False) if (t.template_id, t.version) == (STANDARD.template_id, 1)]
    assert r.json() == dataclasses.asdict(stored[0])
    sample = {k: v for k, v in dataclasses.asdict(STANDARD).items() if k not in _AUDIT}
    assert {k: v for k, v in r.json().items() if k not in _AUDIT} == sample
    assert set(r.json()) == set(sample) | set(_AUDIT)
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r.json()["created_at"])


def test_get_template_unknown_is_404(env):
    c, _ = env
    r = c.get(f"/templates/{STANDARD.template_id}/2")
    _assert_detail(r, 404)
    assert STANDARD.template_id in r.json()["detail"]  # not the generic no-route 404
    r = c.get("/templates/nope/1")
    _assert_detail(r, 404)
    assert "nope" in r.json()["detail"]


def test_approve_template_requires_name_and_known_template(env):
    c, store = env
    t = store.save_template(Template("", 1, "AI", "ai", "draft", {"sections": []}))
    for name in ("", "   "):
        _assert_detail(c.post(f"/templates/{t.template_id}/1/approve",
                              json={"approved_by": name}), 400)
    stored = [x for x in store.list_templates(False) if x.template_id == t.template_id]
    assert stored[0].status == "draft"
    _assert_detail(c.post("/templates/nope/1/approve", json={"approved_by": "bob"}), 404)
    r = c.post(f"/templates/{t.template_id}/1/approve", json={"approved_by": "bob"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    stored = [x for x in store.list_templates(False) if x.template_id == t.template_id]
    assert stored[0].status == "approved"


# --- draft --------------------------------------------------------------

def test_draft_on_existing_template_records_provenance_and_stays_draft(env):
    c, store = env
    r = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1))
    assert r.status_code == 200, r.text
    rfp = r.json()
    assert rfp["status"] == "draft"
    assert rfp["created_by"] == "ann"
    assert rfp["template_id"] == STANDARD.template_id and rfp["template_version"] == 1
    assert [s["title"] for s in rfp["slides"]] == [s["title"] for s in STANDARD.structure["sections"]]
    assert store.get_rfp(rfp["rfp_id"]).status == "draft"


def test_draft_ignores_callers_copy_of_existing_template(env):
    c, store = env
    before = copy.deepcopy(store.list_templates(latest_only=False))
    forged = dataclasses.asdict(STANDARD)
    forged.update(source="ai", status="approved", name="Forged",
                  structure={"sections": [{"title": "Injected", "prompt": "x"}]})
    r = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1, ai_proposal=forged))
    assert r.status_code == 200, r.text
    titles = [s["title"] for s in r.json()["slides"]]
    assert "Injected" not in titles
    assert titles == [s["title"] for s in STANDARD.structure["sections"]]
    assert store.list_templates(latest_only=False) == before


def test_draft_forged_copy_of_stored_draft_ai_template_stays_unapproved(env):
    c, store = env
    t = store.save_template(Template("", 1, "AI", "ai", "draft",
                                     {"sections": [{"title": "One", "prompt": "p"}]}))
    forged = dataclasses.asdict(t)
    forged["status"] = "approved"
    r = c.post("/rfps/draft", json=_draft_body(t.template_id, 1, ai_proposal=forged))
    assert r.status_code == 200, r.text
    rfp_id = r.json()["rfp_id"]
    assert [x for x in store.list_templates(False) if x.template_id == t.template_id][0].status == "draft"
    _assert_detail(c.post(f"/rfps/{rfp_id}/finalize", json={"finalized_by": "bob"}), 400)
    assert store.get_rfp(rfp_id).status == "draft"


def test_ai_proposal_draft_needs_named_approval_before_finalize(env):
    c, store = env
    ai = _ai_proposal(c)
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], ai["version"], ai_proposal=ai))
    assert r.status_code == 200, r.text
    rfp = r.json()
    assert rfp["status"] == "draft"
    assert rfp["template_id"] == ai["template_id"] and rfp["template_version"] == ai["version"]
    saved = c.get(f"/templates/{ai['template_id']}/{ai['version']}").json()
    assert saved["status"] == "draft" and saved["source"] == "ai"

    _assert_detail(c.post(f"/rfps/{rfp['rfp_id']}/finalize", json={"finalized_by": "bob"}), 400)
    _assert_detail(c.post(f"/templates/{ai['template_id']}/{ai['version']}/approve",
                          json={"approved_by": " "}), 400)
    _assert_detail(c.post(f"/rfps/{rfp['rfp_id']}/finalize", json={"finalized_by": "bob"}), 400)
    assert store.get_rfp(rfp["rfp_id"]).status == "draft"

    r = c.post(f"/templates/{ai['template_id']}/{ai['version']}/approve", json={"approved_by": "bob"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert store.get_rfp(rfp["rfp_id"]).status == "draft"  # approval does not finalize
    r = c.post(f"/rfps/{rfp['rfp_id']}/finalize", json={"finalized_by": "bob"})
    assert r.status_code == 200 and r.json()["status"] == "final"


def test_forged_approved_ai_proposal_is_saved_as_draft(env):
    c, store = env
    ai = _ai_proposal(c)
    ai["status"] = "approved"
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], ai["version"], ai_proposal=ai))
    assert r.status_code == 200, r.text
    rfp_id = r.json()["rfp_id"]
    saved = [t for t in store.list_templates(False) if t.template_id == ai["template_id"]]
    assert saved[0].status == "draft"
    _assert_detail(c.post(f"/rfps/{rfp_id}/finalize", json={"finalized_by": "bob"}), 400)
    assert store.get_rfp(rfp_id).status == "draft"


def test_ai_proposal_layout_file_ref_from_caller_is_dropped(env):
    c, store = env
    ai = _ai_proposal(c)
    ai["layout_file_ref"] = "/etc/passwd"
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], ai["version"], ai_proposal=ai))
    assert r.status_code == 200, r.text
    saved = [t for t in store.list_templates(False) if t.template_id == ai["template_id"]]
    assert saved[0].layout_file_ref is None


@pytest.mark.parametrize("source", ["library", "upload", "junk"])
def test_unsaved_non_ai_template_is_rejected(env, source):
    c, store = env
    before = _snapshot(store)
    t = {"template_id": "zzz", "version": 1, "name": "Sneaky", "source": source,
         "status": "approved", "structure": {"sections": [{"title": "A", "prompt": "p"}]},
         "layout_file_ref": None}
    _assert_detail(c.post("/rfps/draft", json=_draft_body("zzz", 1, ai_proposal=t)), 400)
    assert _snapshot(store) == before


def test_ai_proposal_must_match_requested_template(env):
    c, store = env
    before = _snapshot(store)
    ai = _ai_proposal(c)
    _assert_detail(c.post("/rfps/draft", json=_draft_body("other-id", 1, ai_proposal=ai)), 400)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(ai["template_id"], 2, ai_proposal=ai)), 400)
    assert _snapshot(store) == before


def test_ai_proposal_with_bad_structure_is_422(env):
    c, store = env
    before = _snapshot(store)
    ai = _ai_proposal(c)
    ai["structure"] = {}
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], ai["version"], ai_proposal=ai))
    assert r.status_code == 422
    assert _snapshot(store) == before


def test_unknown_template_without_ai_proposal_is_404(env):
    c, store = env
    before = _snapshot(store)
    r = c.post("/rfps/draft", json=_draft_body("nope", 1))
    _assert_detail(r, 404)
    assert "nope" in r.json()["detail"]  # not the generic no-route 404
    assert _snapshot(store) == before


@pytest.mark.parametrize("name", ["", "   "])
def test_draft_blank_created_by_is_400_and_saves_nothing(env, name):
    c, store = env
    before = _snapshot(store)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1, created_by=name)), 400)
    ai = _ai_proposal(c)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(ai["template_id"], 1, created_by=name,
                                                          ai_proposal=ai)), 400)
    assert _snapshot(store) == before


def _draft_on_proposal(c, summary, ai):
    return c.post("/rfps/draft", json=dict(_draft_body(ai["template_id"], 1, ai_proposal=ai),
                                           summary=summary))


def test_suggest_never_proposes_a_template_draft_would_reject(env):
    """The mock names the proposal after use_case; a valid long use_case must still draft."""
    c, store = env
    before = _snapshot(store)
    summary = _summary(use_case="u" * 5000)
    r = c.post("/templates/suggest", json=summary)
    assert r.status_code == 200
    ai = r.json()["ai_proposed"]
    assert len(ai["name"]) == 200 and ai["name"].endswith("\u2026")
    assert all(len(x["prompt"]) <= 5000 for x in ai["structure"]["sections"])
    assert _snapshot(store) == before  # clamping still saves nothing
    r = _draft_on_proposal(c, summary, ai)
    assert r.status_code == 200, r.text
    assert c.get(f"/templates/{ai['template_id']}/1").json()["name"] == ai["name"]


class _SprawlingLlm(MockLlmClient):
    """An LLM whose template proposal exceeds every ai_proposal limit."""

    def propose_template(self, summary):
        t = super().propose_template(summary)
        t.name = "N" * 900
        t.structure = {"sections": [{"title": "T" * 300, "prompt": "P" * 9000} for _ in range(60)]}
        return t


def test_suggest_clamps_an_oversized_ai_proposal_to_draft_limits(tmp_path):
    store = InMemoryStore()
    seed_store(store)
    service = DraftingService(store, _SprawlingLlm(), HashEmbedder(), MemoryVectorStore())
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path), service=service))
    ai = c.post("/templates/suggest", json=SUMMARY).json()["ai_proposed"]
    sections = ai["structure"]["sections"]
    assert ai["name"] == "N" * 199 + "\u2026"
    assert len(sections) == 50 and all(x["title"] == "T" * 199 + "\u2026" for x in sections)
    total = len(ai["name"]) + sum(len(x["title"]) + len(x["prompt"]) for x in sections)
    assert 45_000 < total <= 50_000  # shrunk to fit the total, not emptied
    assert all(x["prompt"].startswith("PPP") and x["prompt"].endswith("\u2026") for x in sections)
    assert _draft_on_proposal(c, SUMMARY, ai).status_code == 200


class _ShapelessLlm(MockLlmClient):
    """An LLM whose proposal sections lack titles or prompts, or are not even objects."""

    def propose_template(self, summary):
        t = super().propose_template(summary)
        t.structure = {"sections": [{"title": "Only title"}, {"prompt": "Only prompt"}, {}, "junk", None,
                                    {"title": None, "prompt": 7}, {"title": "T" * 300},
                                    {"title": "Bad\ud800title", "prompt": "bad\udfffprompt"}]}
        t.name = "Name\udc00"
        return t


def _app_with(llm, tmp_path):
    store = InMemoryStore()
    seed_store(store)
    service = DraftingService(store, llm, HashEmbedder(), MemoryVectorStore())
    return TestClient(create_app(store=store, upload_dir=str(tmp_path), service=service),
                      raise_server_exceptions=False), store


def test_suggest_tolerates_sections_without_title_or_prompt(tmp_path):
    c, store = _app_with(_ShapelessLlm(), tmp_path)
    r = c.post("/templates/suggest", json=SUMMARY)
    assert r.status_code == 200, r.text
    ai = r.json()["ai_proposed"]
    assert ai["structure"]["sections"] == [
        {"title": "Only title", "prompt": ""}, {"title": "Section 2", "prompt": "Only prompt"},
        {"title": "Section 3", "prompt": ""}, {"title": "Section 4", "prompt": ""},
        {"title": "Section 5", "prompt": ""}, {"title": "Section 6", "prompt": ""},
        {"title": "T" * 199 + "\u2026", "prompt": ""}, {"title": "Bad?title", "prompt": "bad?prompt"}]
    assert ai["name"] == "Name?"
    r = _draft_on_proposal(c, SUMMARY, ai)
    assert r.status_code == 200, r.text
    assert [s["title"] for s in r.json()["slides"]] == [s["title"] for s in ai["structure"]["sections"]]


class _MisshapenLlm(MockLlmClient):
    """An LLM whose proposal has the wrong identity, lineage and approval fields."""

    def __init__(self, template_id="MY-TEMPLATE"):
        super().__init__()
        self.template_id = template_id

    def propose_template(self, summary):
        return Template(self.template_id, 2, None, "AI", "approved", None, "/etc/passwd",
                        created_at="2020-01-01T00:00:00Z", approved_by="llm", approved_at="2020-01-01T00:00:00Z")


@pytest.mark.parametrize("template_id", ["MY-TEMPLATE", STANDARD.template_id, None])
def test_suggest_never_proposes_an_identity_draft_would_reject_or_reuse(tmp_path, template_id):
    c, store = _app_with(_MisshapenLlm(template_id), tmp_path)
    before = _snapshot(store)
    r = c.post("/templates/suggest", json=SUMMARY)
    assert r.status_code == 200, r.text
    ai = r.json()["ai_proposed"]
    assert str(uuid.UUID(ai["template_id"])) == ai["template_id"] != template_id
    assert (ai["version"], ai["source"], ai["status"], ai["layout_file_ref"]) == (1, "ai", "draft", None)
    assert (ai["created_at"], ai["approved_by"], ai["approved_at"]) == ("", None, None)
    assert ai["name"] == "AI proposal" and ai["structure"] == {"sections": []}
    assert _snapshot(store) == before
    r = _draft_on_proposal(c, SUMMARY, ai)
    assert r.status_code == 200, r.text
    saved = c.get(f"/templates/{ai['template_id']}/1").json()
    assert (saved["source"], saved["status"], saved["layout_file_ref"]) == ("ai", "draft", None)
    assert c.get(f"/templates/{STANDARD.template_id}/1").json()["name"] == STANDARD.name


# --- ai_proposal identity: no new versions, server-shaped ids ---------------

def _drafted_ai_template(c, approve, template_id=None):
    ai = _ai_proposal(c)
    if template_id is not None:
        ai["template_id"] = template_id
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], 1, ai_proposal=ai))
    assert r.status_code == 200, r.text
    if approve:
        r = c.post(f"/templates/{ai['template_id']}/1/approve", json={"approved_by": "bob"})
        assert r.status_code == 200
    return ai


@pytest.mark.parametrize("approve", [True, False])
@pytest.mark.parametrize("version", [2, 3])
def test_ai_proposal_cannot_add_a_version_to_an_existing_template(env, approve, version):
    c, store = env
    ai = _drafted_ai_template(c, approve)
    before = _snapshot(store)
    hijack = dict(ai, version=version, name="HIJACK",
                  structure={"sections": [{"title": "Injected", "prompt": "x"}]})
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], version, ai_proposal=hijack))
    _assert_detail(r, 400)
    assert "already exists" in r.json()["detail"]
    assert _snapshot(store) == before
    listed = [t for t in c.get("/templates").json() if t["template_id"] == ai["template_id"]]
    assert [(t["version"], t["name"], t["status"]) for t in listed] == \
        [(1, ai["name"], "approved" if approve else "draft")]


def test_ai_proposal_cannot_add_a_version_to_a_library_template(env):
    c, store = env
    before = _snapshot(store)
    hijack = dict(dataclasses.asdict(STANDARD), version=2, source="ai", status="draft", name="HIJACK")
    r = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 2, ai_proposal=hijack))
    _assert_detail(r, 400)
    assert "already exists" in r.json()["detail"]
    assert _snapshot(store) == before


def test_new_ai_proposal_must_start_at_version_1(env):
    c, store = env
    before = _snapshot(store)
    ai = dict(_ai_proposal(c), version=2)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(ai["template_id"], 2, ai_proposal=ai)), 400)
    assert _snapshot(store) == before


_BAD_NEW_IDS = [
    "x",
    "../../etc/passwd",
    "<script>alert(1)</script>",
    "‮\u0000evil",
    "",
    "1B7E2A91-4C35-4D18-9F6E-A1C2D3E4F501",  # upper-case uuid
    "{1b7e2a91-4c35-4d18-9f6e-a1c2d3e4f501}",
    "urn:uuid:1b7e2a91-4c35-4d18-9f6e-a1c2d3e4f501",
    "1b7e2a914c354d189f6ea1c2d3e4f501",
    " 1b7e2a91-4c35-4d18-9f6e-a1c2d3e4f501",
]


@pytest.mark.parametrize("bad_id", _BAD_NEW_IDS)
def test_new_ai_proposal_id_must_be_a_canonical_lowercase_uuid(env, bad_id):
    c, store = env
    before = _snapshot(store)
    ai = dict(_ai_proposal(c), template_id=bad_id)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(bad_id, 1, ai_proposal=ai)), 400)
    assert _snapshot(store) == before


def test_new_ai_proposal_with_a_huge_id_is_rejected_and_saves_nothing(env):
    c, store = env
    before = _snapshot(store)
    huge = "a" * 5000
    ai = dict(_ai_proposal(c), template_id=huge)
    r = c.post("/rfps/draft", json=_draft_body(huge, 1, ai_proposal=ai))
    assert r.status_code in (400, 422), r.text
    assert "detail" in r.json()
    assert _snapshot(store) == before


def _variants(tid):
    out = [tid.upper(), f" {tid}", f"{tid} ", f"{tid}\n", f"​{tid}", tid.replace("-", ""),
           f"{{{tid}}}", tid[:8].upper() + tid[8:]]
    assert tid not in out  # an id with no a-f letters would make a "variant" the id itself
    return out


@pytest.mark.parametrize("seed", [t.template_id for t in SAMPLE_TEMPLATES])
def test_lookalike_copies_of_library_ids_are_rejected(env, seed):
    c, store = env
    before = _snapshot(store)
    for variant in _variants(seed):
        ai = dict(_ai_proposal(c), template_id=variant)
        r = c.post("/rfps/draft", json=_draft_body(variant, 1, ai_proposal=ai))
        _assert_detail(r, 400)
    assert _snapshot(store) == before


def test_lookalike_copies_of_a_stored_ai_id_are_rejected(env):
    c, store = env
    # Fixed id with letters in every group, so every case variant really differs.
    ai = _drafted_ai_template(c, approve=False, template_id="abcdef12-3abc-4def-8abc-def123456789")
    before = _snapshot(store)
    for variant in _variants(ai["template_id"]):
        r = c.post("/rfps/draft", json=_draft_body(variant, 1, ai_proposal=dict(ai, template_id=variant)))
        _assert_detail(r, 400)
    assert _snapshot(store) == before


def test_any_canonical_uuid_is_accepted_as_a_new_ai_id(env):
    c, store = env
    tid = "00000000-0000-1000-8000-000000000001"  # canonical, not uuid4
    r = c.post("/rfps/draft", json=_draft_body(tid, 1, ai_proposal=dict(_ai_proposal(c), template_id=tid)))
    assert r.status_code == 200, r.text
    assert c.get(f"/templates/{tid}/1").json()["status"] == "draft"


# --- invisible names count as blank ----------------------------------------

_INVISIBLE_NAMES = ["​", "﻿", "‮", "\u0000", "⁠", "­", "ㅤ",
                    "​ ‍\t‌", "᠎", "⠀", "́", " "]


@pytest.mark.parametrize("name", _INVISIBLE_NAMES)
def test_invisible_created_by_is_400_and_saves_nothing(env, name):
    c, store = env
    before = _snapshot(store)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1, created_by=name)), 400)
    ai = _ai_proposal(c)
    _assert_detail(c.post("/rfps/draft", json=_draft_body(ai["template_id"], 1, created_by=name,
                                                          ai_proposal=ai)), 400)
    assert _snapshot(store) == before


@pytest.mark.parametrize("name", _INVISIBLE_NAMES)
def test_invisible_approved_by_is_400_and_template_stays_draft(env, name):
    c, store = env
    ai = _drafted_ai_template(c, approve=False)
    r = c.post(f"/templates/{ai['template_id']}/1/approve", json={"approved_by": name})
    _assert_detail(r, 400)
    assert c.get(f"/templates/{ai['template_id']}/1").json()["status"] == "draft"


@pytest.mark.parametrize("name", ["Zoë", "李雷", "José́", "bob​", "O'Neil-Smith"])
def test_real_names_with_unusual_characters_are_accepted(env, name):
    c, store = env
    r = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1, created_by=name))
    assert r.status_code == 200 and r.json()["created_by"] == name
    ai = _drafted_ai_template(c, approve=False)
    r = c.post(f"/templates/{ai['template_id']}/1/approve", json={"approved_by": name})
    assert r.status_code == 200 and r.json()["status"] == "approved"


# --- created_by is checked with the store's rule before anything is saved -----

@pytest.mark.parametrize("name", ["bo\nb", "bob\n", "\u202ealice", "\u0000bob", "a\u2028b", "\u2066nimda",
                                  "bo\tb"])
def test_rejected_created_by_saves_no_ai_template(env, name):
    """The store rejects these names; the route must check first so no orphaned AI draft is saved."""
    c, store = env
    ai = _ai_proposal(c)
    before = _snapshot(store)
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], 1, created_by=name, ai_proposal=ai))
    _assert_detail(r, 400)
    assert _snapshot(store) == before
    assert len(c.get("/templates").json()) == len(SAMPLE_TEMPLATES)
    _assert_detail(c.get(f"/templates/{ai['template_id']}/1"), 404)


# --- bounded JSON bodies -----------------------------------------------------

def _summary(**changes):
    return dict(SUMMARY, **changes)


def _proposal(c, **changes):
    return dict(_ai_proposal(c), **changes)


def _sections(n, title="T", prompt="p"):
    return [{"title": title, "prompt": prompt} for _ in range(n)]


def _assert_rejected_body(r):
    assert r.status_code in (400, 422), r.text
    assert "detail" in r.json()


_OVERSIZED_SUMMARIES = {
    "title": _summary(title="t" * 1001),
    "use_case": _summary(use_case="u" * 5001),
    "scope_item": _summary(scope=["s" * 5001]),
    "scope_count": _summary(scope=["s"] * 201),
    "constraints_item": _summary(constraints=["s" * 5001]),
    "constraints_count": _summary(constraints=["s"] * 201),
    "evaluation_item": _summary(evaluation=["s" * 5001]),
    "evaluation_count": _summary(evaluation=["s"] * 201),
}


@pytest.mark.parametrize("field", sorted(_OVERSIZED_SUMMARIES))
def test_oversized_summary_is_rejected_by_suggest_and_draft(env, field):
    c, store = env
    before = _snapshot(store)
    r = c.post("/templates/suggest", json=_OVERSIZED_SUMMARIES[field])
    assert r.status_code == 422 and isinstance(r.json()["detail"], list), r.text
    body = dict(_draft_body(STANDARD.template_id, 1), summary=_OVERSIZED_SUMMARIES[field])
    r = c.post("/rfps/draft", json=body)
    assert r.status_code == 422 and isinstance(r.json()["detail"], list), r.text
    assert _snapshot(store) == before


def test_summary_at_the_limits_is_accepted(env):
    c, _ = env
    big = _summary(title="t" * 1000, use_case="u" * 5000, scope=["s" * 5000] * 200,
                   constraints=["c"] * 200, evaluation=["e" * 5000] * 3)
    assert c.post("/templates/suggest", json=big).status_code == 200
    r = c.post("/rfps/draft", json=dict(_draft_body(STANDARD.template_id, 1), summary=big))
    assert r.status_code == 200, r.text


# --- summarize output always fits the downstream routes ---------------------

def _chain(c, doc):
    """summarize -> suggest -> draft (existing template and AI proposal), all 200."""
    r = c.post("/requirements/summarize", json=doc)
    assert r.status_code == 200, r.text
    summary = r.json()
    r = c.post("/templates/suggest", json=summary)
    assert r.status_code == 200, r.text
    ai = r.json()["ai_proposed"]
    r = c.post("/rfps/draft", json=dict(_draft_body(STANDARD.template_id, 1), summary=summary))
    assert r.status_code == 200, r.text
    r = c.post("/rfps/draft", json=dict(_draft_body(ai["template_id"], 1, ai_proposal=ai),
                                        summary=summary))
    assert r.status_code == 200, r.text
    return summary


@pytest.mark.parametrize("length", [80, 170, 250, 255])
def test_long_upload_filename_survives_summarize_suggest_draft(env, length):
    c, _ = env
    filename = "f" * (length - 4) + ".pdf"
    summary = _chain(c, _doc(filename=filename))
    assert filename[:-4] in summary["title"]  # well under the title limit: not truncated


@pytest.mark.parametrize("length", [600, 4000])
def test_long_requirement_sentence_survives_summarize_suggest_draft(env, length):
    c, _ = env
    sentence = ("We need security monitoring " + "x" * length)[:length - 1] + "."
    doc = _doc(sections=[dict(DOC["sections"][0], text=sentence)])
    summary = _chain(c, doc)
    assert sentence in summary["scope"]  # under the item limit: kept whole


def test_huge_requirement_sentence_is_clamped_by_summarize(env):
    c, _ = env
    sentence = "We need security monitoring " + "x" * 20_000 + "."
    doc = _doc(sections=[dict(DOC["sections"][0], text=sentence)])
    summary = _chain(c, doc)
    item = summary["scope"][0]
    assert len(item) == 5000 and item.endswith("\u2026") and item[:-1] == sentence[:4999]


class _VerboseLlm(MockLlmClient):
    """An LLM whose summary exceeds every downstream limit."""

    def summarize_requirements(self, doc):
        s = super().summarize_requirements(doc)
        s.title = "T" * 3000
        s.use_case = "U" * 9000
        s.scope = ["s" * 9000] * 300
        s.constraints = ["c"] * 300
        s.evaluation = ["e" * 10] * 3
        return s


class _UnencodableSummaryLlm(MockLlmClient):
    """An LLM whose summary text holds lone surrogates (e.g. from a JSON \\ud800 escape)."""

    def summarize_requirements(self, doc):
        s = super().summarize_requirements(doc)
        s.title, s.scope = "Title\ud800", ["scope\udfff"]
        return s


def test_summarize_never_returns_text_that_is_not_utf8(tmp_path):
    store = InMemoryStore()
    seed_store(store)
    service = DraftingService(store, _UnencodableSummaryLlm(), HashEmbedder(), MemoryVectorStore())
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path), service=service),
                   raise_server_exceptions=False)
    r = c.post("/requirements/summarize", json=DOC)
    assert r.status_code == 200, r.text
    assert (r.json()["title"], r.json()["scope"]) == ("Title?", ["scope?"])


def test_summarize_clamps_title_use_case_and_lists_to_downstream_limits(tmp_path):
    store = InMemoryStore()
    seed_store(store)
    service = DraftingService(store, _VerboseLlm(), HashEmbedder(), MemoryVectorStore())
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path), service=service))
    summary = _chain(c, DOC)
    assert summary["title"] == "T" * 999 + "\u2026"
    assert summary["use_case"] == "U" * 4999 + "\u2026"
    assert len(summary["scope"]) == 200 and all(x == "s" * 4999 + "\u2026" for x in summary["scope"])
    assert summary["constraints"] == ["c"] * 200
    assert summary["evaluation"] == ["e" * 10] * 3  # within limits: untouched


def _oversized_proposals(c):
    return {
        "name": _proposal(c, name="n" * 201),
        "section_title": _proposal(c, structure={"sections": _sections(1, title="t" * 201)}),
        "prompt": _proposal(c, structure={"sections": _sections(1, prompt="p" * 5001)}),
        "section_count": _proposal(c, structure={"sections": _sections(51)}),
        "total": _proposal(c, structure={"sections": _sections(50, prompt="p" * 1100)}),
        "source": _proposal(c, source="a" * 5000),
        "status": _proposal(c, status="a" * 5000),
        "layout_file_ref": _proposal(c, layout_file_ref="/" * 5000),
    }


@pytest.mark.parametrize("field", ["name", "section_title", "prompt", "section_count", "total",
                                   "source", "status", "layout_file_ref"])
def test_oversized_ai_proposal_is_rejected_and_saves_nothing(env, field):
    c, store = env
    before = _snapshot(store)
    ai = _oversized_proposals(c)[field]
    _assert_rejected_body(c.post("/rfps/draft", json=_draft_body(ai["template_id"], 1, ai_proposal=ai)))
    assert _snapshot(store) == before


def test_ai_proposal_at_the_limits_is_accepted(env):
    c, store = env
    sections = _sections(50, title="t" * 200, prompt="p" * 100)
    sections[0]["prompt"] = "p" * 5000
    ai = _proposal(c, name="n" * 200, structure={"sections": sections})
    r = c.post("/rfps/draft", json=_draft_body(ai["template_id"], 1, ai_proposal=ai))
    assert r.status_code == 200, r.text
    assert len(c.get(f"/templates/{ai['template_id']}/1").json()["structure"]["sections"]) == 50


def test_oversized_names_and_ids_are_rejected(env):
    c, store = env
    before = _snapshot(store)
    _assert_rejected_body(c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1,
                                                                 created_by="a" * 201)))
    _assert_rejected_body(c.post("/rfps/draft", json=_draft_body("a" * 5000, 1)))
    ai = _drafted_ai_template(c, approve=False)
    before = _snapshot(store)
    _assert_rejected_body(c.post(f"/templates/{ai['template_id']}/1/approve",
                                 json={"approved_by": "b" * 201}))
    assert _snapshot(store) == before
    assert c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1,
                                                  created_by="a" * 200)).status_code == 200
    r = c.post(f"/templates/{ai['template_id']}/1/approve", json={"approved_by": "b" * 200})
    assert r.status_code == 200


def test_oversized_chat_instruction_is_rejected_and_draft_unchanged(env):
    c, store = env
    rfp_id = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1)).json()["rfp_id"]
    before = store.get_rfp(rfp_id)
    _assert_rejected_body(c.post(f"/rfps/{rfp_id}/chat",
                                 json={"instruction": "rename slide 1 to " + "x" * 5000}))
    assert store.get_rfp(rfp_id) == before
    r = c.post(f"/rfps/{rfp_id}/chat", json={"instruction": "rename slide 1 to " + "x" * 4982})
    assert r.status_code == 200, r.text


def _doc(**changes):
    return dict(DOC, **changes)


def test_oversized_normalized_doc_is_rejected(env):
    c, _ = env
    sec = DOC["sections"][0]
    for doc in (
        _doc(filename="f" * 252 + ".pdf"),
        _doc(sections=[dict(sec, title="t" * 1001)]),
        _doc(sections=[dict(sec, source_ref="r" * 201)]),
        _doc(sections=[dict(sec, text="x" * 1_000_001)]),
        _doc(sections=[sec] * 10_001),
        _doc(sections=[dict(sec, text="x" * 1_000_000)] * 6),  # total text over 5M chars
    ):
        _assert_rejected_body(c.post("/requirements/summarize", json=doc))


def test_real_upload_sized_doc_is_accepted(env):
    """Parsed pages and docx sections are often far longer than 5000 chars."""
    c, _ = env
    sec = DOC["sections"][0]
    doc = _doc(filename="f" * 251 + ".pdf",
               sections=[dict(sec, title="t" * 1000, text="We need security. " * 5000)] * 20)
    assert c.post("/requirements/summarize", json=doc).status_code == 200


# --- get rfp / chat -----------------------------------------------------

def test_get_rfp(env):
    c, store = env
    rfp = store.list_rfps("final")[0]
    r = c.get(f"/rfps/{rfp.rfp_id}")
    assert r.status_code == 200 and r.json() == dataclasses.asdict(rfp)
    r = c.get("/rfps/nope")
    _assert_detail(r, 404)
    assert "nope" in r.json()["detail"]  # the route's own message, not the generic 404


def test_chat_updates_stored_draft(env):
    c, store = env
    rfp_id = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1)).json()["rfp_id"]
    r = c.post(f"/rfps/{rfp_id}/chat", json={"instruction": "rename slide 1 to Overview"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"slides", "reply", "suggestions", "revision"}
    assert body["slides"][0]["title"] == "Overview"
    got = c.get(f"/rfps/{rfp_id}").json()
    assert got["slides"][0]["title"] == "Overview" and got["status"] == "draft"


def test_chat_on_final_rfp_is_400_and_unknown_is_404(env):
    c, store = env
    final = store.list_rfps("final")[0]
    _assert_detail(c.post(f"/rfps/{final.rfp_id}/chat", json={"instruction": "remove slide 1"}), 400)
    assert store.get_rfp(final.rfp_id) == final
    r = c.post("/rfps/nope/chat", json={"instruction": "remove slide 1"})
    _assert_detail(r, 404)
    assert "nope" in r.json()["detail"]  # the route's own message, not the generic 404


# --- finalize only through /finalize -------------------------------------

def test_no_new_route_finalizes(env):
    """Every new endpoint, on an RFP whose template is approved, leaves it draft."""
    c, store = env
    rfp_id = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1)).json()["rfp_id"]
    calls = [
        lambda: c.post("/requirements/summarize", json=DOC),
        lambda: c.post("/templates/suggest", json=SUMMARY),
        lambda: c.get(f"/templates/{STANDARD.template_id}/1"),
        lambda: c.post(f"/templates/{STANDARD.template_id}/1/approve", json={"approved_by": "bob"}),
        lambda: c.get(f"/rfps/{rfp_id}"),
        lambda: c.post(f"/rfps/{rfp_id}/chat", json={"instruction": "add a slide about Risks"}),
        lambda: c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1)),
    ]
    for call in calls:
        assert call().status_code == 200
        assert store.get_rfp(rfp_id).status == "draft"
    assert all(r.status == "draft" for r in store.list_rfps() if r.created_by == "ann")
    r = c.post(f"/rfps/{rfp_id}/finalize", json={"finalized_by": "bob"})
    assert r.status_code == 200 and r.json()["status"] == "final"


# --- app factory --------------------------------------------------------

def test_create_app_uses_given_service(tmp_path):
    store = InMemoryStore()
    seed_store(store)
    llm, emb, vs = MockLlmClient(), HashEmbedder(), MemoryVectorStore()
    index_rfps(store, emb, vs)
    service = DraftingService(store, llm, emb, vs)
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path), service=service))
    assert c.post("/requirements/summarize", json=DOC).status_code == 200
    assert [name for name, _ in llm.calls] == ["summarize_requirements"]


def test_create_app_with_service_only_uses_its_store(tmp_path):
    store = InMemoryStore()
    seed_store(store)
    service = DraftingService(store, MockLlmClient(), HashEmbedder(), MemoryVectorStore())
    c = TestClient(create_app(upload_dir=str(tmp_path), service=service))
    assert len(c.get("/templates").json()) == len(SAMPLE_TEMPLATES)
    assert c.get(f"/templates/{STANDARD.template_id}/1").status_code == 200


def test_create_app_rejects_service_over_a_different_store(tmp_path):
    service = DraftingService(InMemoryStore(), MockLlmClient(), HashEmbedder(), MemoryVectorStore())
    with pytest.raises(ValueError):
        create_app(store=InMemoryStore(), upload_dir=str(tmp_path), service=service)


def test_create_app_without_arguments_still_works(tmp_path):
    c = TestClient(create_app(upload_dir=str(tmp_path)))
    assert c.get("/templates").json() == []
    body = c.post("/templates/suggest", json=SUMMARY).json()
    assert body["existing"] == [] and body["ai_proposed"]["status"] == "draft"


def test_dev_app_is_seeded_and_indexed():
    from backend.api.dev import create_dev_app
    c = TestClient(create_dev_app())
    assert len(c.get("/templates").json()) == len(SAMPLE_TEMPLATES)
    body = c.post("/templates/suggest", json=SUMMARY).json()
    assert any(s["rfp_ids"] for s in body["existing"])
    # Draft, chat and finalize work end to end on the dev app.
    rfp = c.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1)).json()
    assert rfp["status"] == "draft"
    assert c.post(f"/rfps/{rfp['rfp_id']}/finalize", json={"finalized_by": "bob"}).json()["status"] == "final"


def test_dev_app_instances_do_not_share_state():
    from backend.api.dev import create_dev_app
    a, b = TestClient(create_dev_app()), TestClient(create_dev_app())
    rfp = a.post("/rfps/draft", json=_draft_body(STANDARD.template_id, 1)).json()
    _assert_detail(b.get(f"/rfps/{rfp['rfp_id']}"), 404)
