import uuid

import pytest

from backend.models import Rfp, RfpSlide, Template
from backend.store import InMemoryStore, Store


def make_template(source="library", status="approved", **kw):
    return Template(
        template_id=kw.pop("template_id", ""),
        version=kw.pop("version", 1),
        name=kw.pop("name", "Standard RFP"),
        source=source,
        status=status,
        structure=kw.pop("structure", {"sections": [{"title": "Scope", "guidance": "Describe scope"}]}),
        **kw,
    )


def make_rfp(template=None, **kw):
    return Rfp(
        rfp_id=kw.pop("rfp_id", ""),
        title=kw.pop("title", "Cloud migration"),
        use_case=kw.pop("use_case", "migration"),
        status=kw.pop("status", "draft"),
        created_by=kw.pop("created_by", "alice"),
        template_id=template.template_id if template else None,
        template_version=template.version if template else None,
        **kw,
    )


@pytest.fixture
def store():
    return InMemoryStore()


def is_uuid4(value):
    return isinstance(value, str) and uuid.UUID(value).version == 4


def template_at(store, template_id, version):
    """Read one stored template version through the public API, via a throwaway draft RFP."""
    probe = make_rfp(title="probe")
    probe.template_id, probe.template_version = template_id, version
    try:
        saved = store.save_rfp(probe)
    except ValueError:
        raise KeyError(f"template {template_id} v{version} not stored") from None
    return store.template_for_rfp(saved.rfp_id)


def stored_versions(store, template_id):
    versions = []
    for v in range(-1, 20):
        try:
            template_at(store, template_id, v)
        except KeyError:
            continue
        versions.append(v)
    return versions


# --- identity -----------------------------------------------------------

def test_in_memory_store_satisfies_store_protocol(store):
    assert isinstance(store, Store)


def test_save_template_assigns_uuid4_id_and_version_1(store):
    t = store.save_template(make_template())
    assert is_uuid4(t.template_id)
    assert t.version == 1


def test_save_template_keeps_id_once_assigned(store):
    t = store.save_template(make_template())
    v2 = store.new_template_version(t.template_id, name="Renamed")
    assert v2.template_id == t.template_id


def test_save_template_rejects_overwriting_existing_version(store):
    t = store.save_template(make_template())
    with pytest.raises(ValueError):
        store.save_template(make_template(template_id=t.template_id, version=1, name="Overwrite"))


def test_save_template_rejects_unknown_source(store):
    with pytest.raises(ValueError):
        store.save_template(make_template(source="scraped"))


def test_save_rfp_assigns_uuid4_id(store):
    r = store.save_rfp(make_rfp())
    assert is_uuid4(r.rfp_id)


def test_save_rfp_keeps_id_on_resave(store):
    r = store.save_rfp(make_rfp())
    r.title = "Updated"
    again = store.save_rfp(r)
    assert again.rfp_id == r.rfp_id
    assert again.title == "Updated"


def test_distinct_rfps_get_distinct_ids(store):
    a = store.save_rfp(make_rfp())
    b = store.save_rfp(make_rfp())
    assert a.rfp_id != b.rfp_id


# --- versioning ---------------------------------------------------------

def test_new_template_version_increments_and_leaves_old_version_unchanged(store):
    t = store.save_template(make_template(name="Original"))
    v2 = store.new_template_version(t.template_id, name="Edited", structure={"sections": []})
    assert v2.version == 2
    assert v2.name == "Edited"
    rfp = store.save_rfp(make_rfp(t))
    old = store.template_for_rfp(rfp.rfp_id)
    assert old.version == 1
    assert old.name == "Original"
    assert old.structure == {"sections": [{"title": "Scope", "guidance": "Describe scope"}]}


def test_new_template_version_builds_on_latest_version(store):
    t = store.save_template(make_template())
    store.new_template_version(t.template_id, name="v2")
    v3 = store.new_template_version(t.template_id)
    assert v3.version == 3
    assert v3.name == "v2"


def test_new_template_version_cannot_change_identity(store):
    t = store.save_template(make_template())
    # template_id is the positional parameter, so Python itself rejects a second value.
    with pytest.raises(TypeError):
        store.new_template_version(t.template_id, template_id=str(uuid.uuid4()))
    with pytest.raises(ValueError):
        store.new_template_version(t.template_id, version=7)


def test_new_template_version_unknown_template_raises(store):
    with pytest.raises(KeyError):
        store.new_template_version(str(uuid.uuid4()), name="x")


def test_mutating_returned_template_does_not_change_stored_version(store):
    t = store.save_template(make_template(name="Original"))
    t.name = "Mutated outside the store"
    t.structure["sections"].clear()
    rfp = store.save_rfp(make_rfp(t))
    stored = store.template_for_rfp(rfp.rfp_id)
    assert stored.name == "Original"
    assert stored.structure["sections"]


# --- AI templates and approval ------------------------------------------

def test_ai_template_starts_draft_even_if_saved_as_approved(store):
    t = store.save_template(make_template(source="ai", status="approved"))
    assert t.status == "draft"


