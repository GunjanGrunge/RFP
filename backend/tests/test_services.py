import re

import pytest

from backend.llm.mock import NO_SOURCE_NOTE, MockLlmClient
from backend.models import NormalizedDoc, Rfp, RfpSlide, Section, Template
from backend.samples.rfps import SAMPLE_RFPS
from backend.samples.seed import seed_store
from backend.samples.templates import SAMPLE_TEMPLATES
from backend.services.drafting import DraftingService
from backend.services.retrieval import (TemplateSuggestion, find_similar,
                                        index_rfps, rank_templates)
from backend.store import InMemoryStore
from backend.vector.hash_embedder import HashEmbedder
from backend.vector.memory_store import MemoryVectorStore

SEEDED_IDS = {r.rfp_id for r in SAMPLE_RFPS}
CITE = re.compile(r"Based on past RFP (\S+):")


@pytest.fixture
def env():
    store, emb, vs, llm = InMemoryStore(), HashEmbedder(), MemoryVectorStore(), MockLlmClient()
    seed_store(store)
    n = index_rfps(store, emb, vs)
    return store, emb, vs, llm, n


@pytest.fixture
def svc(env):
    store, emb, vs, llm, _ = env
    return DraftingService(store, llm, emb, vs, top_k=8)


DOC = NormalizedDoc("req.pptx", "pptx", [
    Section("Need", "We need a cloud migration of our data centre workloads. Security matters.", "slide 1")])


def test_index_counts_only_final_rfps_slides(env):
    store, emb, vs, llm, n = env
    assert n == sum(len(r.slides) for r in SAMPLE_RFPS) == vs.count()
    # a draft RFP is not indexed
    store.save_rfp(Rfp("", "d", "uc", "draft", "me", slides=[RfpSlide(1, "T", "unique draft text")]))
    assert index_rfps(store, emb, vs) == n


def test_find_similar_returns_real_rfp_ids(env):
    store, emb, vs, llm, _ = env
    hits = find_similar("cloud migration plan", emb, vs, top_k=4)
    assert 0 < len(hits) <= 4
    assert all(h.rfp_id in SEEDED_IDS for h in hits)
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_rank_templates_best_first_and_deterministic(env):
    store, emb, vs, llm, _ = env
    passages = find_similar("cloud migration plan", emb, vs, top_k=6)
    a, b = rank_templates(store, passages), rank_templates(store, passages)
    assert a == b and a
    assert all(isinstance(s, TemplateSuggestion) for s in a)
    assert [s.score for s in a] == sorted((s.score for s in a), reverse=True)
    for s in a:
        assert set(s.rfp_ids) <= SEEDED_IDS
        assert store.get_rfp(s.rfp_ids[0]).template_id == s.template_id


def test_rank_templates_skips_unapproved_versions(env):
    store, emb, vs, llm, _ = env
    # a draft AI edit of an approved template must not hide or replace it
    base = SAMPLE_TEMPLATES[0]
    store.new_template_version(base.template_id, name="edited")  # library inherits approved
    ai = llm.propose_template(llm.summarize_requirements(DOC))
    store.save_template(ai)
    sug = rank_templates(store, find_similar("cloud migration", emb, vs, top_k=20))
    assert ai.template_id not in {s.template_id for s in sug}


def test_summarize(svc):
    s = svc.summarize(DOC)
    assert s.use_case == "Cloud migration" or "ecurity" in s.use_case


def test_suggest_templates_never_picks(svc, env):
    store, *_ = env
    summary = svc.summarize(DOC)
    before = store.list_templates(latest_only=False)
    c = svc.suggest_templates(summary)
    assert c.existing and all(isinstance(s, TemplateSuggestion) for s in c.existing)
    assert {s.template_id for s in c.existing} == {t.template_id for t in SAMPLE_TEMPLATES}
    assert c.ai_proposed.source == "ai" and c.ai_proposed.status == "draft"
    assert c.upload_prompt
    # nothing saved, nothing drafted, no choice made
    assert store.list_templates(latest_only=False) == before
    assert store.list_rfps("draft") == []
    assert not hasattr(c, "chosen") and not hasattr(c, "selected")


