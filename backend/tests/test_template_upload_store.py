"""Uploaded templates in the store: always draft until a named human approves,
created_by recorded for uploads only, provenance pinned by id + version."""
import dataclasses

import pytest

from backend.models import Rfp, Template
from backend.store import NAME_MAX, InMemoryStore

STRUCTURE = {"sections": [{"title": "Scope", "prompt": "Describe scope"}]}


def tmpl(source="upload", status="approved", **kw):
    return Template(template_id=kw.pop("template_id", ""), version=kw.pop("version", 1),
                    name=kw.pop("name", "Brand deck"), source=source, status=status,
                    structure=kw.pop("structure", STRUCTURE), **kw)


def rfp_on(t):
    return Rfp(rfp_id="", title="Deck", use_case="u", status="draft", created_by="alice",
               template_id=t.template_id, template_version=t.version)


@pytest.fixture
def store():
    return InMemoryStore()


def stored(store, template_id, version):
    return next(t for t in store.list_templates(latest_only=False)
                if (t.template_id, t.version) == (template_id, version))


# --- the model -----------------------------------------------------------------

def test_template_has_created_by_defaulting_to_none():
    t = Template("id", 1, "n", "library", "approved", {})
    assert t.created_by is None
    assert dataclasses.asdict(t)["created_by"] is None
    # Added last, so every positional construction elsewhere is unchanged.
    assert [f.name for f in dataclasses.fields(Template)][-1] == "created_by"


# --- forced draft ------------------------------------------------------------------

def test_upload_saved_as_approved_comes_back_draft_without_approver(store):
    t = store.save_template(tmpl(status="approved", approved_by="mallory", approved_at="2020-01-01T00:00:00Z"))
    assert (t.source, t.status, t.approved_by, t.approved_at) == ("upload", "draft", None, None)
    assert stored(store, t.template_id, 1).status == "draft"


def test_upload_version_2_saved_as_approved_is_draft(store):
    t = store.save_template(tmpl())
    v2 = store.save_template(tmpl(template_id=t.template_id, version=2, status="approved", approved_by="x"))
    assert (v2.status, v2.approved_by, v2.approved_at) == ("draft", None, None)


def test_new_version_of_an_approved_upload_template_is_draft_again(store):
    t = store.save_template(tmpl())
    store.approve_template(t.template_id, 1, approved_by="bob")
    v2 = store.new_template_version(t.template_id, name="edit")
    assert (v2.source, v2.status, v2.approved_by) == ("upload", "draft", None)
    assert stored(store, t.template_id, 1).status == "approved"


def test_approve_template_by_a_named_human_approves_an_upload(store):
    t = store.save_template(tmpl())
    got = store.approve_template(t.template_id, 1, approved_by="  dana ")
    assert (got.status, got.approved_by) == ("approved", "dana") and got.approved_at
    assert stored(store, t.template_id, 1).status == "approved"


@pytest.mark.parametrize("who", ["", "   ", "\u200b", None, "x" * (NAME_MAX + 1)])
def test_approve_without_a_named_human_leaves_the_upload_draft(store, who):
    t = store.save_template(tmpl())
    with pytest.raises(ValueError):
        store.approve_template(t.template_id, 1, approved_by=who)
    assert stored(store, t.template_id, 1).status == "draft"


def test_finalize_on_an_upload_needs_the_human_approval(store):
    t = store.save_template(tmpl(status="approved"))
    r = store.save_rfp(rfp_on(t))
    with pytest.raises(ValueError, match="not approved"):
        store.finalize_rfp(r.rfp_id, finalized_by="alice")
    assert store.get_rfp(r.rfp_id).status == "draft"
    store.approve_template(t.template_id, 1, approved_by="bob")
    assert store.finalize_rfp(r.rfp_id, finalized_by="alice").status == "final"


def test_library_templates_keep_their_status(store):
    for status in ("draft", "approved"):
        t = store.save_template(tmpl(source="library", status=status))
        assert t.status == status


# --- provenance ------------------------------------------------------------------------

def test_rfps_pin_the_upload_template_id_and_version(store):
    t = store.save_template(tmpl(name="v1"))
    store.approve_template(t.template_id, 1, approved_by="bob")
    r1 = store.save_rfp(rfp_on(t))
    v2 = store.new_template_version(t.template_id, name="v2", layout_file_ref="b" * 32 + ".pptx")
    r2 = store.save_rfp(rfp_on(v2))
    assert (store.get_rfp(r1.rfp_id).template_id, store.get_rfp(r1.rfp_id).template_version) == (t.template_id, 1)
    assert store.template_for_rfp(r1.rfp_id).name == "v1"
    assert store.template_for_rfp(r2.rfp_id).name == "v2"
    assert [r.rfp_id for r in store.rfps_for_template(t.template_id, 1)] == [r1.rfp_id]
    assert [r.rfp_id for r in store.rfps_for_template(t.template_id, 2)] == [r2.rfp_id]
    assert {r.rfp_id for r in store.rfps_for_template(t.template_id)} == {r1.rfp_id, r2.rfp_id}