def test_approve_template_requires_human(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    for who in ("", "   "):
        with pytest.raises(ValueError):
            store.approve_template(t.template_id, t.version, approved_by=who)


def test_approve_template_marks_that_version_approved(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    approved = store.approve_template(t.template_id, t.version, approved_by="bob")
    assert approved.status == "approved"
    assert approved.version == t.version


def test_new_version_of_ai_template_is_draft_again(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    store.approve_template(t.template_id, 1, approved_by="bob")
    v2 = store.new_template_version(t.template_id, name="AI edit")
    assert v2.status == "draft"


def test_new_template_version_cannot_self_approve_ai_template(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    with pytest.raises(ValueError):
        store.new_template_version(t.template_id, status="approved")
    assert template_at(store, t.template_id, 1).status == "draft"
    with pytest.raises(KeyError):
        template_at(store, t.template_id, 2)


def test_new_template_version_rejects_source_status_and_version_changes(store):
    t = store.save_template(make_template())
    for changes in ({"source": "upload"}, {"source": "library"}, {"status": "draft"},
                    {"status": "approved"}, {"version": 2}, {"name": "ok", "source": "ai"}):
        with pytest.raises(ValueError):
            store.new_template_version(t.template_id, **changes)
    with pytest.raises(KeyError):
        template_at(store, t.template_id, 2)


def test_new_template_version_may_change_name_structure_and_layout(store):
    t = store.save_template(make_template())
    v2 = store.new_template_version(
        t.template_id, name="New", structure={"sections": []}, layout_file_ref="layouts/a.pptx"
    )
    assert (v2.version, v2.name, v2.structure, v2.layout_file_ref) == (2, "New", {"sections": []}, "layouts/a.pptx")
    assert v2.source == t.source


def test_ai_template_cannot_be_relabelled_to_skip_approval(store):
    # The exact bypass from the T1 review: relabel an AI template as library + approved.
    ai = store.save_template(make_template(source="ai", status="draft"))
    with pytest.raises(ValueError):
        store.new_template_version(ai.template_id, source="library", status="approved")
    with pytest.raises(ValueError):
        store.save_template(make_template(template_id=ai.template_id, version=2, source="library", status="approved"))
    # The only routes that do create a v2 keep it ai and draft.
    v2 = store.save_template(make_template(template_id=ai.template_id, version=2, source="ai", status="approved"))
    v3 = store.new_template_version(ai.template_id, name="edit")
    for v in (v2, v3):
        assert (v.source, v.status) == ("ai", "draft")


def test_ai_template_never_finalizes_without_approve_template(store):
    ai = store.save_template(make_template(source="ai", status="draft"))
    for attempt in (
        lambda: store.new_template_version(ai.template_id, source="library", status="approved"),
        lambda: store.new_template_version(ai.template_id, status="approved"),
        lambda: store.save_template(make_template(template_id=ai.template_id, version=2, source="library")),
        lambda: store.save_template(make_template(template_id=ai.template_id, version=2, source="ai")),
        lambda: store.new_template_version(ai.template_id, name="edit"),
    ):
        try:
            attempt()
        except ValueError:
            pass
    versions = stored_versions(store, ai.template_id)
    rfps = [store.save_rfp(make_rfp(template_at(store, ai.template_id, v))) for v in versions]
    for rfp in rfps:
        with pytest.raises(ValueError):
            store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    assert all(r.status == "draft" for r in store.rfps_for_template(ai.template_id))

    store.approve_template(ai.template_id, versions[-1], approved_by="bob")
    assert store.finalize_rfp(rfps[-1].rfp_id, finalized_by="alice").status == "final"


# --- save_template version and source rules ------------------------------

def test_save_template_rejects_non_sequential_version_of_existing_template(store):
    t = store.save_template(make_template())
    for version in (0, -1, 3, 9):
        with pytest.raises(ValueError):
            store.save_template(make_template(template_id=t.template_id, version=version))
    with pytest.raises(KeyError):
        template_at(store, t.template_id, 3)


def test_save_template_rejects_new_template_not_at_version_1(store):
    for template_id in ("", str(uuid.uuid4())):
        for version in (0, 2, 9):
            with pytest.raises(ValueError):
                store.save_template(make_template(template_id=template_id, version=version))


def test_save_template_rejects_source_change_on_existing_template(store):
    t = store.save_template(make_template(source="library"))
    for source in ("upload", "ai"):
        with pytest.raises(ValueError):
            store.save_template(make_template(template_id=t.template_id, version=2, source=source))


def test_save_template_accepts_next_version_with_same_source(store):
    t = store.save_template(make_template(source="upload", name="v1"))
    v2 = store.save_template(make_template(template_id=t.template_id, version=2, source="upload", name="v2"))
    assert (v2.template_id, v2.version, v2.name) == (t.template_id, 2, "v2")
    assert template_at(store, t.template_id, 1).name == "v1"


# --- status inheritance on new versions -----------------------------------

@pytest.mark.parametrize("source", ["library", "upload"])
@pytest.mark.parametrize("status", ["draft", "approved"])
def test_new_version_of_non_ai_template_inherits_parent_status(store, source, status):
    t = store.save_template(make_template(source=source, status=status))
    v2 = store.new_template_version(t.template_id, name="edit")
    # An uploaded template is always draft until a named human approves it (template-upload contract).
    expected = "draft" if source == "upload" else status
    assert (v2.source, v2.status) == (source, expected)


def test_new_version_of_ai_template_is_draft_even_if_parent_approved(store):
    t = store.save_template(make_template(source="ai"))
    store.approve_template(t.template_id, 1, approved_by="bob")
    v2 = store.new_template_version(t.template_id, name="edit")
    assert (v2.source, v2.status) == ("ai", "draft")
    assert template_at(store, t.template_id, 1).status == "approved"


def test_approving_one_version_leaves_other_versions_draft(store):
    t = store.save_template(make_template(source="ai"))
    store.new_template_version(t.template_id, name="v2")
    store.new_template_version(t.template_id, name="v3")
    store.approve_template(t.template_id, 2, approved_by="bob")
    assert [template_at(store, t.template_id, v).status for v in (1, 2, 3)] == ["draft", "approved", "draft"]


def test_approve_unknown_template_version_raises(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    with pytest.raises(KeyError):
        store.approve_template(t.template_id, 9, approved_by="bob")


# --- save_rfp template references ---------------------------------------

def test_save_rfp_rejects_unknown_template_reference(store):
    rfp = make_rfp()
    rfp.template_id = str(uuid.uuid4())
    rfp.template_version = 1
    with pytest.raises(ValueError):
        store.save_rfp(rfp)


def test_save_rfp_rejects_unknown_template_version(store):
    t = store.save_template(make_template())
    rfp = make_rfp(t)
    rfp.template_version = 2
    with pytest.raises(ValueError):
        store.save_rfp(rfp)


def test_save_rfp_rejects_half_template_reference(store):
    t = store.save_template(make_template())
    rfp = make_rfp(t)
    rfp.template_version = None
    with pytest.raises(ValueError):
        store.save_rfp(rfp)


def test_save_rfp_cannot_mark_final(store):
    t = store.save_template(make_template())
    with pytest.raises(ValueError):
        store.save_rfp(make_rfp(t, status="final"))


def test_save_rfp_cannot_overwrite_final_rfp(store):
    t = store.save_template(make_template())
    rfp = store.save_rfp(make_rfp(t))
    store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    rfp.status = "draft"
    rfp.template_version = 1
    with pytest.raises(ValueError):
        store.save_rfp(rfp)


# --- finalize -----------------------------------------------------------

def test_finalize_without_template_fails(store):
    rfp = store.save_rfp(make_rfp())
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    assert store.save_rfp(rfp).status == "draft"


def test_finalize_without_human_fails(store):
    t = store.save_template(make_template())
    rfp = store.save_rfp(make_rfp(t))
    for who in ("", "  "):
        with pytest.raises(ValueError):
            store.finalize_rfp(rfp.rfp_id, finalized_by=who)
        assert [r.status for r in store.rfps_for_template(t.template_id)] == ["draft"]
    assert store.finalize_rfp(rfp.rfp_id, finalized_by="alice").status == "final"
    assert [r.status for r in store.rfps_for_template(t.template_id)] == ["final"]


def test_ai_draft_template_cannot_finalize(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    rfp = store.save_rfp(make_rfp(t))
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    assert [r.status for r in store.rfps_for_template(t.template_id)] == ["draft"]
    store.approve_template(t.template_id, t.version, approved_by="bob")
    assert store.finalize_rfp(rfp.rfp_id, finalized_by="alice").status == "final"
    assert [r.status for r in store.rfps_for_template(t.template_id)] == ["final"]


def test_ai_template_can_finalize_after_human_approval(store):
    t = store.save_template(make_template(source="ai", status="draft"))
    store.approve_template(t.template_id, t.version, approved_by="bob")
    rfp = store.save_rfp(make_rfp(t))
    final = store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    assert final.status == "final"


def test_finalize_records_template_provenance(store):
    t = store.save_template(make_template())
    rfp = store.save_rfp(make_rfp(t, slides=[RfpSlide(position=1, title="Scope", body="...")]))
    final = store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    assert final.status == "final"
    assert final.rfp_id == rfp.rfp_id
    assert final.template_id == t.template_id
    assert final.template_version == 1


def test_finalize_twice_fails(store):
    t = store.save_template(make_template())
    rfp = store.save_rfp(make_rfp(t))
    store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")


def test_finalize_unknown_rfp_raises(store):
    with pytest.raises(KeyError):
        store.finalize_rfp(str(uuid.uuid4()), finalized_by="alice")


# --- provenance ---------------------------------------------------------

def test_template_edit_leaves_old_rfp_provenance_intact(store):
    t = store.save_template(make_template(name="Original"))
    rfp = store.save_rfp(make_rfp(t))
    final = store.finalize_rfp(rfp.rfp_id, finalized_by="alice")

    store.new_template_version(t.template_id, name="Edited")

    tpl = store.template_for_rfp(final.rfp_id)
    assert tpl.template_id == t.template_id
    assert tpl.version == 1
    assert tpl.name == "Original"
    assert [r.rfp_id for r in store.rfps_for_template(t.template_id, 1)] == [final.rfp_id]
    assert store.rfps_for_template(t.template_id, 2) == []


def test_provenance_queries_both_directions(store):
    t = store.save_template(make_template())
    other = store.save_template(make_template(name="Other"))
    r1 = store.save_rfp(make_rfp(t, title="one"))
    v2 = store.new_template_version(t.template_id, name="v2")
    r2 = store.save_rfp(make_rfp(v2, title="two"))
    r3 = store.save_rfp(make_rfp(other, title="three"))

    all_ids = {r.rfp_id for r in store.rfps_for_template(t.template_id)}
    assert all_ids == {r1.rfp_id, r2.rfp_id}
    assert [r.rfp_id for r in store.rfps_for_template(t.template_id, version=1)] == [r1.rfp_id]
    assert [r.rfp_id for r in store.rfps_for_template(t.template_id, version=2)] == [r2.rfp_id]
    assert [r.rfp_id for r in store.rfps_for_template(other.template_id)] == [r3.rfp_id]

    assert (store.template_for_rfp(r1.rfp_id).template_id, store.template_for_rfp(r1.rfp_id).version) == (t.template_id, 1)
    assert (store.template_for_rfp(r2.rfp_id).template_id, store.template_for_rfp(r2.rfp_id).version) == (t.template_id, 2)
    assert store.template_for_rfp(r3.rfp_id).template_id == other.template_id


def test_rfps_for_unknown_template_is_empty(store):
    assert store.rfps_for_template(str(uuid.uuid4())) == []


def test_template_for_rfp_without_template_raises(store):
    rfp = store.save_rfp(make_rfp())
    with pytest.raises(ValueError):
        store.template_for_rfp(rfp.rfp_id)


def test_template_for_unknown_rfp_raises(store):
    with pytest.raises(KeyError):
        store.template_for_rfp(str(uuid.uuid4()))


# --- M0: public read API (get_rfp, list_templates, list_rfps) --------------

def test_store_protocol_declares_read_methods():
    for name in ("get_rfp", "list_templates", "list_rfps"):
        assert callable(getattr(Store, name, None)), name


def test_get_rfp_returns_saved_rfp(store):
    t = store.save_template(make_template())
    saved = store.save_rfp(make_rfp(t, title="Portal", slides=[RfpSlide(1, "Scope", "Build it", "n")]))
    got = store.get_rfp(saved.rfp_id)
    assert got == saved
    assert (got.title, got.template_id, got.template_version) == ("Portal", t.template_id, 1)
    assert got.slides == [RfpSlide(1, "Scope", "Build it", "n")]


def test_get_rfp_reflects_finalize(store):
    t = store.save_template(make_template())
    r = store.save_rfp(make_rfp(t))
    store.finalize_rfp(r.rfp_id, finalized_by="alice")
    assert store.get_rfp(r.rfp_id).status == "final"


def test_get_rfp_unknown_raises_key_error(store):
    with pytest.raises(KeyError):
        store.get_rfp(str(uuid.uuid4()))


def test_list_templates_empty_store(store):
    assert store.list_templates() == []
    assert store.list_templates(latest_only=False) == []


def test_list_templates_latest_only_by_default_sorted_by_name_then_version(store):
    b = store.save_template(make_template(name="Bravo"))
    a = store.save_template(make_template(name="Alpha"))
    store.new_template_version(b.template_id, structure={"sections": []})
    store.new_template_version(b.template_id, name="Bravo")  # v3, same name
    c = store.save_template(make_template(name="Charlie", source="ai"))

    got = [(t.template_id, t.version, t.name) for t in store.list_templates()]
    assert got == [(a.template_id, 1, "Alpha"), (b.template_id, 3, "Bravo"), (c.template_id, 1, "Charlie")]
    assert [(t.template_id, t.version) for t in store.list_templates(latest_only=True)] == [
        (a.template_id, 1), (b.template_id, 3), (c.template_id, 1)]


def test_list_templates_all_versions_sorted_by_name_then_version(store):
    z = store.save_template(make_template(name="Zulu"))
    store.new_template_version(z.template_id, name="Alpha")  # v2 renamed: sorts first by name
    store.new_template_version(z.template_id, name="Zulu")   # v3
    m = store.save_template(make_template(name="Mike"))

    got = [(t.template_id, t.version, t.name) for t in store.list_templates(latest_only=False)]
    assert got == [(z.template_id, 2, "Alpha"), (m.template_id, 1, "Mike"),
                   (z.template_id, 1, "Zulu"), (z.template_id, 3, "Zulu")]


def test_list_templates_latest_only_keeps_latest_even_if_renamed(store):
    t = store.save_template(make_template(name="Zulu"))
    store.new_template_version(t.template_id, name="Alpha")
    assert [(x.version, x.name) for x in store.list_templates()] == [(2, "Alpha")]


def test_list_templates_same_name_and_version_ordered_by_template_id(store):
    hi, lo = "ffffffff-0000-4000-8000-000000000000", "11111111-0000-4000-8000-000000000000"
    for tid in (hi, lo):  # inserted in reverse id order on purpose
        store.save_template(make_template(template_id=tid, name="Same"))
    for latest_only in (True, False):
        assert [t.template_id for t in store.list_templates(latest_only=latest_only)] == [lo, hi]


def test_list_templates_reports_current_status(store):
    ai = store.save_template(make_template(source="ai"))
    assert [t.status for t in store.list_templates()] == ["draft"]
    store.approve_template(ai.template_id, 1, approved_by="bob")
    assert [t.status for t in store.list_templates()] == ["approved"]


def test_list_rfps_sorted_by_rfp_id_and_filtered_by_status(store):
    t = store.save_template(make_template())
    c, a, d, b = ("cccccccc-0000-4000-8000-000000000000", "aaaaaaaa-0000-4000-8000-000000000000",
                  "dddddddd-0000-4000-8000-000000000000", "bbbbbbbb-0000-4000-8000-000000000000")
    for i in (c, a, d, b):  # inserted out of order on purpose
        store.save_rfp(make_rfp(t, rfp_id=i))
    store.finalize_rfp(c, finalized_by="alice")
    store.finalize_rfp(b, finalized_by="alice")

    assert [r.rfp_id for r in store.list_rfps()] == [a, b, c, d]
    assert [r.rfp_id for r in store.list_rfps(None)] == [a, b, c, d]
    assert [r.rfp_id for r in store.list_rfps("final")] == [b, c]
    assert [r.rfp_id for r in store.list_rfps("draft")] == [a, d]
    assert store.list_rfps("archived") == []


def test_list_rfps_empty_store(store):
    assert store.list_rfps() == []
    assert store.list_rfps("final") == []


# --- M0: finalize checks the exact referenced version ----------------------

def test_finalize_on_draft_ai_version_fails_while_older_version_is_approved(store):
    # T1fix review finding 1: bob approves v1, an AI edit creates v2 (draft).
    ai = store.save_template(make_template(source="ai"))
    store.approve_template(ai.template_id, 1, approved_by="bob")
    v2 = store.new_template_version(ai.template_id, name="AI edit")
    assert v2.status == "draft"
    rfp = store.save_rfp(make_rfp(v2))
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    stored = store.get_rfp(rfp.rfp_id)
    assert (stored.status, stored.template_version) == ("draft", 2)
    assert store.list_rfps("final") == []


def test_finalize_on_draft_ai_version_fails_while_newer_version_is_approved(store):
    # The reverse: the latest version is approved but the RFP references an older draft.
    ai = store.save_template(make_template(source="ai"))
    rfp = store.save_rfp(make_rfp(ai))
    store.new_template_version(ai.template_id, name="AI edit")
    store.approve_template(ai.template_id, 2, approved_by="bob")
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    assert store.get_rfp(rfp.rfp_id).status == "draft"


# --- M0: copy boundaries (T1fix review finding 2) ---------------------------

def test_mutating_template_for_rfp_result_cannot_approve_ai_template(store):
    ai = store.save_template(make_template(source="ai"))
    rfp = store.save_rfp(make_rfp(ai))
    got = store.template_for_rfp(rfp.rfp_id)
    got.status = "approved"
    got.structure["sections"].clear()
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    again = store.template_for_rfp(rfp.rfp_id)
    assert again.status == "draft"
    assert again.structure["sections"]


def test_mutating_caller_rfp_after_save_rfp_cannot_change_stored_rfp(store):
    t = store.save_template(make_template())
    mine = make_rfp(t, title="Original", slides=[RfpSlide(1, "Scope", "Body")])
    saved = store.save_rfp(mine)
    mine.rfp_id = saved.rfp_id
    mine.status = "final"
    mine.title = "Mutated"
    mine.slides[0].body = "Mutated body"
    mine.slides.append(RfpSlide(2, "Extra", "x"))
    stored = store.get_rfp(saved.rfp_id)
    assert (stored.status, stored.title) == ("draft", "Original")
    assert stored.slides == [RfpSlide(1, "Scope", "Body")]
    assert store.list_rfps("final") == []


def test_mutating_caller_template_after_save_template_cannot_approve_ai_template(store):
    mine = make_template(source="ai", status="draft")
    saved = store.save_template(mine)
    mine.template_id = saved.template_id
    mine.status = "approved"
    mine.structure["sections"].clear()
    rfp = store.save_rfp(make_rfp(saved))
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    stored = store.template_for_rfp(rfp.rfp_id)
    assert stored.status == "draft"
    assert stored.structure["sections"]


def test_mutating_get_rfp_result_cannot_change_stored_rfp(store):
    t = store.save_template(make_template(source="ai"))
    saved = store.save_rfp(make_rfp(t, slides=[RfpSlide(1, "Scope", "Body")]))
    got = store.get_rfp(saved.rfp_id)
    got.status = "final"
    got.template_version = 99
    got.slides[0].body = "Mutated"
    got.slides.clear()
    stored = store.get_rfp(saved.rfp_id)
    assert (stored.status, stored.template_version) == ("draft", 1)
    assert stored.slides == [RfpSlide(1, "Scope", "Body")]
    assert store.list_rfps("final") == []


def test_mutating_list_templates_result_cannot_approve_ai_template(store):
    ai = store.save_template(make_template(source="ai"))
    rfp = store.save_rfp(make_rfp(ai))
    for latest_only in (True, False):
        for t in store.list_templates(latest_only=latest_only):
            t.status = "approved"
            t.source = "library"
            t.structure["sections"].clear()
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="alice")
    for latest_only in (True, False):
        (t,) = store.list_templates(latest_only=latest_only)
        assert (t.source, t.status) == ("ai", "draft")
        assert t.structure["sections"]


def test_mutating_list_rfps_result_cannot_change_stored_rfps(store):
    t = store.save_template(make_template())
    saved = store.save_rfp(make_rfp(t, slides=[RfpSlide(1, "Scope", "Body")]))
    for status in (None, "draft"):
        for r in store.list_rfps(status):
            r.status = "final"
            r.slides[0].body = "Mutated"
    stored = store.get_rfp(saved.rfp_id)
    assert stored.status == "draft"
    assert stored.slides[0].body == "Body"
    assert store.list_rfps("final") == []


def test_mutating_approve_and_finalize_results_cannot_change_stored_state(store):
    ai = store.save_template(make_template(source="ai", name="Original"))
    approved = store.approve_template(ai.template_id, 1, approved_by="bob")
    approved.name = "Mutated"
    approved.structure["sections"].clear()
    stored_tpl = template_at(store, ai.template_id, 1)
    assert (stored_tpl.name, stored_tpl.status) == ("Original", "approved")
    assert stored_tpl.structure["sections"]

    lib = store.save_template(make_template())
    r = store.save_rfp(make_rfp(lib, slides=[RfpSlide(1, "Scope", "Body")]))
    final = store.finalize_rfp(r.rfp_id, finalized_by="alice")
    final.slides[0].body = "Mutated"
    final.template_version = 7
    stored = store.get_rfp(r.rfp_id)
    assert (stored.slides[0].body, stored.template_version) == ("Body", 1)


def test_mutating_rfps_for_template_result_cannot_change_stored_rfp(store):
    t = store.save_template(make_template())
    saved = store.save_rfp(make_rfp(t, slides=[RfpSlide(1, "Scope", "Body")]))
    (got,) = store.rfps_for_template(t.template_id)
    got.status = "final"
    got.slides[0].body = "Mutated"
    stored = store.get_rfp(saved.rfp_id)
    assert (stored.status, stored.slides[0].body) == ("draft", "Body")


# === B1: statuses, audit trail, one blank-name rule, direct slide edit ===========

import dataclasses
import re
import sys
import threading
from datetime import datetime, timedelta, timezone

from backend.store import StaleRfpError, is_blank_name

T0 = datetime(2026, 12, 21, 9, 30, 0, tzinfo=timezone.utc)
ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class StepClock:
    """Injected clock: returns T0, T0+1s, T0+2s, ... (or whatever `times` lists)."""

    def __init__(self, times=None):
        self.calls = 0
        self._times = list(times) if times is not None else None

    def __call__(self):
        self.calls += 1
        if self._times is not None:
            return self._times.pop(0) if len(self._times) > 1 else self._times[0]
        return T0 + timedelta(seconds=self.calls - 1)


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def clock():
    return StepClock()


@pytest.fixture
def cstore(clock):
    return InMemoryStore(clock=clock)


def draft_on_approved(store, **kw):
    t = store.save_template(make_template())
    return t, store.save_rfp(make_rfp(t, **kw))


def three_slides():
    return [RfpSlide(1, "Intro", "Hello", "Based on past RFP x: y"),
            RfpSlide(2, "Scope", "Build it", "Model-generated"),
            RfpSlide(3, "Budget", "Money", "n3")]


# The contract's blank-name list (sdd/briefs4/_shared-contract.md, "Blank names").
BLANK_NAMES = [
    "", " ", "   ", "\t", "\n", "\u200b", "\ufeff", "\u202e", "\x00", "\u00a0", "\u3000",
    "\u2028", "\u3164", "\u2800", "\u115f", "\u1160", "\uffa0", "\u034f", "\ufe0f", "\u180e",
    "\u00ad", "\u0301\u0302", " \u200b\t\u3164 ", "\u2029", "\ue000", "\U000e0001",
    "\u0378",  # unassigned (Cn)
    "\u20dd",  # enclosing mark only (Me)
    chr(0xD800),  # lone surrogate (Cs); pydantic accepts it from JSON
]
VALID_NAMES = ["bob", "Ja\u200dne", "Ja\u200bne", "  ann  ", "Zo\u00eb", "\u674e", "e\u0301", "O'Neil", "x"]


# --- the one blank-name rule --------------------------------------------------

@pytest.mark.parametrize("name", BLANK_NAMES, ids=repr)
def test_is_blank_name_true_for_contract_blank_names(name):
    assert is_blank_name(name) is True


@pytest.mark.parametrize("name", VALID_NAMES, ids=repr)
def test_is_blank_name_false_for_visible_names(name):
    assert is_blank_name(name) is False


@pytest.mark.parametrize("name", [None, 123, b"bob", ["bob"]], ids=repr)
def test_is_blank_name_treats_non_strings_as_blank(name):
    assert is_blank_name(name) is True


def _assert_rfp_unchanged(store, before):
    assert store.get_rfp(before.rfp_id) == before


@pytest.mark.parametrize("name", BLANK_NAMES, ids=repr)
def test_finalize_rejects_every_blank_name(store, name):
    # Includes the known gap: a zero-width-space name used to finalize.
    _, rfp = draft_on_approved(store)
    before = store.get_rfp(rfp.rfp_id)
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by=name)
    _assert_rfp_unchanged(store, before)
    assert store.list_rfps("final") == []


def test_finalize_rejects_zero_width_space_name(store):
    _, rfp = draft_on_approved(store)
    with pytest.raises(ValueError):
        store.finalize_rfp(rfp.rfp_id, finalized_by="\u200b")
    assert store.get_rfp(rfp.rfp_id).status == "draft"


@pytest.mark.parametrize("name", BLANK_NAMES, ids=repr)
def test_approve_rejects_every_blank_name(store, name):
    ai = store.save_template(make_template(source="ai"))
    with pytest.raises(ValueError):
        store.approve_template(ai.template_id, 1, approved_by=name)
    t = template_at(store, ai.template_id, 1)
    assert (t.status, t.approved_by, t.approved_at) == ("draft", None, None)


@pytest.mark.parametrize("name", BLANK_NAMES, ids=repr)
def test_submit_rejects_every_blank_name(store, name):
    _, rfp = draft_on_approved(store)
    before = store.get_rfp(rfp.rfp_id)
    with pytest.raises(ValueError):
        store.submit_for_review(rfp.rfp_id, name)
    _assert_rfp_unchanged(store, before)


@pytest.mark.parametrize("name", BLANK_NAMES, ids=repr)
def test_return_rejects_every_blank_name(store, name):
    _, rfp = draft_on_approved(store)
    store.submit_for_review(rfp.rfp_id, "ann")
    before = store.get_rfp(rfp.rfp_id)
    with pytest.raises(ValueError):
        store.return_to_draft(rfp.rfp_id, name)
    _assert_rfp_unchanged(store, before)


@pytest.mark.parametrize("name", ["Ja\u200dne", "Ja\u200bne"], ids=repr)
def test_names_with_internal_zero_width_char_are_accepted_everywhere(store, name):
    ai = store.save_template(make_template(source="ai"))
    assert store.approve_template(ai.template_id, 1, approved_by=name).approved_by == name
    rfp = store.save_rfp(make_rfp(ai))
    assert store.submit_for_review(rfp.rfp_id, name).submitted_by == name
    assert store.return_to_draft(rfp.rfp_id, name).status == "draft"
    assert store.finalize_rfp(rfp.rfp_id, finalized_by=name).finalized_by == name


# --- data model defaults ---------------------------------------------------------

def test_new_model_fields_have_defaults():
    s = RfpSlide(1, "T", "B")
    assert s.edited is False
    r = Rfp("", "t", "uc", "draft", "me")
    assert (r.created_at, r.updated_at) == ("", "")
    assert (r.submitted_by, r.submitted_at, r.finalized_by, r.finalized_at) == (None, None, None, None)
    t = Template("", 1, "n", "library", "approved", {})
    assert (t.created_at, t.approved_by, t.approved_at) == ("", None, None)
    assert set(dataclasses.asdict(r)) >= {"created_at", "updated_at", "submitted_by", "submitted_at",
                                           "finalized_by", "finalized_at"}


def test_store_protocol_declares_new_methods(store):
    for name in ("submit_for_review", "return_to_draft", "update_slide"):
        assert callable(getattr(Store, name, None)), name
    assert isinstance(store, Store)


# --- timestamps: server-assigned, ISO UTC 'Z', monotonic -------------------------

def test_real_clock_timestamps_are_iso_utc_z_and_current(store):
    before = datetime.now(timezone.utc).replace(microsecond=0)
    t, r = draft_on_approved(store)
    after = datetime.now(timezone.utc)
    for value in (t.created_at, r.created_at, r.updated_at):
        assert ISO_Z.match(value), value
        when = datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        assert before <= when <= after


def test_save_rfp_assigns_created_and_updated_at(cstore):
    t = cstore.save_template(make_template())          # T0
    r = cstore.save_rfp(make_rfp(t))                   # T0+1
    assert t.created_at == stamp(T0)
    assert (r.created_at, r.updated_at) == (stamp(T0 + timedelta(seconds=1)),) * 2
    assert cstore.get_rfp(r.rfp_id).created_at == r.created_at


def test_resave_keeps_created_at_and_bumps_updated_at(cstore):
    _, r = draft_on_approved(cstore)
    r.title = "Changed"
    again = cstore.save_rfp(r)
    assert again.created_at == r.created_at
    assert again.updated_at == stamp(T0 + timedelta(seconds=2))
    assert cstore.get_rfp(r.rfp_id).updated_at == again.updated_at


def test_caller_supplied_timestamps_and_audit_fields_are_ignored(cstore):
    t = cstore.save_template(make_template())
    forged = dict(created_at="1999-01-01T00:00:00Z", updated_at="2999-01-01T00:00:00Z",
                  submitted_by="mallory", submitted_at="1999-01-01T00:00:00Z",
                  finalized_by="mallory", finalized_at="1999-01-01T00:00:00Z")
    r = cstore.save_rfp(make_rfp(t, **forged))
    stored = cstore.get_rfp(r.rfp_id)
    for got in (r, stored):
        assert got.created_at == got.updated_at == stamp(T0 + timedelta(seconds=1))
        assert (got.submitted_by, got.submitted_at, got.finalized_by, got.finalized_at) == (None,) * 4
    # A resave cannot forge them either, and keeps the original created_at.
    again = cstore.save_rfp(dataclasses.replace(stored, **forged))
    assert again.created_at == stamp(T0 + timedelta(seconds=1))
    assert again.updated_at == stamp(T0 + timedelta(seconds=2))
    assert (again.submitted_by, again.finalized_by, again.finalized_at) == (None, None, None)
    assert cstore.get_rfp(r.rfp_id) == again


def test_resave_keeps_stored_submission_audit_after_return(cstore):
    _, r = draft_on_approved(cstore)
    cstore.submit_for_review(r.rfp_id, "ann")
    returned = cstore.return_to_draft(r.rfp_id, "bob")
    again = cstore.save_rfp(dataclasses.replace(returned, submitted_by="mallory", submitted_at=None))
    assert (again.submitted_by, again.submitted_at) == ("ann", returned.submitted_at)


def test_caller_supplied_template_audit_fields_are_ignored(cstore):
    t = cstore.save_template(make_template(source="ai", created_at="1999-01-01T00:00:00Z",
                                           approved_by="mallory", approved_at="1999-01-01T00:00:00Z"))
    stored = template_at(cstore, t.template_id, 1)
    for got in (t, stored):
        assert (got.created_at, got.approved_by, got.approved_at) == (stamp(T0), None, None)
        assert got.status == "draft"
    lib = cstore.save_template(make_template(approved_by="mallory", approved_at="x", created_at="y"))
    # T0+1s went to template_at's probe RFP.
    assert (lib.approved_by, lib.approved_at, lib.created_at) == (None, None, stamp(T0 + timedelta(seconds=2)))


def test_new_template_version_gets_own_created_at_and_no_inherited_approval(cstore):
    ai = cstore.save_template(make_template(source="ai"))                       # T0
    cstore.approve_template(ai.template_id, 1, approved_by="bob")                # T0+1
    v2 = cstore.new_template_version(ai.template_id, name="edit", approved_by="mallory",
                                     approved_at="x", created_at="y")            # T0+2
    assert (v2.status, v2.approved_by, v2.approved_at) == ("draft", None, None)
    assert v2.created_at == stamp(T0 + timedelta(seconds=2))
    v1 = template_at(cstore, ai.template_id, 1)
    assert (v1.created_at, v1.approved_by, v1.approved_at) == (stamp(T0), "bob", stamp(T0 + timedelta(seconds=1)))
    lib = cstore.save_template(make_template())
    cstore.approve_template(lib.template_id, 1, approved_by="carol")
    lv2 = cstore.new_template_version(lib.template_id, name="edit")
    assert (lv2.status, lv2.approved_by, lv2.approved_at) == ("approved", None, None)


def test_timestamps_never_go_backwards_even_if_clock_does():
    times = [T0 + timedelta(seconds=10), T0, T0 - timedelta(days=1), T0 + timedelta(seconds=20)]
    s = InMemoryStore(clock=StepClock(times))
    t = s.save_template(make_template())                        # +10s
    r = s.save_rfp(make_rfp(t))                                 # T0 -> clamped to +10s
    sub = s.submit_for_review(r.rfp_id, "ann")                  # -1 day -> clamped
    ret = s.return_to_draft(r.rfp_id, "bob")                    # +20s
    seen = [t.created_at, r.updated_at, sub.updated_at, sub.submitted_at, ret.updated_at]
    assert seen == sorted(seen)
    assert r.updated_at == stamp(T0 + timedelta(seconds=10))
    assert sub.submitted_at == stamp(T0 + timedelta(seconds=10))
    assert ret.updated_at == stamp(T0 + timedelta(seconds=20))


def test_naive_clock_values_are_taken_as_utc_and_aware_ones_converted():
    naive = InMemoryStore(clock=lambda: datetime(2026, 12, 21, 9, 30, 0))
    assert naive.save_template(make_template()).created_at == "2026-12-21T09:30:00Z"
    plus2 = timezone(timedelta(hours=2))
    aware = InMemoryStore(clock=lambda: datetime(2026, 12, 21, 11, 30, 0, tzinfo=plus2))
    assert aware.save_template(make_template()).created_at == "2026-12-21T09:30:00Z"


def test_every_rfp_mutation_bumps_updated_at(cstore):
    t, r = draft_on_approved(cstore, slides=three_slides())
    seen = [r.updated_at]
    seen.append(cstore.update_slide(r.rfp_id, 1, title="New").updated_at)
    seen.append(cstore.submit_for_review(r.rfp_id, "ann").updated_at)
    seen.append(cstore.return_to_draft(r.rfp_id, "bob").updated_at)
    r2 = cstore.get_rfp(r.rfp_id)
    seen.append(cstore.save_rfp(r2).updated_at)
    seen.append(cstore.finalize_rfp(r.rfp_id, finalized_by="carol").updated_at)
    assert seen == [stamp(T0 + timedelta(seconds=i)) for i in range(1, 7)]
    assert cstore.get_rfp(r.rfp_id).updated_at == seen[-1]
    assert cstore.get_rfp(r.rfp_id).created_at == seen[0]


def test_failed_mutations_do_not_bump_updated_at(cstore):
    _, r = draft_on_approved(cstore, slides=three_slides())
    before = cstore.get_rfp(r.rfp_id)
    for attempt in (lambda: cstore.return_to_draft(r.rfp_id, "bob"),
                    lambda: cstore.update_slide(r.rfp_id, 1),
                    lambda: cstore.update_slide(r.rfp_id, 1, title="x" * 201),
                    lambda: cstore.update_slide(r.rfp_id, 9, title="x"),
                    lambda: cstore.submit_for_review(r.rfp_id, " "),
                    lambda: cstore.finalize_rfp(r.rfp_id, "\u200b")):
        with pytest.raises((ValueError, KeyError)):
            attempt()
    assert cstore.get_rfp(r.rfp_id) == before


# --- state machine -----------------------------------------------------------------

def test_submit_for_review_moves_draft_to_in_review_and_records_who_and_when(cstore):
    _, r = draft_on_approved(cstore)
    got = cstore.submit_for_review(r.rfp_id, "  ann  ")
    assert (got.status, got.submitted_by, got.submitted_at) == ("in_review", "ann", stamp(T0 + timedelta(seconds=2)))
    assert got.updated_at == got.submitted_at
    assert cstore.get_rfp(r.rfp_id) == got
    assert [x.rfp_id for x in cstore.list_rfps("in_review")] == [r.rfp_id]


def test_submit_for_review_only_from_draft(store):
    _, r = draft_on_approved(store)
    store.submit_for_review(r.rfp_id, "ann")
    with pytest.raises(ValueError):
        store.submit_for_review(r.rfp_id, "ann")
    store.finalize_rfp(r.rfp_id, finalized_by="carol")
    with pytest.raises(ValueError):
        store.submit_for_review(r.rfp_id, "ann")
    assert store.get_rfp(r.rfp_id).status == "final"


def test_submit_for_review_unknown_rfp_raises_key_error(store):
    with pytest.raises(KeyError):
        store.submit_for_review(str(uuid.uuid4()), "ann")


def test_return_to_draft_moves_in_review_back_to_draft(cstore):
    _, r = draft_on_approved(cstore)
    sub = cstore.submit_for_review(r.rfp_id, "ann")
    got = cstore.return_to_draft(r.rfp_id, "  bob ")
    assert got.status == "draft"
    assert got.updated_at == stamp(T0 + timedelta(seconds=3))
    # The last submission stays on record (audit trail is never erased).
    assert (got.submitted_by, got.submitted_at) == ("ann", sub.submitted_at)
    assert cstore.get_rfp(r.rfp_id) == got
    assert cstore.list_rfps("in_review") == []


def test_return_to_draft_only_from_in_review(store):
    _, r = draft_on_approved(store)
    with pytest.raises(ValueError):
        store.return_to_draft(r.rfp_id, "bob")
    assert store.get_rfp(r.rfp_id).status == "draft"
    store.finalize_rfp(r.rfp_id, finalized_by="carol")
    with pytest.raises(ValueError):
        store.return_to_draft(r.rfp_id, "bob")
    assert store.get_rfp(r.rfp_id).status == "final"


def test_return_to_draft_unknown_rfp_raises_key_error(store):
    with pytest.raises(KeyError):
        store.return_to_draft(str(uuid.uuid4()), "bob")


def test_full_review_cycle_then_resubmit(store):
    _, r = draft_on_approved(store, slides=three_slides())
    store.submit_for_review(r.rfp_id, "ann")
    store.return_to_draft(r.rfp_id, "bob")
    store.update_slide(r.rfp_id, 2, body="Fixed after review")
    again = store.submit_for_review(r.rfp_id, "dan")
    assert (again.status, again.submitted_by) == ("in_review", "dan")
    assert again.slides[1].body == "Fixed after review"


def test_finalize_from_in_review_records_who_and_when(cstore):
    t, r = draft_on_approved(cstore)
    cstore.submit_for_review(r.rfp_id, "ann")
    final = cstore.finalize_rfp(r.rfp_id, finalized_by="  carol ")
    assert (final.status, final.finalized_by, final.finalized_at) == ("final", "carol", stamp(T0 + timedelta(seconds=3)))
    assert final.updated_at == final.finalized_at
    assert (final.template_id, final.template_version) == (t.template_id, 1)
    assert (final.submitted_by,) == ("ann",)
    assert cstore.get_rfp(r.rfp_id) == final


def test_finalize_from_draft_records_who_and_when(cstore):
    _, r = draft_on_approved(cstore)
    final = cstore.finalize_rfp(r.rfp_id, finalized_by="carol")
    assert (final.finalized_by, final.finalized_at) == ("carol", stamp(T0 + timedelta(seconds=2)))
    assert final.submitted_by is None


def test_finalize_from_in_review_still_needs_approved_pinned_template(store):
    ai = store.save_template(make_template(source="ai"))
    r = store.save_rfp(make_rfp(ai))
    store.submit_for_review(r.rfp_id, "ann")
    with pytest.raises(ValueError):
        store.finalize_rfp(r.rfp_id, finalized_by="carol")
    assert store.get_rfp(r.rfp_id).status == "in_review"
    assert store.get_rfp(r.rfp_id).finalized_by is None
    no_tpl = store.save_rfp(make_rfp())
    store.submit_for_review(no_tpl.rfp_id, "ann")
    with pytest.raises(ValueError):
        store.finalize_rfp(no_tpl.rfp_id, finalized_by="carol")
    assert store.get_rfp(no_tpl.rfp_id).status == "in_review"
    store.approve_template(ai.template_id, 1, approved_by="bob")
    assert store.finalize_rfp(r.rfp_id, finalized_by="carol").status == "final"


def test_final_is_terminal(store):
    _, r = draft_on_approved(store, slides=three_slides())
    final = store.finalize_rfp(r.rfp_id, finalized_by="carol")
    for attempt in (lambda: store.submit_for_review(r.rfp_id, "ann"),
                    lambda: store.return_to_draft(r.rfp_id, "bob"),
                    lambda: store.update_slide(r.rfp_id, 1, title="x"),
                    lambda: store.finalize_rfp(r.rfp_id, finalized_by="carol"),
                    lambda: store.save_rfp(dataclasses.replace(final, status="draft"))):
        with pytest.raises(ValueError):
            attempt()
    assert store.get_rfp(r.rfp_id) == final


@pytest.mark.parametrize("status", ["in_review", "final", "archived", "", "Draft"])
def test_save_rfp_accepts_only_draft_status_from_callers(store, status):
    t = store.save_template(make_template())
    with pytest.raises(ValueError):
        store.save_rfp(make_rfp(t, status=status))
    assert store.list_rfps() == []


def test_save_rfp_cannot_overwrite_in_review_rfp(store):
    _, r = draft_on_approved(store, slides=three_slides())
    in_review = store.submit_for_review(r.rfp_id, "ann")
    for payload in (dataclasses.replace(in_review, status="draft", title="Sneaky"),
                    dataclasses.replace(in_review, title="Sneaky")):
        with pytest.raises(ValueError):
            store.save_rfp(payload)
    assert store.get_rfp(r.rfp_id) == in_review


# --- update_slide ------------------------------------------------------------------

def test_update_slide_title_only_marks_only_that_slide_edited_and_keeps_notes(cstore):
    _, r = draft_on_approved(cstore, slides=three_slides())
    got = cstore.update_slide(r.rfp_id, 2, title="Scope (edited)")
    assert got.slides[1] == RfpSlide(2, "Scope (edited)", "Build it", "Model-generated", edited=True)
    assert got.slides[0] == RfpSlide(1, "Intro", "Hello", "Based on past RFP x: y")
    assert got.slides[2] == RfpSlide(3, "Budget", "Money", "n3")
    assert got.updated_at == stamp(T0 + timedelta(seconds=2))
    assert cstore.get_rfp(r.rfp_id) == got


def test_update_slide_body_only_and_both(store):
    _, r = draft_on_approved(store, slides=three_slides())
    got = store.update_slide(r.rfp_id, 1, body="New body")
    assert got.slides[0] == RfpSlide(1, "Intro", "New body", "Based on past RFP x: y", edited=True)
    got = store.update_slide(r.rfp_id, 3, title="Cost", body="Lots")
    assert got.slides[2] == RfpSlide(3, "Cost", "Lots", "n3", edited=True)
    assert [s.edited for s in store.get_rfp(r.rfp_id).slides] == [True, False, True]


def test_update_slide_finds_slide_by_position_not_list_index(store):
    _, r = draft_on_approved(store, slides=[RfpSlide(2, "Two", "b2"), RfpSlide(1, "One", "b1")])
    got = store.update_slide(r.rfp_id, 1, title="Uno")
    assert [(s.position, s.title, s.edited) for s in got.slides] == [(2, "Two", False), (1, "Uno", True)]


def test_update_slide_accepts_limits_and_empty_strings(store):
    _, r = draft_on_approved(store, slides=three_slides())
    got = store.update_slide(r.rfp_id, 1, title="t" * 200, body="b" * 5000)
    assert (len(got.slides[0].title), len(got.slides[0].body)) == (200, 5000)
    got = store.update_slide(r.rfp_id, 2, body="")
    assert got.slides[1].body == ""


@pytest.mark.parametrize("kwargs", [
    {}, {"title": None, "body": None}, {"title": "t" * 201}, {"body": "b" * 5001},
    {"title": 5}, {"body": 5}, {"title": ["x"]}, {"body": b"x"}, {"title": "ok", "body": "b" * 5001},
    {"title": "t" * 201, "body": "ok"},
], ids=repr)
def test_update_slide_rejects_bad_values_without_changing_anything(store, kwargs):
    _, r = draft_on_approved(store, slides=three_slides())
    before = store.get_rfp(r.rfp_id)
    with pytest.raises(ValueError):
        store.update_slide(r.rfp_id, 1, **kwargs)
    assert store.get_rfp(r.rfp_id) == before


def test_update_slide_unknown_rfp_or_position_raises_key_error(store):
    _, r = draft_on_approved(store, slides=three_slides())
    before = store.get_rfp(r.rfp_id)
    with pytest.raises(KeyError):
        store.update_slide(str(uuid.uuid4()), 1, title="x")
    for position in (0, 4, -1, 99):
        with pytest.raises(KeyError):
            store.update_slide(r.rfp_id, position, title="x")
    assert store.get_rfp(r.rfp_id) == before


def test_update_slide_only_on_draft(store):
    _, r = draft_on_approved(store, slides=three_slides())
    in_review = store.submit_for_review(r.rfp_id, "ann")
    with pytest.raises(ValueError):
        store.update_slide(r.rfp_id, 1, title="x")
    assert store.get_rfp(r.rfp_id) == in_review
    store.return_to_draft(r.rfp_id, "bob")
    assert store.update_slide(r.rfp_id, 1, title="x").slides[0].title == "x"


# --- list_rfps(order=...) -----------------------------------------------------------

A_ID, B_ID, C_ID = ("aaaaaaaa-0000-4000-8000-000000000000", "bbbbbbbb-0000-4000-8000-000000000000",
                    "cccccccc-0000-4000-8000-000000000000")


def test_list_rfps_recent_orders_by_updated_at_desc(cstore):
    t = cstore.save_template(make_template())
    for i in (B_ID, C_ID, A_ID):                                       # updated in this order
        cstore.save_rfp(make_rfp(t, rfp_id=i, slides=three_slides()))
    assert [r.rfp_id for r in cstore.list_rfps(order="recent")] == [A_ID, C_ID, B_ID]
    cstore.update_slide(B_ID, 1, title="touched")                     # B is now the most recent
    assert [r.rfp_id for r in cstore.list_rfps(order="recent")] == [B_ID, A_ID, C_ID]
    assert [r.rfp_id for r in cstore.list_rfps(None, "recent")] == [B_ID, A_ID, C_ID]
    assert [r.rfp_id for r in cstore.list_rfps()] == [A_ID, B_ID, C_ID]
    assert [r.rfp_id for r in cstore.list_rfps(order="id")] == [A_ID, B_ID, C_ID]


def test_list_rfps_recent_breaks_ties_by_rfp_id(store):
    fixed = InMemoryStore(clock=lambda: T0)
    t = fixed.save_template(make_template())
    for i in (C_ID, A_ID, B_ID):
        fixed.save_rfp(make_rfp(t, rfp_id=i))
    assert [r.rfp_id for r in fixed.list_rfps(order="recent")] == [A_ID, B_ID, C_ID]


def test_list_rfps_recent_with_status_filter(cstore):
    t = cstore.save_template(make_template())
    for i in (A_ID, B_ID, C_ID):
        cstore.save_rfp(make_rfp(t, rfp_id=i))
    cstore.submit_for_review(A_ID, "ann")
    cstore.submit_for_review(C_ID, "ann")
    assert [r.rfp_id for r in cstore.list_rfps("in_review", order="recent")] == [C_ID, A_ID]
    assert [r.rfp_id for r in cstore.list_rfps("in_review")] == [A_ID, C_ID]
    assert [r.rfp_id for r in cstore.list_rfps("draft", order="recent")] == [B_ID]


@pytest.mark.parametrize("order", ["", "RECENT", "updated_at", None, "name"])
def test_list_rfps_rejects_unknown_order(store, order):
    with pytest.raises(ValueError):
        store.list_rfps(order=order)


# --- approval audit --------------------------------------------------------------

def test_approve_template_records_trimmed_approver_and_time(cstore):
    ai = cstore.save_template(make_template(source="ai"))
    got = cstore.approve_template(ai.template_id, 1, approved_by="  bob \t")
    assert (got.status, got.approved_by, got.approved_at) == ("approved", "bob", stamp(T0 + timedelta(seconds=1)))
    stored = template_at(cstore, ai.template_id, 1)
    assert (stored.approved_by, stored.approved_at) == ("bob", got.approved_at)
    assert stored.created_at == stamp(T0)


def test_reapproving_keeps_the_original_approval_record(cstore):
    ai = cstore.save_template(make_template(source="ai"))
    first = cstore.approve_template(ai.template_id, 1, approved_by="bob")
    again = cstore.approve_template(ai.template_id, 1, approved_by="mallory")
    assert (again.status, again.approved_by, again.approved_at) == ("approved", "bob", first.approved_at)


def test_approving_one_version_records_audit_only_on_that_version(store):
    ai = store.save_template(make_template(source="ai"))
    store.new_template_version(ai.template_id, name="v2")
    store.approve_template(ai.template_id, 2, approved_by="bob")
    assert [template_at(store, ai.template_id, v).approved_by for v in (1, 2)] == [None, "bob"]


# --- copy-on-return for the new methods ---------------------------------------------

def test_mutating_new_method_results_cannot_change_stored_rfp(store):
    _, r = draft_on_approved(store, slides=three_slides())
    results = [store.update_slide(r.rfp_id, 1, title="Edited"),
               store.submit_for_review(r.rfp_id, "ann"),
               store.return_to_draft(r.rfp_id, "bob")]
    snapshot = store.get_rfp(r.rfp_id)
    for got in results + store.list_rfps(order="recent") + store.list_rfps("draft", order="recent"):
        got.status = "final"
        got.submitted_by = "mallory"
        got.finalized_by = "mallory"
        got.updated_at = "2999-01-01T00:00:00Z"
        got.slides[0].edited = False
        got.slides[0].notes = "forged"
        got.slides[1].edited = True
        got.slides.append(RfpSlide(9, "x", "y"))
    assert store.get_rfp(r.rfp_id) == snapshot
    assert store.list_rfps("final") == []
    final = store.finalize_rfp(r.rfp_id, finalized_by="carol")
    final.finalized_by = "mallory"
    final.slides.clear()
    stored = store.get_rfp(r.rfp_id)
    assert stored.finalized_by == "carol"
    assert len(stored.slides) == 3


def test_mutating_update_slide_result_slide_cannot_change_store(store):
    _, r = draft_on_approved(store, slides=three_slides())
    got = store.update_slide(r.rfp_id, 2, body="Mine")
    got.slides[1].body = "Hijacked"
    got.slides[1].edited = False
    s = store.get_rfp(r.rfp_id).slides[1]
    assert (s.body, s.edited) == ("Mine", True)


def test_mutating_approve_result_cannot_change_approval_audit(store):
    ai = store.save_template(make_template(source="ai"))
    got = store.approve_template(ai.template_id, 1, approved_by="bob")
    got.approved_by = "mallory"
    got.approved_at = None
    stored = template_at(store, ai.template_id, 1)
    assert stored.approved_by == "bob" and stored.approved_at is not None


def test_mutating_caller_slides_after_save_cannot_change_stored_edited_flag(store):
    t = store.save_template(make_template())
    slides = three_slides()
    r = store.save_rfp(make_rfp(t, slides=slides))
    slides[0].edited = True
    assert store.get_rfp(r.rfp_id).slides[0].edited is False


# === B1 fix: names, position type, revision / stale saves, atomicity ============

ZWSP, ZWJ, BOM, RLO, CGJ, VS16 = chr(0x200B), chr(0x200D), chr(0xFEFF), chr(0x202E), chr(0x034F), chr(0xFE0F)
ACUTE = chr(0x0301)


# --- names: invisible edges are stripped before storing ----------------------------

@pytest.mark.parametrize("raw, stored", [
    (ZWSP + "bob" + ZWSP, "bob"),
    (BOM + " bob " + RLO, "bob"),
    (RLO + "bob", "bob"),
    (" " + chr(0x3164) + "bob" + chr(0x2800) + "\t", "bob"),
    (chr(0x00AD) + "bob" + chr(0x00A0), "bob"),
    ("Ja" + ZWJ + "ne", "Ja" + ZWJ + "ne"),             # internal invisible characters stay
    (ZWSP + "Ja" + ZWSP + "ne" + ZWSP, "Ja" + ZWSP + "ne"),
    ("e" + ACUTE, "e" + ACUTE),                         # a trailing combining mark belongs to its letter
    ("Ren" + chr(0x2764) + VS16, "Ren" + chr(0x2764)),  # 2nd fix round: variation selectors are stripped
    (ACUTE + "bob", "bob"),                             # a leading lone combining mark has no letter
    # 2nd fix round: a mark after a blank character is not on a letter; CGJ and variation
    # selectors are invisible at either end (display-identical names must not differ).
    ("bob" + ZWSP + ACUTE, "bob"),
    ("bob" + ZWSP + ACUTE + ACUTE + ZWSP + ACUTE, "bob"),
    ("bob" + CGJ, "bob"), (CGJ + "bob", "bob"), ("bob" + VS16, "bob"), (VS16 + "bob", "bob"),
    ("bob" + chr(0xFE00), "bob"), ("bob" + chr(0xE0100), "bob"), (chr(0xE01EF) + "bob", "bob"),
    ("e" + ACUTE + VS16, "e" + ACUTE), ("e" + ACUTE + CGJ + ZWSP, "e" + ACUTE),
    ("e" + ACUTE + chr(0x0300), "e" + ACUTE + chr(0x0300)),
    ("b" + CGJ + "ob", "b" + CGJ + "ob"),               # internal invisible characters stay
], ids=repr)
def test_stored_names_never_start_or_end_with_invisible_characters(store, raw, stored):
    ai = store.save_template(make_template(source="ai"))
    assert store.approve_template(ai.template_id, 1, approved_by=raw).approved_by == stored
    rfp = store.save_rfp(make_rfp(ai))
    assert store.submit_for_review(rfp.rfp_id, raw).submitted_by == stored
    store.return_to_draft(rfp.rfp_id, raw)
    assert store.finalize_rfp(rfp.rfp_id, finalized_by=raw).finalized_by == stored
    got = store.get_rfp(rfp.rfp_id)
    assert (got.submitted_by, got.finalized_by) == (stored, stored)
    assert template_at(store, ai.template_id, 1).approved_by == stored


@pytest.mark.parametrize("name", [ZWSP + BOM + RLO, ZWSP * 3, chr(0xD800), BOM])
def test_names_made_only_of_invisible_characters_are_still_rejected(store, name):
    _, r = draft_on_approved(store)
    with pytest.raises(ValueError):
        store.submit_for_review(r.rfp_id, name)
    with pytest.raises(ValueError):
        store.finalize_rfp(r.rfp_id, finalized_by=name)
    assert store.get_rfp(r.rfp_id).status == "draft"


# --- approval of a library template stored as approved -----------------------------

@pytest.mark.parametrize("source", ["library"])  # uploads are always stored as draft: see test_template_upload_store.py
def test_approving_an_approved_template_without_approver_records_the_approver(cstore, source):
    t = cstore.save_template(make_template(source=source, status="approved"))
    assert (t.status, t.approved_by, t.approved_at) == ("approved", None, None)
    got = cstore.approve_template(t.template_id, 1, approved_by=" dana ")
    assert (got.status, got.approved_by, got.approved_at) == ("approved", "dana", stamp(T0 + timedelta(seconds=1)))
    again = cstore.approve_template(t.template_id, 1, approved_by="erin")
    assert (again.approved_by, again.approved_at) == ("dana", got.approved_at)


# --- update_slide position type ------------------------------------------------------

@pytest.mark.parametrize("position", [True, False, 1.0, 2.0, "1", None, b"1", [1]], ids=repr)
def test_update_slide_position_must_be_a_real_int(store, position):
    _, r = draft_on_approved(store, slides=three_slides())
    before = store.get_rfp(r.rfp_id)
    with pytest.raises(ValueError):
        store.update_slide(r.rfp_id, position, title="x")
    assert store.get_rfp(r.rfp_id) == before


# --- revision and stale saves ---------------------------------------------------------

def test_stale_rfp_error_is_a_value_error():
    assert issubclass(StaleRfpError, ValueError)


def test_new_rfp_starts_at_revision_1_whatever_the_caller_sends(store):
    t = store.save_template(make_template())
    for forged in (0, 1, 7, -3):
        r = store.save_rfp(make_rfp(t, revision=forged))
        assert r.revision == 1
        assert store.get_rfp(r.rfp_id).revision == 1
    assert store.save_rfp(make_rfp(t, rfp_id=A_ID, revision=99)).revision == 1


def test_revision_increments_exactly_once_per_rfp_mutation(store):
    t, r = draft_on_approved(store, slides=three_slides())
    seen = [r.revision]
    seen.append(store.save_rfp(store.get_rfp(r.rfp_id)).revision)
    seen.append(store.update_slide(r.rfp_id, 1, title="x").revision)
    seen.append(store.submit_for_review(r.rfp_id, "ann").revision)
    seen.append(store.return_to_draft(r.rfp_id, "bob").revision)
    seen.append(store.finalize_rfp(r.rfp_id, finalized_by="carol").revision)
    assert seen == [1, 2, 3, 4, 5, 6]
    assert store.get_rfp(r.rfp_id).revision == 6


def test_failed_mutations_and_template_actions_leave_revision_alone(store):
    ai = store.save_template(make_template(source="ai"))
    r = store.save_rfp(make_rfp(ai, slides=three_slides()))
    for attempt in (lambda: store.return_to_draft(r.rfp_id, "bob"),
                    lambda: store.update_slide(r.rfp_id, 9, title="x"),
                    lambda: store.update_slide(r.rfp_id, 1),
                    lambda: store.submit_for_review(r.rfp_id, ZWSP),
                    lambda: store.finalize_rfp(r.rfp_id, finalized_by="carol"),  # ai template not approved
                    lambda: store.save_rfp(dataclasses.replace(r, revision=r.revision + 1))):
        with pytest.raises((ValueError, KeyError)):
            attempt()
    store.approve_template(ai.template_id, 1, approved_by="bob")
    store.new_template_version(ai.template_id, name="v2")
    store.get_rfp(r.rfp_id), store.list_rfps(), store.rfps_for_template(ai.template_id)
    assert store.get_rfp(r.rfp_id).revision == 1


def test_copies_carry_the_stored_revision(store):
    t, r = draft_on_approved(store, slides=three_slides())
    store.update_slide(r.rfp_id, 1, title="x")
    for got in (store.get_rfp(r.rfp_id), *store.list_rfps(), *store.list_rfps(order="recent"),
                *store.list_rfps("draft"), *store.rfps_for_template(t.template_id)):
        assert got.revision == 2
    got = store.get_rfp(r.rfp_id)
    got.revision = 50
    assert store.get_rfp(r.rfp_id).revision == 2


def test_resaving_the_copy_just_returned_keeps_working(store):
    _, r = draft_on_approved(store, slides=three_slides())
    for i in range(3):
        r.title = f"edit {i}"
        r = store.save_rfp(r)
    assert (r.title, r.revision) == ("edit 2", 4)
    r = store.update_slide(r.rfp_id, 2, body="human")
    r.title = "after edit"
    assert store.save_rfp(r).revision == 6


@pytest.mark.parametrize("mutation", ["update_slide", "save_rfp", "submit_return"])
def test_stale_save_raises_and_keeps_the_newer_state(store, mutation):
    _, r = draft_on_approved(store, slides=three_slides())
    stale = store.get_rfp(r.rfp_id)
    if mutation == "update_slide":
        store.update_slide(r.rfp_id, 1, title="human edit")
    elif mutation == "save_rfp":
        newer = store.get_rfp(r.rfp_id)
        newer.title = "newer"
        store.save_rfp(newer)
    else:
        store.submit_for_review(r.rfp_id, "ann")
        store.return_to_draft(r.rfp_id, "bob")
    current = store.get_rfp(r.rfp_id)
    stale.slides[0].title = "chat edit"
    with pytest.raises(StaleRfpError, match="revision"):
        store.save_rfp(stale)
    assert store.get_rfp(r.rfp_id) == current


@pytest.mark.parametrize("transition", ["submit", "finalize"])
def test_stale_draft_copy_cannot_overwrite_a_transitioned_rfp(store, transition):
    _, r = draft_on_approved(store)
    stale = store.get_rfp(r.rfp_id)
    if transition == "submit":
        store.submit_for_review(r.rfp_id, "ann")
    else:
        store.finalize_rfp(r.rfp_id, finalized_by="carol")
    current = store.get_rfp(r.rfp_id)
    with pytest.raises(StaleRfpError):
        store.save_rfp(stale)
    assert store.get_rfp(r.rfp_id) == current


def test_caller_cannot_forge_a_newer_revision(store):
    _, r = draft_on_approved(store)
    for forged in (r.revision + 1, r.revision + 100, 0, -1):
        with pytest.raises(StaleRfpError):
            store.save_rfp(dataclasses.replace(r, revision=forged, title="forged"))
    stored = store.get_rfp(r.rfp_id)
    assert (stored.title, stored.revision) == (r.title, 1)


# --- atomicity: deterministic races ----------------------------------------------------
# A Gate pauses one chosen thread at a hook inside the store (the injected clock, which every
# mutation calls once after validating and before writing, or a deepcopy hook inside a read).
# The paused thread waits until its rival call has finished. When the store is atomic the rival
# cannot finish (it is waiting for the lock), so the pause ends after GATE_WAIT and the calls run
# one after the other. The assertions never depend on timing; only the run time does.

GATE_WAIT = 0.25


class Gate:
    def __init__(self):
        self.thread = None
        self.fired = False
        self.entered = threading.Event()
        self.rival_done = threading.Event()

    def hit(self):
        if threading.current_thread() is self.thread and not self.fired:
            self.fired = True
            self.entered.set()
            self.rival_done.wait(GATE_WAIT)


class GateClock(StepClock):
    def __init__(self, gate):
        super().__init__()
        self.gate = gate

    def __call__(self):
        self.gate.hit()
        return super().__call__()


class GateStr(str):
    """A str whose deepcopy pauses at the gate (copies keep the same object, so reads hit it)."""

    def __deepcopy__(self, memo):
        gate = getattr(self, "gate", None)
        if gate is not None:
            gate.hit()
        return self


def race(gate, first, second):
    """Run first() in a thread that pauses at the gate, then second() in another thread."""
    out = {}

    def call(key, fn):
        try:
            out[key] = fn()
        except Exception as e:  # noqa: BLE001 - the race result is inspected by the test
            out[key] = e

    def rival():
        call("second", second)
        gate.rival_done.set()

    a = threading.Thread(target=call, args=("first", first))
    gate.thread = a
    a.start()
    assert gate.entered.wait(5), "the first call never reached the gate"
    b = threading.Thread(target=rival)
    b.start()
    a.join(10)
    b.join(10)
    assert not a.is_alive() and not b.is_alive()
    return out["first"], out["second"]


@pytest.fixture
def gated():
    gate = Gate()
    return InMemoryStore(clock=GateClock(gate)), gate


def test_race_chat_save_then_finalize_never_loses_the_finalize(gated):
    store, gate = gated
    _, r = draft_on_approved(store, slides=three_slides())
    chat = store.get_rfp(r.rfp_id)
    chat.slides[0].title = "chat edit"
    saved, final = race(gate, lambda: store.save_rfp(chat),
                        lambda: store.finalize_rfp(r.rfp_id, finalized_by="carol"))
    assert saved.revision == r.revision + 1
    assert (final.status, final.finalized_by) == ("final", "carol")
    stored = store.get_rfp(r.rfp_id)
    assert (stored.status, stored.finalized_by, stored.revision) == ("final", "carol", r.revision + 2)
    assert stored.slides[0].title == "chat edit"   # the save ran first, the finalize after it
    assert stored == final


def test_race_finalize_then_stale_chat_save_is_rejected(gated):
    store, gate = gated
    _, r = draft_on_approved(store, slides=three_slides())
    chat = store.get_rfp(r.rfp_id)
    chat.slides[0].title = "chat edit"
    final, saved = race(gate, lambda: store.finalize_rfp(r.rfp_id, finalized_by="carol"),
                        lambda: store.save_rfp(chat))
    assert final.status == "final"
    assert isinstance(saved, StaleRfpError)
    stored = store.get_rfp(r.rfp_id)
    assert (stored.status, stored.finalized_by, stored.slides[0].title) == ("final", "carol", "Intro")
    assert stored == final


def test_race_update_slide_then_stale_save_is_rejected(gated):
    store, gate = gated
    _, r = draft_on_approved(store, slides=three_slides())
    chat = store.get_rfp(r.rfp_id)
    chat.slides[1].body = "chat body"
    edited, saved = race(gate, lambda: store.update_slide(r.rfp_id, 1, title="human edit"),
                         lambda: store.save_rfp(chat))
    assert isinstance(saved, StaleRfpError)
    stored = store.get_rfp(r.rfp_id)
    assert (stored.slides[0].title, stored.slides[0].edited) == ("human edit", True)
    assert stored == edited


def test_race_chat_save_then_update_slide_keeps_both_edits(gated):
    store, gate = gated
    _, r = draft_on_approved(store, slides=three_slides())
    chat = store.get_rfp(r.rfp_id)
    chat.slides[1].body = "chat body"
    saved, edited = race(gate, lambda: store.save_rfp(chat),
                         lambda: store.update_slide(r.rfp_id, 1, title="human edit"))
    stored = store.get_rfp(r.rfp_id)
    assert (stored.slides[0].title, stored.slides[1].body) == ("human edit", "chat body")
    assert stored == edited and stored.revision == r.revision + 2


def test_race_update_slide_then_submit_submits_the_edit(gated):
    store, gate = gated
    _, r = draft_on_approved(store, slides=three_slides())
    edited, submitted = race(gate, lambda: store.update_slide(r.rfp_id, 1, title="human edit"),
                             lambda: store.submit_for_review(r.rfp_id, "ann"))
    assert submitted.status == "in_review"
    assert submitted.slides[0].title == "human edit"   # the edit landed before the freeze
    assert store.get_rfp(r.rfp_id) == submitted
    assert submitted.revision == r.revision + 2


@pytest.mark.parametrize("action", ["finalize", "submit", "return"])
def test_race_same_transition_twice_has_exactly_one_winner(gated, action):
    store, gate = gated
    _, r = draft_on_approved(store)
    if action == "return":
        store.submit_for_review(r.rfp_id, "ann")
    start = store.get_rfp(r.rfp_id).revision
    call = {"finalize": lambda who: store.finalize_rfp(r.rfp_id, finalized_by=who),
            "submit": lambda who: store.submit_for_review(r.rfp_id, who),
            "return": lambda who: store.return_to_draft(r.rfp_id, who)}[action]
    first, second = race(gate, lambda: call("first"), lambda: call("second"))
    assert not isinstance(first, Exception), first
    assert isinstance(second, ValueError)
    stored = store.get_rfp(r.rfp_id)
    assert stored == first and stored.revision == start + 1
    if action != "return":
        assert (stored.finalized_by if action == "finalize" else stored.submitted_by) == "first"


def test_race_two_approvals_agree_on_the_recorded_approver(gated):
    store, gate = gated
    ai = store.save_template(make_template(source="ai"))
    first, second = race(gate, lambda: store.approve_template(ai.template_id, 1, approved_by="first"),
                         lambda: store.approve_template(ai.template_id, 1, approved_by="second"))
    stored = template_at(store, ai.template_id, 1)
    assert first.approved_by == second.approved_by == stored.approved_by == "first"
    assert first.approved_at == second.approved_at == stored.approved_at


def test_race_two_new_template_versions_both_land(gated):
    store, gate = gated
    t = store.save_template(make_template())
    first, second = race(gate, lambda: store.new_template_version(t.template_id, name="a"),
                         lambda: store.new_template_version(t.template_id, name="b"))
    assert (first.version, second.version) == (2, 3)
    assert [x.name for x in store.list_templates(latest_only=False)] == ["Standard RFP", "a", "b"]


def test_race_two_saves_of_the_same_template_version_have_one_winner(gated):
    store, gate = gated
    t = store.save_template(make_template())
    first, second = race(
        gate, lambda: store.save_template(make_template(template_id=t.template_id, version=2, name="a")),
        lambda: store.save_template(make_template(template_id=t.template_id, version=2, name="b")))
    assert first.name == "a" and isinstance(second, ValueError)
    assert template_at(store, t.template_id, 2).name == "a"


def _gated_rfp(store, gate):
    t = store.save_template(make_template())
    notes = GateStr("gate")
    notes.gate = gate
    return t, store.save_rfp(make_rfp(t, slides=[RfpSlide(1, "Scope", "Body", notes)]))


@pytest.mark.parametrize("reader", ["get_rfp", "list_rfps", "list_rfps_recent", "rfps_for_template"])
def test_race_reads_never_return_a_half_finalized_rfp(reader):
    gate = Gate()
    store = InMemoryStore()
    t, r = _gated_rfp(store, gate)
    read = {"get_rfp": lambda: [store.get_rfp(r.rfp_id)],
            "list_rfps": lambda: store.list_rfps(),
            "list_rfps_recent": lambda: store.list_rfps(order="recent"),
            "rfps_for_template": lambda: store.rfps_for_template(t.template_id)}[reader]
    got, final = race(gate, read, lambda: store.finalize_rfp(r.rfp_id, finalized_by="carol"))
    assert final.status == "final"
    (copy_,) = got
    assert (copy_.status, copy_.finalized_by, copy_.revision) in (("draft", None, 1), ("final", "carol", 2))


@pytest.mark.parametrize("reader", ["template_for_rfp", "list_templates", "list_templates_all"])
def test_race_reads_never_return_a_half_approved_template(reader):
    gate = Gate()
    store = InMemoryStore()
    title = GateStr("Scope")
    title.gate = gate
    ai = store.save_template(make_template(source="ai", structure={"sections": [{"title": title}]}))
    rfp = store.save_rfp(make_rfp(ai))
    read = {"template_for_rfp": lambda: [store.template_for_rfp(rfp.rfp_id)],
            "list_templates": lambda: store.list_templates(),
            "list_templates_all": lambda: store.list_templates(latest_only=False)}[reader]
    got, approved = race(gate, read, lambda: store.approve_template(ai.template_id, 1, approved_by="bob"))
    assert approved.approved_by == "bob"
    (copy_,) = got
    assert (copy_.status, copy_.approved_by) in (("draft", None), ("approved", "bob"))


# --- atomicity: bounded stress on the default clock ------------------------------------

def test_stress_no_lost_finalize_or_frozen_edit_with_many_threads():
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        lost = []
        for trial in range(150):
            store = InMemoryStore()
            _, r = draft_on_approved(store, slides=three_slides())
            results = {}
            barrier = threading.Barrier(6)

            def chat(i):
                barrier.wait()
                for _ in range(3):
                    try:
                        got = store.get_rfp(r.rfp_id)
                        got.slides[1].body = f"chat {i}"
                        store.save_rfp(got)
                    except ValueError:
                        pass

            def edit():
                barrier.wait()
                try:
                    results["edit"] = store.update_slide(r.rfp_id, 1, title="human")
                except ValueError as e:
                    results["edit"] = e

            def finalize(who):
                barrier.wait()
                try:
                    results[who] = store.finalize_rfp(r.rfp_id, finalized_by=who)
                except ValueError as e:
                    results[who] = e

            threads = [threading.Thread(target=chat, args=(i,)) for i in range(3)]
            threads += [threading.Thread(target=edit),
                        threading.Thread(target=finalize, args=("carol",)),
                        threading.Thread(target=finalize, args=("dave",))]
            for th in threads:
                th.start()
            for th in threads:
                th.join(10)
            winners = [w for w in ("carol", "dave") if not isinstance(results[w], Exception)]
            stored = store.get_rfp(r.rfp_id)
            ok = (len(winners) == 1 and stored.status == "final" and stored.finalized_by == winners[0]
                  and stored == results[winners[0]])
            if not isinstance(results["edit"], Exception):
                ok = ok and stored.slides[0].title == "human" and stored.slides[0].edited
            if not ok:
                lost.append((trial, winners, stored.status, stored.finalized_by))
        assert lost == []
    finally:
        sys.setswitchinterval(old)


# === B1 fix after the second failed review: one name validator, linear trim, ==========
# === UTF-8-safe stored text, store-owned `edited` ======================================

import json
import time

from backend.store import NAME_MAX, _trim_name

ZWNJ = chr(0x200C)
SURROGATES = [chr(0xD800), chr(0xDBFF), chr(0xDC00), chr(0xDFFF)]
BIDI_CONTROLS = [chr(c) for c in (0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069)]
INTERNAL_CONTROLS = ["\n", "\t", "\x00", "\x7f", "\x85", "\r", "\x1b"]

REJECTED_NAMES = (
    ["bo" + s + "b" for s in SURROGATES]                     # internal lone surrogate
    + [chr(0xD800) + "bob", "bob" + chr(0xDFFF), " " + chr(0xDC00) + "bob ", "bob" + ZWSP + chr(0xD800)]
    + ["bo" + c + "b" for c in INTERNAL_CONTROLS]
    + ["Al" + c + "ecila" for c in BIDI_CONTROLS]
    + ["bo" + chr(0x2028) + "b", "bo" + chr(0x2029) + "b"]   # 3rd fix round: line/paragraph separators
    + ["a" * (NAME_MAX + 1), " " * NAME_MAX + "b", "a" * 100_000]
    + [None, 5, b"bob", ["bob"]]
)
# (name as sent, audit name as stored). created_by is always stored exactly as sent.
ACCEPTED_NAMES = [("Ja" + ZWJ + "ne", "Ja" + ZWJ + "ne"), ("Ja" + ZWSP + "ne", "Ja" + ZWSP + "ne"),
                  ("Ja" + ZWNJ + "ne", "Ja" + ZWNJ + "ne"), ("e" + ACUTE, "e" + ACUTE),
                  ("a" * NAME_MAX, "a" * NAME_MAX), ("Zo" + chr(0xEB), "Zo" + chr(0xEB)),
                  ("Jos" + chr(0xE9) + ACUTE, "Jos" + chr(0xE9) + ACUTE), ("bob" + ZWSP, "bob"),
                  ("  ann  ", "ann"), (chr(0x674E) + chr(0x96F7), chr(0x674E) + chr(0x96F7)),
                  ("O'Neil-Smith", "O'Neil-Smith")]
# 3rd fix round: control, bidi and line-separator characters at an edge are trimmed from the
# audit names, but created_by (stored as sent) rejects them anywhere.
EDGE_TRIMMED_NAMES = [(RLO + "bob", "bob"), ("bob\t", "bob"), ("\nbob", "bob"), ("\x00bob", "bob"),
                      (chr(0x2066) + "bob" + chr(0x2069), "bob"), (chr(0x2028) + "bob", "bob"),
                      ("bob" + chr(0x2029), "bob"), ("bob\r\n", "bob")]
AUDIT_PATHS = ["approve", "finalize", "submit", "return"]
NAME_PATHS = ["approve", "finalize", "submit", "return", "created_by"]


def name_paths(store):
    """A store with one target per name-taking call, plus a full snapshot (state + revisions)."""
    ai = store.save_template(make_template(source="ai"))
    lib = store.save_template(make_template())
    draft = store.save_rfp(make_rfp(lib, slides=three_slides()))
    review = store.save_rfp(make_rfp(lib))
    store.submit_for_review(review.rfp_id, "ann")
    calls = {
        "approve": lambda n: store.approve_template(ai.template_id, 1, approved_by=n),
        "finalize": lambda n: store.finalize_rfp(draft.rfp_id, finalized_by=n),
        "submit": lambda n: store.submit_for_review(draft.rfp_id, n),
        "return": lambda n: store.return_to_draft(review.rfp_id, n),
        "created_by": lambda n: store.save_rfp(make_rfp(lib, created_by=n)),
    }
    return calls, lambda: (store.list_templates(latest_only=False), store.list_rfps())


def json_safe(store):
    """What the API does with every stored record: asdict -> JSON -> UTF-8."""
    for x in store.list_rfps() + store.list_templates(latest_only=False):
        json.dumps(dataclasses.asdict(x), ensure_ascii=False).encode("utf-8")


def test_name_max_is_200():
    assert NAME_MAX == 200


@pytest.mark.parametrize("path", NAME_PATHS)
@pytest.mark.parametrize("name", REJECTED_NAMES, ids=lambda n: ascii(n)[:40])
def test_bad_names_are_rejected_on_every_path_and_nothing_is_stored(store, path, name):
    calls, snapshot = name_paths(store)
    before = snapshot()
    with pytest.raises(ValueError):
        calls[path](name)
    assert snapshot() == before
    json_safe(store)


def assert_name_stored(store, path, result, sent, trimmed):
    """Check what the store kept for one accepted name (returned copy and stored copy)."""
    if path == "created_by":
        assert result.created_by == store.get_rfp(result.rfp_id).created_by == sent
    elif path == "approve":
        stored = [t for t in store.list_templates(latest_only=False) if t.template_id == result.template_id]
        assert result.approved_by == stored[0].approved_by == trimmed
    elif path == "finalize":
        assert result.finalized_by == store.get_rfp(result.rfp_id).finalized_by == trimmed
    elif path == "submit":
        assert result.submitted_by == store.get_rfp(result.rfp_id).submitted_by == trimmed
    else:  # return_to_draft stores no name; the last submission stays on record
        assert (result.status, result.submitted_by) == ("draft", "ann")
        assert store.get_rfp(result.rfp_id) == result


@pytest.mark.parametrize("path", NAME_PATHS)
@pytest.mark.parametrize("pair", ACCEPTED_NAMES, ids=lambda p: ascii(p[0])[:40])
def test_valid_names_are_accepted_on_every_path(store, path, pair):
    sent, trimmed = pair
    calls, _ = name_paths(store)
    assert_name_stored(store, path, calls[path](sent), sent, trimmed)
    json_safe(store)


@pytest.mark.parametrize("path", AUDIT_PATHS)
@pytest.mark.parametrize("pair", EDGE_TRIMMED_NAMES, ids=lambda p: ascii(p[0]))
def test_edge_controls_are_trimmed_from_audit_names(store, path, pair):
    sent, trimmed = pair
    calls, _ = name_paths(store)
    assert_name_stored(store, path, calls[path](sent), sent, trimmed)


@pytest.mark.parametrize("pair", EDGE_TRIMMED_NAMES, ids=lambda p: ascii(p[0]))
def test_created_by_rejects_controls_bidi_and_line_breaks_anywhere(store, pair):
    calls, snapshot = name_paths(store)
    before = snapshot()
    with pytest.raises(ValueError, match="control|bidi"):
        calls["created_by"](pair[0])
    assert snapshot() == before


def test_created_by_keeps_the_draft_route_echo_cases_exactly(store):
    # The names of test_drafting_api.py::test_real_names_with_unusual_characters_are_accepted.
    t = store.save_template(make_template())
    for name in ("Zo" + chr(0xEB), chr(0x674E) + chr(0x96F7), "Jos" + chr(0xE9) + ACUTE, "bob" + ZWSP,
                 "O'Neil-Smith"):
        r = store.save_rfp(make_rfp(t, created_by=name))
        assert r.created_by == store.get_rfp(r.rfp_id).created_by == name


class HostileStr(str):
    """A str subclass that lies about its length and contents."""

    def __len__(self):
        return 0

    def __iter__(self):
        return iter(())


class PlainStrSubclass(str):
    pass


@pytest.mark.parametrize("path", NAME_PATHS)
@pytest.mark.parametrize("make", [lambda: HostileStr("bob"), lambda: HostileStr("a" * 1_000_000),
                                  lambda: HostileStr("bo\nb"), lambda: PlainStrSubclass("bob")],
                         ids=["hostile-bob", "hostile-1M", "hostile-newline", "plain-subclass"])
def test_str_subclass_names_are_rejected_on_every_path(store, path, make):
    calls, snapshot = name_paths(store)
    before = snapshot()
    with pytest.raises(ValueError, match="text name"):
        calls[path](make())
    assert snapshot() == before
    assert all(type(r.created_by) is str for r in store.list_rfps())


@pytest.mark.parametrize("path", ["approve", "finalize", "submit"])
def test_internal_surrogate_name_is_not_stored_and_store_stays_readable(store, path):
    calls, snapshot = name_paths(store)
    before = snapshot()
    with pytest.raises(ValueError, match="UTF-8|surrogate"):
        calls[path]("bo" + chr(0xD800) + "b")
    assert snapshot() == before
    assert all(r.finalized_by in (None,) for r in store.list_rfps())
    json_safe(store)


def test_name_error_messages_are_clear(store):
    calls, _ = name_paths(store)
    with pytest.raises(ValueError, match=f"at most {NAME_MAX} characters"):
        calls["finalize"]("a" * (NAME_MAX + 1))
    with pytest.raises(ValueError, match="control"):
        calls["submit"]("bo\nb")
    with pytest.raises(ValueError, match="line separator"):
        calls["finalize"]("bo" + chr(0x2028) + "b")
    with pytest.raises(ValueError, match="bidi"):
        calls["approve"]("Al" + RLO + "ecila")
    with pytest.raises(ValueError, match="UTF-8"):
        calls["created_by"]("bo" + chr(0xD800) + "b")
    with pytest.raises(ValueError, match="named human"):
        calls["return"](ZWSP)


def test_created_by_is_validated_but_stored_as_sent(store):
    # test_drafting_api.py expects POST /rfps/draft to echo created_by exactly (e.g. "bob" + ZWSP).
    t = store.save_template(make_template())
    for name in ("bob" + ZWSP, "  ann  ", "Jos" + chr(0xE9) + ACUTE):
        assert store.save_rfp(make_rfp(t, created_by=name)).created_by == name


def test_resave_keeps_the_stored_created_by(store):
    t = store.save_template(make_template())
    r = store.save_rfp(make_rfp(t, created_by="alice"))
    for forged in ("mallory", "bo" + chr(0xD800) + "b", ""):
        r = store.save_rfp(dataclasses.replace(r, created_by=forged))
        assert r.created_by == "alice"
    assert store.get_rfp(r.rfp_id).created_by == "alice"
    json_safe(store)


# --- linear trimming, bounded under the lock -------------------------------------------

@pytest.mark.parametrize("shape", [
    lambda n: "a" + ZWSP + ACUTE * n,                 # the review's quadratic shape
    lambda n: "a" + (ZWSP + ACUTE) * (n // 2),
    lambda n: "a" + ACUTE * n + ZWSP,
    lambda n: ZWSP * n + "a" + ZWSP * n,
    lambda n: "a" + (CGJ + ACUTE + VS16) * (n // 3),
], ids=["zwsp+marks", "alternating", "marks+zwsp", "zwsp-both-ends", "cgj-mark-vs"])
def test_trim_is_linear_in_the_name_length(shape):
    # 3rd fix round: n = 6000 (was 60000) so a quadratic trim FAILS in about a second
    # instead of hanging the suite; a linear trim needs about a millisecond.
    n = 6000
    name = shape(n)
    start = time.perf_counter()
    trimmed = _trim_name(name)
    elapsed = time.perf_counter() - start
    assert trimmed in ("a", "a" + ACUTE * n)
    assert elapsed < 0.25, f"trim of {len(name)} chars took {elapsed:.3f}s"


def test_a_200_char_name_full_of_combining_marks_trims_fast(store):
    _, r = draft_on_approved(store)
    name = "a" + ZWSP + ACUTE * (NAME_MAX - 2)
    start = time.perf_counter()
    final = store.finalize_rfp(r.rfp_id, finalized_by=name)
    elapsed = time.perf_counter() - start
    assert final.finalized_by == "a"
    assert elapsed < 0.05, elapsed


def test_a_100000_char_name_is_rejected_at_once(store):
    _, r = draft_on_approved(store)
    for name in ("a" * 100_000, "a" + ZWSP + ACUTE * 100_000):
        start = time.perf_counter()
        with pytest.raises(ValueError, match=f"at most {NAME_MAX}"):
            store.finalize_rfp(r.rfp_id, finalized_by=name)
        assert time.perf_counter() - start < 0.05
    assert store.get_rfp(r.rfp_id).status == "draft"


def test_huge_names_do_not_block_concurrent_readers(store):
    _, r = draft_on_approved(store)
    name = "a" + ZWSP + ACUTE * 100_000
    stop = threading.Event()
    worst = []

    def attacker():
        while not stop.is_set():
            for call in (lambda: store.finalize_rfp(r.rfp_id, finalized_by=name),
                         lambda: store.submit_for_review(r.rfp_id, name)):
                try:
                    call()
                except ValueError:
                    pass

    th = threading.Thread(target=attacker)
    th.start()
    try:
        for _ in range(300):
            start = time.perf_counter()
            store.list_rfps()
            worst.append(time.perf_counter() - start)
    finally:
        stop.set()
        th.join(10)
    assert max(worst) < 0.05, f"a reader waited {max(worst) * 1000:.1f} ms"
    assert store.get_rfp(r.rfp_id).status == "draft"


# --- stored text must stay UTF-8 encodable (a lone surrogate would 500 every read) ---------

@pytest.mark.parametrize("field", ["title", "body"])
def test_update_slide_rejects_surrogates(store, field):
    _, r = draft_on_approved(store, slides=three_slides())
    before = store.get_rfp(r.rfp_id)
    with pytest.raises(ValueError, match="UTF-8"):
        store.update_slide(r.rfp_id, 1, **{field: "ok" + chr(0xD800)})
    assert store.get_rfp(r.rfp_id) == before
    json_safe(store)


@pytest.mark.parametrize("where", ["title", "use_case", "slide_title", "slide_body", "slide_notes"])
@pytest.mark.parametrize("existing", [False, True])
def test_save_rfp_rejects_surrogates_in_text(store, where, existing):
    t = store.save_template(make_template())
    rfp = store.save_rfp(make_rfp(t, slides=three_slides())) if existing else make_rfp(t, slides=three_slides())
    snapshot = store.list_rfps()
    bad = "x" + chr(0xDC00)
    if where.startswith("slide_"):
        setattr(rfp.slides[0], where[len("slide_"):], bad)
    else:
        setattr(rfp, where, bad)
    with pytest.raises(ValueError, match="UTF-8"):
        store.save_rfp(rfp)
    assert store.list_rfps() == snapshot
    json_safe(store)


@pytest.mark.parametrize("where", ["name", "section_title", "nested_key", "layout"])
def test_save_template_rejects_surrogates_anywhere(store, where):
    bad = "x" + chr(0xD800)
    kw = {"name": bad} if where == "name" else {"layout_file_ref": bad} if where == "layout" else {}
    if where == "section_title":
        kw["structure"] = {"sections": [{"title": bad, "guidance": "g"}]}
    if where == "nested_key":
        kw["structure"] = {"sections": [{bad: "t"}]}
    with pytest.raises(ValueError, match="UTF-8"):
        store.save_template(make_template(**kw))
    assert store.list_templates(latest_only=False) == []
    t = store.save_template(make_template())
    with pytest.raises(ValueError, match="UTF-8"):
        store.new_template_version(t.template_id, name=bad)
    assert [x.version for x in store.list_templates(latest_only=False)] == [1]
    json_safe(store)


# --- `edited` is store-owned ------------------------------------------------------------

def test_fresh_slide_objects_from_a_provider_keep_the_edited_marks(store):
    _, r = draft_on_approved(store, slides=three_slides())
    store.update_slide(r.rfp_id, 2, title="human")
    current = store.get_rfp(r.rfp_id)
    # A real LLM adapter builds new RfpSlide objects (edited defaults to False).
    current.slides = [RfpSlide(s.position, s.title + " (llm)", s.body, s.notes) for s in current.slides]
    saved = store.save_rfp(current)
    assert [s.edited for s in saved.slides] == [False, True, False]
    assert [s.edited for s in store.get_rfp(r.rfp_id).slides] == [False, True, False]
    assert saved.slides[1].title == "human (llm)"


def test_caller_can_neither_set_nor_clear_edited(store):
    _, r = draft_on_approved(store, slides=three_slides())
    store.update_slide(r.rfp_id, 1, body="human")
    current = store.get_rfp(r.rfp_id)
    current.slides[0].edited = False
    current.slides[1].edited = True
    current.slides.append(RfpSlide(4, "New", "added", "n", edited=True))
    saved = store.save_rfp(current)
    assert [(s.position, s.edited) for s in saved.slides] == [(1, True), (2, False), (3, False), (4, False)]
    assert store.get_rfp(r.rfp_id) == saved


def test_new_rfp_slides_start_unedited(store):
    t = store.save_template(make_template())
    slides = three_slides()
    for s in slides:
        s.edited = True
    saved = store.save_rfp(make_rfp(t, slides=slides))
    assert [s.edited for s in saved.slides] == [False, False, False]


def test_edited_mark_is_sticky_by_position_across_saves(store):
    _, r = draft_on_approved(store, slides=three_slides())
    store.update_slide(r.rfp_id, 3, title="human")
    cur = store.get_rfp(r.rfp_id)
    cur.slides = [cur.slides[2], cur.slides[0]]          # positions 3 and 1 remain, 2 is dropped
    cur = store.save_rfp(cur)
    assert [(s.position, s.edited) for s in cur.slides] == [(3, True), (1, False)]
    cur.slides.append(RfpSlide(2, "back", "b"))         # position 2 did not exist in the stored copy
    cur = store.save_rfp(cur)
    assert [(s.position, s.edited) for s in cur.slides] == [(3, True), (1, False), (2, False)]
    cur = store.save_rfp(store.get_rfp(r.rfp_id))
    assert [(s.position, s.edited) for s in cur.slides] == [(3, True), (1, False), (2, False)]


# === B1 fix after the third review: edited follows the human-edited content ==============

def renumber(slides):
    for i, sl in enumerate(slides, start=1):
        sl.position = i
    return slides


def four_slides():
    return [RfpSlide(1, "Intro", "Hello", "n1"), RfpSlide(2, "Scope", "Build it", "n2"),
            RfpSlide(3, "Budget", "Money", "n3"), RfpSlide(4, "Team", "People", "n4")]


@pytest.mark.parametrize("fresh", [False, True], ids=["deepcopied", "fresh-objects"])
def test_removing_a_slide_keeps_the_human_mark_on_the_moved_content(store, fresh):
    # The review's HTTP scenario at store level: edit slide 3, then chat "remove slide 2".
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 3, title="HUMAN EDIT on 3")
    cur = store.get_rfp(r.rfp_id)
    del cur.slides[1]
    renumber(cur.slides)
    if fresh:
        cur.slides = [RfpSlide(sl.position, sl.title, sl.body, sl.notes) for sl in cur.slides]
    saved = store.save_rfp(cur)
    got = [(sl.position, sl.title, sl.edited) for sl in saved.slides]
    assert (2, "HUMAN EDIT on 3", True) in got           # the mark follows the human-edited content
    assert (1, "Intro", False) in got
    assert (3, "Team", True) in got                      # stale True by position: the safe direction
    assert store.get_rfp(r.rfp_id) == saved


def test_adding_a_slide_before_an_edited_one_keeps_the_mark(store):
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 2, body="HUMAN body")
    cur = store.get_rfp(r.rfp_id)
    cur.slides.insert(0, RfpSlide(0, "New first", "added by chat"))
    renumber(cur.slides)
    saved = store.save_rfp(cur)
    assert [(sl.position, sl.title, sl.edited) for sl in saved.slides] == [
        (1, "New first", False), (2, "Intro", True), (3, "Scope", True), (4, "Budget", False), (5, "Team", False)]
    assert saved.slides[2].body == "HUMAN body"


def test_adapter_rewriting_an_edited_slide_in_place_keeps_the_mark(store):
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 2, title="human", body="human body")
    cur = store.get_rfp(r.rfp_id)
    cur.slides = [RfpSlide(sl.position, "LLM " + sl.title, "LLM " + sl.body, sl.notes) for sl in cur.slides]
    saved = store.save_rfp(cur)
    assert [sl.edited for sl in saved.slides] == [False, True, False, False]


def test_every_copy_of_an_edited_slides_content_is_marked(store):
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 1, title="T*", body="B*")
    cur = store.get_rfp(r.rfp_id)
    cur.slides[3].title, cur.slides[3].body = "T*", "B*"
    cur.slides.append(RfpSlide(5, "T*", "B*"))
    saved = store.save_rfp(cur)
    assert [sl.edited for sl in saved.slides] == [True, False, False, True, True]


def test_same_title_or_same_body_alone_does_not_carry_the_mark(store):
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 1, title="T*", body="B*")
    cur = store.get_rfp(r.rfp_id)
    cur.slides[1].title = "T*"       # same title, other body
    cur.slides[2].body = "B*"        # same body, other title
    saved = store.save_rfp(cur)
    assert [sl.edited for sl in saved.slides] == [True, False, False, False]


def test_no_marks_are_invented_when_nothing_was_edited(store):
    _, r = draft_on_approved(store, slides=four_slides())
    cur = store.get_rfp(r.rfp_id)
    cur.slides = renumber([cur.slides[3], cur.slides[0], RfpSlide(9, "Intro", "Hello"), cur.slides[2]])
    for sl in cur.slides:
        sl.edited = True
    saved = store.save_rfp(cur)
    assert [sl.edited for sl in saved.slides] == [False, False, False, False]


def test_a_removed_edited_slide_leaves_no_mark_behind_when_its_content_is_gone(store):
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 4, title="human")
    cur = store.get_rfp(r.rfp_id)
    del cur.slides[3]                # the edited slide (last position) is removed
    saved = store.save_rfp(cur)
    assert [sl.edited for sl in saved.slides] == [False, False, False]