def test_suggest_templates_offers_approved_even_if_newer_ai_edit_exists(svc, env):
    store, *_ = env
    t = SAMPLE_TEMPLATES[1]
    # an unapproved (draft) template must not be offered
    up = store.save_template(Template("", 1, "Uploaded", "upload", "draft", t.structure))
    c = svc.suggest_templates(svc.summarize(DOC))
    assert up.template_id not in {s.template_id for s in c.existing}


def test_start_draft_on_existing_template_cites_real_sources(svc, env):
    store, emb, vs, llm, _ = env
    summary = svc.summarize(DOC)
    tmpl = SAMPLE_TEMPLATES[1]  # 5 sections
    rfp = svc.start_draft(summary, tmpl, "alice")
    assert rfp.status == "draft" and rfp.created_by == "alice"
    assert (rfp.template_id, rfp.template_version) == (tmpl.template_id, tmpl.version)
    assert store.get_rfp(rfp.rfp_id).slides == rfp.slides
    assert [s.position for s in rfp.slides] == list(range(1, 6))
    passages = [c for c in llm.calls if c[0] == "draft_slides"][-1][1][2]
    sections = {s["title"].strip().lower() for s in tmpl.structure["sections"]}
    assert len(passages) > len(tmpl.structure["sections"])        # more passages than sections
    assert any(p.slide_title.strip().lower() not in sections for p in passages)  # unmatched title
    cited = 0
    for s in rfp.slides:  # invariant 3: every slide cites a real rfp_id or is labelled model-generated
        m = CITE.search(s.notes)
        if m:
            cited += 1
            assert m[1] in SEEDED_IDS
        else:
            assert s.notes == NO_SOURCE_NOTE
    assert cited >= 1


def test_start_draft_on_ai_proposal_saves_as_draft_and_cannot_finalize(svc, env):
    store, *_ = env
    summary = svc.summarize(DOC)
    ai = svc.suggest_templates(summary).ai_proposed
    rfp = svc.start_draft(summary, ai, "alice")
    saved = store.template_for_rfp(rfp.rfp_id)
    assert saved.source == "ai" and saved.status == "draft"
    with pytest.raises(ValueError):
        svc.finalize(rfp.rfp_id, "alice")
    assert store.get_rfp(rfp.rfp_id).status == "draft"
    store.approve_template(ai.template_id, ai.version, "bob")
    assert svc.finalize(rfp.rfp_id, "alice").status == "final"


def test_chat_edits_stored_draft_and_refuses_final(svc, env):
    store, *_ = env
    rfp = svc.start_draft(svc.summarize(DOC), SAMPLE_TEMPLATES[1], "alice")
    res = svc.chat(rfp.rfp_id, "rename slide 1 to Overview")
    assert res.slides[0].title == "Overview"
    assert store.get_rfp(rfp.rfp_id).slides[0].title == "Overview"
    assert store.get_rfp(rfp.rfp_id).status == "draft"
    svc.finalize(rfp.rfp_id, "alice")
    with pytest.raises(ValueError):
        svc.chat(rfp.rfp_id, "remove slide 1")
    assert store.get_rfp(rfp.rfp_id).slides[0].title == "Overview"


def test_finalize_requires_named_human(svc, env):
    rfp = svc.start_draft(svc.summarize(DOC), SAMPLE_TEMPLATES[1], "alice")
    for who in ("", "   "):
        with pytest.raises(ValueError):
            svc.finalize(rfp.rfp_id, who)
    assert svc.finalize(rfp.rfp_id, "alice").status == "final"


