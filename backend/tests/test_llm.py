import copy
import uuid

from backend.llm.base import ChatEditResult, RequirementsSummary, RetrievedPassage
from backend.llm.mock import MockLlmClient
from backend.models import NormalizedDoc, RfpSlide, Section, Template


def _doc(text="We need a cloud migration with strong security."):
    return NormalizedDoc("r.pptx", "pptx", [
        Section("Overview", text, "slide 1"),
        Section("Scope", "Migrate workloads. Provide training.", "slide 2"),
    ])


def _slides(n=3):
    return [RfpSlide(i, f"T{i}", f"B{i}", "") for i in range(1, n + 1)]


def test_summary_as_text_contains_all_fields():
    s = RequirementsSummary("Ttl", "UC", ["scopeA"], ["conB"], ["evalC"])
    t = s.as_text()
    for w in ("Ttl", "UC", "scopeA", "conB", "evalC"):
        assert w in t


def test_summarize_deterministic_and_recorded():
    c = MockLlmClient()
    a = c.summarize_requirements(_doc())
    b = c.summarize_requirements(_doc())
    assert a == b
    assert a.title and a.use_case and a.scope
    assert c.calls[0][0] == "summarize_requirements"
    assert len(c.calls) == 2


def test_scenario_keywords():
    c = MockLlmClient()
    sec = c.summarize_requirements(_doc("Security audit and compliance tooling"))
    cloud = c.summarize_requirements(_doc("Move to the cloud, AWS"))
    data = c.summarize_requirements(_doc("A data platform with analytics"))
    soft = c.summarize_requirements(_doc("Custom software application"))
    assert len({sec.use_case, cloud.use_case, data.use_case, soft.use_case}) == 4


def test_propose_template():
    c = MockLlmClient()
    s = c.summarize_requirements(_doc())
    t1 = c.propose_template(s)
    t2 = c.propose_template(s)
    assert t1.source == "ai" and t1.status == "draft" and t1.version == 1
    uuid.UUID(t1.template_id)
    assert t1.template_id != t2.template_id
    secs = t1.structure["sections"]
    assert len(secs) >= 4
    assert all(x["title"] and x["prompt"] for x in secs)
    assert c.calls[-1][0] == "propose_template"


def _template(n=3):
    return Template("tid", 1, "N", "library", "approved",
                    {"sections": [{"title": f"S{i}", "prompt": f"P{i}"} for i in range(n)]})


def test_draft_slides_one_per_section_no_passages():
    c = MockLlmClient()
    s = c.summarize_requirements(_doc())
    slides = c.draft_slides(s, _template(4), [])
    assert [x.position for x in slides] == [1, 2, 3, 4]
    assert [x.title for x in slides] == ["S0", "S1", "S2", "S3"]
    assert all(x.body for x in slides)
    assert all(x.notes == "Model-generated (no past RFP source)" for x in slides)
    assert c.calls[-1][0] == "draft_slides"


def test_draft_slides_citations():
    c = MockLlmClient()
    s = c.summarize_requirements(_doc())
    ps = [RetrievedPassage("rfp-9", "S1", "past text", 0.9)]
    slides = c.draft_slides(s, _template(3), ps)
    assert any("Based on past RFP rfp-9: " in x.notes for x in slides)
    assert any(x.notes == "Model-generated (no past RFP source)" for x in slides)
    cited = [x for x in slides if "rfp-9" in x.notes]
    assert "past text" in cited[0].notes


def test_chat_edit_rename():
    c = MockLlmClient()
    orig = _slides()
    snap = copy.deepcopy(orig)
    r = c.chat_edit(orig, "rename slide 2 to Pricing")
    assert orig == snap
    assert isinstance(r, ChatEditResult)
    assert r.slides[1].title == "Pricing" and r.reply


def test_chat_edit_add():
    c = MockLlmClient()
    orig = _slides()
    r = c.chat_edit(orig, "add a slide about Risk Management")
    assert len(orig) == 3
    assert [x.position for x in r.slides] == [1, 2, 3, 4]
    assert "Risk Management" in r.slides[-1].title


def test_chat_edit_remove_renumbers():
    c = MockLlmClient()
    orig = _slides()
    r = c.chat_edit(orig, "remove slide 2")
    assert len(orig) == 3
    assert [x.title for x in r.slides] == ["T1", "T3"]
    assert [x.position for x in r.slides] == [1, 2]


def test_chat_edit_noop_and_out_of_range():
    c = MockLlmClient()
    orig = _slides()
    r = c.chat_edit(orig, "make it pop")
    assert r.slides == orig and r.slides is not orig
    assert "rename slide" in r.reply and r.suggestions
    r2 = c.chat_edit(orig, "remove slide 9")
    assert r2.slides == orig


def test_suggest_improvements():
    c = MockLlmClient()
    s = c.summarize_requirements(_doc())
    out = c.suggest_improvements(s, _slides())
    assert out and all(isinstance(x, str) for x in out)
    assert c.calls[-1][0] == "suggest_improvements"