def test_edited_marks_survive_odd_slide_values(store):
    _, r = draft_on_approved(store, slides=four_slides())
    store.update_slide(r.rfp_id, 1, title="human")
    cur = store.get_rfp(r.rfp_id)
    cur.slides[2].title = ["not", "a", "string"]   # unhashable content must not crash the carry-over
    saved = store.save_rfp(cur)
    assert [sl.edited for sl in saved.slides] == [True, False, False, False]


# === Addition: public validate_name (the store's own validator, for B2) =================

import backend.store as store_module
from backend.store import validate_name

# The action text each store path passes to validate_name, and whether it is created_by.
PATH_RULES = {"approve": ("approving a template", False), "finalize": ("finalizing an RFP", False),
              "submit": ("sending an RFP for review", False), "return": ("returning an RFP to draft", False),
              "created_by": ("starting an RFP", True)}
ALL_NAME_CASES = ([p[0] for p in ACCEPTED_NAMES] + [p[0] for p in EDGE_TRIMMED_NAMES] + REJECTED_NAMES
                  + BLANK_NAMES + [HostileStr("bob"), PlainStrSubclass("bob")])


def test_validate_name_is_public():
    assert callable(validate_name)
    assert validate_name.__module__ == "backend.store"
    assert not hasattr(store_module, "_validate_name")    # one validator, no private twin