def test_only_finalize_makes_final(svc, env):
    store, *_ = env
    n_final = len(store.list_rfps("final"))
    summary = svc.summarize(DOC)
    r = svc.start_draft(summary, SAMPLE_TEMPLATES[0], "alice")
    svc.chat(r.rfp_id, "add a slide about Risks")
    svc.suggest_templates(summary)
    assert len(store.list_rfps("final")) == n_final
    svc.finalize(r.rfp_id, "alice")
    assert len(store.list_rfps("final")) == n_final + 1


# --- M4 review fixes ---------------------------------------------------------

from backend.llm.base import RetrievedPassage  # noqa: E402


def _approved_ai_with_draft_edit(store, llm):
    """AI template v1 approved by a human, plus a newer unapproved v2 edit."""
    ai = store.save_template(llm.propose_template(llm.summarize_requirements(DOC)))
    store.approve_template(ai.template_id, 1, "bob")
    v2 = store.new_template_version(ai.template_id, name="AI edited")
    assert v2.status == "draft"
    return ai, v2


def _rfp_on(store, template_id, version, title="x"):
    return store.save_rfp(Rfp("", title, "uc", "draft", "me", template_id, version,
                              [RfpSlide(1, "T", "b")]))


def test_start_draft_rejects_unsaved_approved_upload_template(svc, env):
    store, *_ = env
    sneaky = Template("zzz", 1, "Sneaky", "upload", "approved", SAMPLE_TEMPLATES[1].structure)
    before = store.list_templates(latest_only=False)
    with pytest.raises(ValueError, match="store"):
        svc.start_draft(svc.summarize(DOC), sneaky, "mallory")
    assert store.list_templates(latest_only=False) == before
    assert store.list_rfps("draft") == []


@pytest.mark.parametrize("source", ["library", "upload"])
@pytest.mark.parametrize("status", ["draft", "approved"])
def test_start_draft_rejects_any_unsaved_non_ai_template(svc, env, source, status):
    store, *_ = env
    t = Template("", 1, "N", source, status, SAMPLE_TEMPLATES[1].structure)
    with pytest.raises(ValueError):
        svc.start_draft(svc.summarize(DOC), t, "mallory")
    assert store.list_rfps() == store.list_rfps("final")  # no draft was created


def test_start_draft_unsaved_ai_template_cannot_be_finalized_without_approval(svc, env):
    store, *_ = env
    ai = svc.suggest_templates(svc.summarize(DOC)).ai_proposed
    ai.status = "approved"  # caller tries to smuggle approval
    rfp = svc.start_draft(svc.summarize(DOC), ai, "mallory")
    assert store.template_for_rfp(rfp.rfp_id).status == "draft"
    with pytest.raises(ValueError):
        svc.finalize(rfp.rfp_id, "bob")


def test_start_draft_uses_stored_copy_not_callers_modified_copy(svc, env):
    store, emb, vs, llm, _ = env
    stored = SAMPLE_TEMPLATES[1]
    tampered = Template(stored.template_id, stored.version, "Tampered", stored.source,
                        stored.status, {"sections": [{"title": "Only", "prompt": "p"}]})
    rfp = svc.start_draft(svc.summarize(DOC), tampered, "alice")
    used = [c for c in llm.calls if c[0] == "draft_slides"][-1][1][1]
    assert used.structure == stored.structure and used.name == stored.name
    assert len(rfp.slides) == len(stored.structure["sections"])
    assert len(store.list_templates(latest_only=False)) == len(SAMPLE_TEMPLATES)


def test_start_draft_known_draft_template_ignores_callers_approved_status(svc, env):
    store, *_ = env
    up = store.save_template(Template("", 1, "Up", "upload", "draft", SAMPLE_TEMPLATES[1].structure))
    forged = Template(up.template_id, 1, "Up", "upload", "approved", up.structure)
    rfp = svc.start_draft(svc.summarize(DOC), forged, "mallory")
    assert store.template_for_rfp(rfp.rfp_id).status == "draft"
    with pytest.raises(ValueError):
        svc.finalize(rfp.rfp_id, "bob")


