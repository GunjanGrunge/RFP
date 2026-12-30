import uuid

import pytest

from backend.samples import SAMPLE_RFPS, SAMPLE_TEMPLATES, seed_store
from backend.store import InMemoryStore


@pytest.fixture
def store():
    return InMemoryStore()


def template_by_id():
    return {t.template_id: t for t in SAMPLE_TEMPLATES}


def test_three_sample_templates_with_expected_names():
    assert len(SAMPLE_TEMPLATES) == 3
    assert {t.name for t in SAMPLE_TEMPLATES} == {"Standard RFP", "Short-form RFP", "Security-focused RFP"}


def test_sample_templates_are_approved_library_version_one():
    for t in SAMPLE_TEMPLATES:
        assert t.source == "library"
        assert t.status == "approved"
        assert t.version == 1
        assert t.layout_file_ref is None


def test_sample_template_sections_have_titles_and_prompts():
    for t in SAMPLE_TEMPLATES:
        sections = t.structure["sections"]
        assert 5 <= len(sections) <= 9, t.name
        for section in sections:
            assert section["title"].strip(), t.name
            assert section["prompt"].strip(), t.name


def test_six_sample_past_rfps_all_draft_and_bound_to_a_template():
    assert len(SAMPLE_RFPS) == 6
    for r in SAMPLE_RFPS:
        assert r.status == "draft"
        assert r.template_id is not None
        assert r.template_version == 1


def test_every_sample_rfp_references_an_existing_sample_template():
    known = template_by_id()
    for r in SAMPLE_RFPS:
        assert r.template_id in known, r.title


def test_rfp_slide_count_matches_its_template_sections():
    known = template_by_id()
    for r in SAMPLE_RFPS:
        sections = known[r.template_id].structure["sections"]
        assert len(r.slides) == len(sections), r.title
        assert [s.position for s in r.slides] == list(range(1, len(sections) + 1))
        assert [s.title for s in r.slides] == [s["title"] for s in sections], r.title


def test_sample_slides_have_realistic_nonempty_text():
    for r in SAMPLE_RFPS:
        assert r.title.strip() and r.use_case.strip()
        for slide in r.slides:
            assert slide.title.strip(), r.title
            assert len(slide.body.split()) >= 10, (r.title, slide.title)


def test_ids_are_unique_v4_uuids_across_templates_and_rfps():
    ids = [t.template_id for t in SAMPLE_TEMPLATES] + [r.rfp_id for r in SAMPLE_RFPS]
    assert len(set(ids)) == len(ids)
    for value in ids:
        assert uuid.UUID(value).version == 4, value
        assert str(uuid.UUID(value)) == value


def test_sample_rfps_cover_several_use_cases():
    use_cases = {r.use_case for r in SAMPLE_RFPS}
    assert len(use_cases) >= 4


def test_seed_store_saves_and_finalizes_everything(store):
    result = seed_store(store)

    assert result == {"templates": 3, "rfps": 6}
    finalized = [
        r
        for t in SAMPLE_TEMPLATES
        for r in store.rfps_for_template(t.template_id)
    ]
    assert len(finalized) == 6
    assert all(r.status == "final" for r in finalized)


def test_seeded_rfps_point_at_their_approved_template(store):
    seed_store(store)

    for r in SAMPLE_RFPS:
        template = store.template_for_rfp(r.rfp_id)
        assert template.template_id == r.template_id
        assert template.version == r.template_version == 1
        assert template.status == "approved"


def test_provenance_queries_agree_with_sample_data(store):
    seed_store(store)

    for t in SAMPLE_TEMPLATES:
        expected = {r.rfp_id for r in SAMPLE_RFPS if r.template_id == t.template_id}
        assert expected, f"{t.name} has no sample RFPs, so the query is untested"
        assert {r.rfp_id for r in store.rfps_for_template(t.template_id)} == expected
    for r in SAMPLE_RFPS:
        assert store.template_for_rfp(r.rfp_id).template_id == r.template_id


def test_seed_store_twice_raises_and_leaves_store_unchanged(store):
    seed_store(store)

    with pytest.raises(ValueError):
        seed_store(store)

    total = sum(len(store.rfps_for_template(t.template_id)) for t in SAMPLE_TEMPLATES)
    assert total == 6


def test_seed_store_rejects_blank_finalizer_before_writing_anything(store):
    with pytest.raises(ValueError):
        seed_store(store, finalized_by="   ")

    # Nothing was written, so a valid seed into the same store still succeeds.
    assert seed_store(store, finalized_by="reviewer") == {"templates": 3, "rfps": 6}