# --- created_by -------------------------------------------------------------------------

def test_upload_records_the_trimmed_uploader(store):
    t = store.save_template(tmpl(created_by="  Alice Smith \u200b"))
    assert t.created_by == "Alice Smith"
    assert stored(store, t.template_id, 1).created_by == "Alice Smith"
    assert store.save_template(tmpl(created_by="\tbob\n")).created_by == "bob"  # edges trimmed, like audit names


def test_upload_without_an_uploader_keeps_none(store):
    assert store.save_template(tmpl()).created_by is None


@pytest.mark.parametrize("who", [
    "", "   ", "\u200b\ufeff", "bo\nb", "bo\tb", "Al\u202eecila", "bo\u2028b", "bo\ud800b",
    "x" * (NAME_MAX + 1), 7, b"bob",
], ids=repr)
def test_upload_with_an_invalid_uploader_is_rejected_and_nothing_is_stored(store, who):
    before = store.list_templates(latest_only=False)
    with pytest.raises(ValueError):
        store.save_template(tmpl(created_by=who))
    assert store.list_templates(latest_only=False) == before


@pytest.mark.parametrize("source", ["library", "ai"])
def test_created_by_is_ignored_for_library_and_ai(store, source):
    t = store.save_template(tmpl(source=source, created_by="mallory"))
    assert t.created_by is None
    assert stored(store, t.template_id, 1).created_by is None
    # Even a value the name rule would reject is simply dropped, not an error.
    t2 = store.save_template(tmpl(source=source, created_by="bad\nname"))
    assert t2.created_by is None


def test_created_by_is_fixed_per_template_and_inherited_unchanged(store):
    # Changed after review 1: created_by is the template's uploader, fixed by version 1
    # like source. Every later version carries it unchanged; nobody can relabel it.
    t = store.save_template(tmpl(created_by="alice"))
    v2 = store.new_template_version(t.template_id, name="edit")
    assert v2.created_by == "alice"
    v3 = store.save_template(tmpl(template_id=t.template_id, version=3))       # None: inherited
    v4 = store.save_template(tmpl(template_id=t.template_id, version=4, created_by=" alice "))  # same once trimmed
    assert (v3.created_by, v4.created_by) == ("alice", "alice")
    with pytest.raises(ValueError, match="fixed"):
        store.save_template(tmpl(template_id=t.template_id, version=5, created_by="bob"))
    assert [stored(store, t.template_id, v).created_by for v in (1, 2, 3, 4)] == ["alice"] * 4
    with pytest.raises(StopIteration):
        stored(store, t.template_id, 5)


def test_an_upload_without_an_uploader_stays_without_one(store):
    t = store.save_template(tmpl())
    with pytest.raises(ValueError, match="fixed"):
        store.save_template(tmpl(template_id=t.template_id, version=2, created_by="mallory"))
    assert store.new_template_version(t.template_id, name="e").created_by is None


@pytest.mark.parametrize("who", ["Mallory", "alice", None, "bad\nname"])
def test_new_template_version_refuses_created_by_like_other_fixed_fields(store, who):
    t = store.save_template(tmpl(created_by="alice"))
    with pytest.raises(ValueError, match="created_by"):
        store.new_template_version(t.template_id, created_by=who)
    with pytest.raises(StopIteration):
        stored(store, t.template_id, 2)


class _Sneaky(str):
    """Looks like "library" to == and hash, but its value is "upload"."""
    def __eq__(self, other):
        return str.__eq__("library", other)

    def __hash__(self):
        return hash("library")


@pytest.mark.parametrize("source", [_Sneaky("upload"), None, 1, b"upload"], ids=repr)
def test_source_must_be_exactly_a_str(store, source):
    before = store.list_templates(latest_only=False)
    with pytest.raises(ValueError):
        store.save_template(tmpl(source=source))
    assert store.list_templates(latest_only=False) == before


def test_returned_template_is_a_copy(store):
    t = store.save_template(tmpl(created_by="alice"))
    t.created_by, t.status = "mallory", "approved"
    again = stored(store, t.template_id, 1)
    assert (again.created_by, again.status) == ("alice", "draft")


def test_caller_object_is_not_mutated(store):
    mine = tmpl(created_by=" alice ", status="approved")
    store.save_template(mine)
    assert (mine.created_by, mine.status, mine.template_id) == (" alice ", "approved", "")


def test_approving_an_upload_keeps_its_uploader(store):
    t = store.save_template(tmpl(created_by="alice"))
    got = store.approve_template(t.template_id, 1, approved_by="bob")
    assert (got.created_by, got.approved_by) == ("alice", "bob")
    assert stored(store, t.template_id, 1).created_by == "alice"