def _outcome(fn):
    try:
        return ("ok", fn())
    except ValueError as e:
        return ("error", str(e))


@pytest.mark.parametrize("path", NAME_PATHS)
@pytest.mark.parametrize("name", ALL_NAME_CASES, ids=lambda n: ascii(n)[:40])
def test_validate_name_behaves_exactly_like_the_store(store, path, name):
    action, for_created_by = PATH_RULES[path]
    expected = _outcome(lambda: validate_name(name, action, for_created_by=for_created_by))
    calls, snapshot = name_paths(store)
    before = snapshot()
    got = _outcome(lambda: calls[path](name))
    if expected[0] == "error":
        assert got == expected                    # same rejection, same message
        assert snapshot() == before
    else:
        assert got[0] == "ok", got
        assert_name_stored(store, path, got[1], name, expected[1])   # stored == validator's result
        if for_created_by:
            assert expected[1] == name            # created_by: returned exactly as sent


@pytest.mark.parametrize("pair", ACCEPTED_NAMES, ids=lambda p: ascii(p[0])[:40])
def test_validate_name_returns_trimmed_or_as_sent(pair):
    sent, trimmed = pair
    assert validate_name(sent) == trimmed
    assert validate_name(sent, "x", for_created_by=True) == sent
    assert type(validate_name(sent)) is str


@pytest.mark.parametrize("pair", EDGE_TRIMMED_NAMES, ids=lambda p: ascii(p[0]))
def test_validate_name_created_by_rule_is_stricter_at_the_edges(pair):
    sent, trimmed = pair
    assert validate_name(sent) == trimmed
    with pytest.raises(ValueError, match="control|bidi"):
        validate_name(sent, for_created_by=True)


@pytest.mark.parametrize("bad", [None, 5, b"bob", ["bob"], HostileStr("bob"), HostileStr("a" * 1_000_000),
                                 PlainStrSubclass("bob")], ids=lambda n: type(n).__name__)
@pytest.mark.parametrize("for_created_by", [False, True])
def test_validate_name_rejects_non_str_and_subclasses(bad, for_created_by):
    with pytest.raises(ValueError, match="text name"):
        validate_name(bad, for_created_by=for_created_by)


def test_validate_name_default_label_and_custom_label_in_messages():
    with pytest.raises(ValueError, match=r"^name: a name must be at most 200 characters$"):
        validate_name("a" * 201)
    with pytest.raises(ValueError, match=r"^finalizing an RFP requires a named human$"):
        validate_name(ZWSP, "finalizing an RFP")
