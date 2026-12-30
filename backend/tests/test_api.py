import io
import os
import zipfile

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation

from backend.api.app import create_app
from backend.models import Rfp, RfpSlide, Template
from backend.store import InMemoryStore


@pytest.fixture
def env(tmp_path):
    store = InMemoryStore()
    app = create_app(store=store, upload_dir=str(tmp_path / "up"))
    return TestClient(app), store, tmp_path


def _pptx_bytes():
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Scope"
    s.placeholders[1].text = "Build a portal"
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


def _seed(store, approved=True):
    t = store.save_template(Template("", 1, "Std", "library", "approved" if approved else "draft", {"sections": ["A"]}))
    r = store.save_rfp(Rfp("", "My RFP", "portal", "draft", "ann", t.template_id, t.version,
                           [RfpSlide(1, "Intro", "Hello\nWorld", "n")]))
    return t, r


def test_upload_pptx_returns_normalized_doc(env):
    c, _, tmp = env
    r = c.post("/uploads", files={"file": ("req.pptx", _pptx_bytes())})
    assert r.status_code == 200
    body = r.json()
    assert body["kind"] == "pptx"
    assert any("portal" in s["text"] for s in body["sections"])
    stored = os.listdir(tmp / "up")
    assert len(stored) == 1 and stored[0].endswith(".pptx")


def test_upload_filename_never_forms_path(env):
    c, _, tmp = env
    r = c.post("/uploads", files={"file": ("../../evil.pptx", _pptx_bytes())})
    assert r.status_code == 200
    assert "evil" not in " ".join(os.listdir(tmp / "up"))
    assert not (tmp / "evil.pptx").exists()


def test_upload_rejects_bad_content_and_type(env):
    c, _, _ = env
    assert c.post("/uploads", files={"file": ("a.pdf", b"not pdf")}).status_code == 400
    assert c.post("/uploads", files={"file": ("a.exe", b"MZ")}).status_code == 400


def test_upload_rejects_oversize(tmp_path):
    app = create_app(store=InMemoryStore(), upload_dir=str(tmp_path), max_upload_bytes=10)
    r = TestClient(app).post("/uploads", files={"file": ("a.pdf", b"%PDF-" + b"x" * 100)})
    assert r.status_code == 413


def test_upload_unparseable_is_422_and_file_removed(env):
    c, _, tmp = env
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("ppt/presentation.xml", "<x/>")
    r = c.post("/uploads", files={"file": ("a.pptx", bad.getvalue())})
    assert r.status_code == 422
    assert not os.path.isdir(tmp / "up") or os.listdir(tmp / "up") == []


def test_list_templates(env):
    c, store, _ = env
    assert c.get("/templates").json() == []
    t, _ = _seed(store)
    out = c.get("/templates").json()
    assert len(out) == 1 and out[0]["template_id"] == t.template_id and out[0]["status"] == "approved"


def test_finalize_success_and_provenance(env):
    c, store, _ = env
    t, r = _seed(store)
    res = c.post(f"/rfps/{r.rfp_id}/finalize", json={"finalized_by": "ann"})
    assert res.status_code == 200
    j = res.json()
    assert j["status"] == "final" and j["template_id"] == t.template_id and j["template_version"] == 1


def test_finalize_requires_named_human(env):
    c, store, _ = env
    _, r = _seed(store)
    assert c.post(f"/rfps/{r.rfp_id}/finalize", json={"finalized_by": " "}).status_code == 400
    assert c.post(f"/rfps/{r.rfp_id}/finalize", json={}).status_code == 422


def test_finalize_unapproved_template_is_400(env):
    c, store, _ = env
    _, r = _seed(store, approved=False)
    assert c.post(f"/rfps/{r.rfp_id}/finalize", json={"finalized_by": "ann"}).status_code == 400


def test_finalize_unknown_is_404_and_no_auto_finalize(env):
    c, store, _ = env
    assert c.post("/rfps/nope/finalize", json={"finalized_by": "ann"}).status_code == 404
    _, r = _seed(store)
    c.get(f"/rfps/{r.rfp_id}/export?format=pptx")
    assert store.rfps_for_template(r.template_id)[0].status == "draft"


def test_export_pptx(env):
    c, store, _ = env
    _, r = _seed(store)
    res = c.get(f"/rfps/{r.rfp_id}/export?format=pptx")
    assert res.status_code == 200
    prs = Presentation(io.BytesIO(res.content))
    assert prs.slides[0].shapes.title.text == "Intro"


def test_export_docx(env):
    c, store, _ = env
    _, r = _seed(store)
    res = c.get(f"/rfps/{r.rfp_id}/export?format=docx")
    assert res.status_code == 200
    assert res.content.startswith(b"PK")


@pytest.mark.parametrize("fmt", ["pdf", "png"])
def test_export_pdf_png_503_when_soffice_missing(env, monkeypatch, fmt):
    monkeypatch.setattr("shutil.which", lambda *_: None)
    c, store, _ = env
    _, r = _seed(store)
    res = c.get(f"/rfps/{r.rfp_id}/export?format={fmt}")
    assert res.status_code == 503
    assert "LibreOffice" in res.json()["detail"]


def test_export_bad_format_and_unknown_rfp(env):
    c, store, _ = env
    _, r = _seed(store)
    assert c.get(f"/rfps/{r.rfp_id}/export?format=exe").status_code == 400
    assert c.get("/rfps/nope/export?format=pptx").status_code == 404


def test_list_templates_returns_latest_version_of_each_template(env):
    c, store, _ = env
    t, _ = _seed(store)
    store.new_template_version(t.template_id, name="Std v2")
    other = store.save_template(Template("", 1, "Alpha", "ai", "draft", {"sections": []}))
    out = [(x["template_id"], x["version"], x["name"], x["status"]) for x in c.get("/templates").json()]
    assert out == [(other.template_id, 1, "Alpha", "draft"), (t.template_id, 2, "Std v2", "approved")]


class PublicOnlyStore:
    """Exposes only the public Store API, so routes cannot reach private fields."""

    _PUBLIC = frozenset({
        "save_template", "new_template_version", "approve_template", "save_rfp", "finalize_rfp",
        "rfps_for_template", "template_for_rfp", "get_rfp", "list_templates", "list_rfps",
    })

    def __init__(self):
        self._inner = InMemoryStore()

    def __getattr__(self, name):
        if name not in self._PUBLIC:
            raise AttributeError(name)
        return getattr(self._inner, name)


def test_routes_use_only_public_store_api(tmp_path):
    store = PublicOnlyStore()
    c = TestClient(create_app(store=store, upload_dir=str(tmp_path / "up")))
    t, r = _seed(store)
    assert [x["template_id"] for x in c.get("/templates").json()] == [t.template_id]
    res = c.get(f"/rfps/{r.rfp_id}/export?format=pptx")
    assert res.status_code == 200
    assert Presentation(io.BytesIO(res.content)).slides[0].shapes.title.text == "Intro"
    assert c.get("/rfps/nope/export?format=pptx").status_code == 404
    assert c.post(f"/rfps/{r.rfp_id}/finalize", json={"finalized_by": "ann"}).json()["status"] == "final"