def test_rank_offers_approved_version_not_newer_unapproved_edit(env):
    store, emb, vs, llm, _ = env
    ai, v2 = _approved_ai_with_draft_edit(store, llm)
    r1 = _rfp_on(store, ai.template_id, 1)
    r2 = _rfp_on(store, ai.template_id, 2)
    ps = [RetrievedPassage(r1.rfp_id, "T", "b", 0.5), RetrievedPassage(r2.rfp_id, "T", "b", 0.9)]
    out = rank_templates(store, ps)
    assert [(s.template_id, s.version) for s in out] == [(ai.template_id, 1)]
    assert out[0].rfp_ids == [r1.rfp_id]


def test_suggest_offers_approved_version_not_newer_unapproved_edit(svc, env):
    store, emb, vs, llm, _ = env
    ai, v2 = _approved_ai_with_draft_edit(store, llm)
    offered = {(s.template_id, s.version) for s in svc.suggest_templates(svc.summarize(DOC)).existing}
    assert (ai.template_id, 1) in offered
    assert (ai.template_id, 2) not in offered


def test_rank_excludes_unapproved_template_even_with_passages(env):
    store, *_ = env
    up = store.save_template(Template("", 1, "Up", "upload", "draft", {"sections": []}))
    r = _rfp_on(store, up.template_id, 1)
    assert rank_templates(store, [RetrievedPassage(r.rfp_id, "T", "b", 0.99)]) == []


def test_rank_sums_passage_scores_per_template(env):
    store, *_ = env
    t = SAMPLE_TEMPLATES[0]
    a, b = _rfp_on(store, t.template_id, t.version), _rfp_on(store, t.template_id, t.version)
    out = rank_templates(store, [RetrievedPassage(a.rfp_id, "T", "b", 0.5),
                                 RetrievedPassage(b.rfp_id, "T", "b", 0.25),
                                 RetrievedPassage(a.rfp_id, "U", "b", 0.125)])
    assert len(out) == 1 and out[0].score == pytest.approx(0.875)
    assert out[0].rfp_ids == sorted([a.rfp_id, b.rfp_id])


def test_rank_skips_stale_index_entries(env):
    store, *_ = env
    t = SAMPLE_TEMPLATES[0]
    r = _rfp_on(store, t.template_id, t.version)
    ps = [RetrievedPassage("no-such-rfp", "T", "b", 0.9), RetrievedPassage(r.rfp_id, "T", "b", 0.4)]
    out = rank_templates(store, ps)
    assert [(s.template_id, s.score) for s in out] == [(t.template_id, pytest.approx(0.4))]
    assert rank_templates(store, [ps[0]]) == []


def test_index_metadata_has_template_provenance(env):
    store, emb, vs, llm, _ = env
    by_rfp = {r.rfp_id: r for r in SAMPLE_RFPS}
    hits = vs.query(emb.embed(["cloud migration plan"])[0], top_k=50)
    assert hits
    for h in hits:
        r = by_rfp[h.metadata["rfp_id"]]
        assert h.metadata["template_id"] == r.template_id
        assert h.metadata["template_version"] == r.template_version
        assert h.id.startswith(f"{r.rfp_id}:")


def test_failed_llm_draft_on_ai_proposal_leaves_no_orphan_template(svc, env):
    """Drafting happens before the AI template is saved, so an LLM failure saves nothing."""
    store, *_ = env
    summary = svc.summarize(DOC)
    ai = svc.suggest_templates(summary).ai_proposed

    def boom(*a, **k):
        raise RuntimeError("llm down")
    svc.llm.draft_slides = boom
    before = len(store.list_templates(latest_only=False))
    with pytest.raises(RuntimeError):
        svc.start_draft(summary, ai, "alice")
    assert len(store.list_templates(latest_only=False)) == before
