import shutil
import zipfile

import pytest
from docx import Document
from pptx import Presentation

from backend.export import convert, pptx_builder
from backend.models import Rfp, RfpSlide

HAS_SOFFICE = shutil.which("soffice") is not None
needs_soffice = pytest.mark.skipif(not HAS_SOFFICE, reason="soffice (LibreOffice) not installed")


@pytest.fixture
def rfp():
    return Rfp(
        rfp_id="r-1", title="Deck", use_case="demo", status="draft", created_by="u",
        slides=[
            RfpSlide(1, "Intro", "Line one\nLine two", "Speaker note one"),
            RfpSlide(2, "Scope", "Scope body", ""),
            RfpSlide(3, "Pricing", "Price body", "Note three"),
        ],
    )


def test_build_pptx_one_slide_per_rfp_slide_with_title_body_notes(rfp, tmp_path):
    out = pptx_builder.build_pptx(rfp, str(tmp_path / "d.pptx"))
    prs = Presentation(out)
    assert len(prs.slides) == 3
    s = prs.slides[0]
    assert s.shapes.title.text == "Intro"
    texts = [sh.text_frame.text for sh in s.shapes if sh.has_text_frame]
    assert any("Line one" in t and "Line two" in t for t in texts)
    assert s.notes_slide.notes_text_frame.text == "Speaker note one"
    assert prs.slides[2].shapes.title.text == "Pricing"


def test_build_pptx_orders_by_position(rfp, tmp_path):
    rfp.slides.reverse()
    prs = Presentation(pptx_builder.build_pptx(rfp, str(tmp_path / "d.pptx")))
    assert [s.shapes.title.text for s in prs.slides] == ["Intro", "Scope", "Pricing"]


def test_build_pptx_is_idempotent_in_structure(rfp, tmp_path):
    a = Presentation(pptx_builder.build_pptx(rfp, str(tmp_path / "a.pptx")))
    b = Presentation(pptx_builder.build_pptx(rfp, str(tmp_path / "b.pptx")))
    dump = lambda p: [(s.shapes.title.text, s.notes_slide.notes_text_frame.text) for s in p.slides]
    assert dump(a) == dump(b)


def test_build_pptx_with_layout_file_keeps_template_and_drops_its_slides(rfp, tmp_path):
    base = Presentation()
    base.slides.add_slide(base.slide_layouts[1]).shapes.title.text = "OLD"
    tpl = tmp_path / "tpl.pptx"
    base.save(str(tpl))
    prs = Presentation(pptx_builder.build_pptx(rfp, str(tmp_path / "d.pptx"), layout_file=str(tpl)))
    assert [s.shapes.title.text for s in prs.slides] == ["Intro", "Scope", "Pricing"]


def test_build_pptx_empty_deck(tmp_path):
    empty = Rfp(rfp_id="r", title="t", use_case="u", status="draft", created_by="u")
    prs = Presentation(pptx_builder.build_pptx(empty, str(tmp_path / "e.pptx")))
    assert len(prs.slides) == 0


def test_to_docx_contains_titles_body_notes(rfp, tmp_path):
    out = convert.to_docx(rfp, str(tmp_path / "d.docx"))
    doc = Document(out)
    text = "\n".join(p.text for p in doc.paragraphs)
    for expected in ["Intro", "Line one", "Line two", "Speaker note one", "Scope", "Price body", "Note three"]:
        assert expected in text
    headings = [p.text for p in doc.paragraphs if p.style.name.startswith("Heading")]
    assert "Intro" in headings and "Pricing" in headings


def test_missing_soffice_raises_clear_error(rfp, tmp_path, monkeypatch):
    monkeypatch.setattr(convert.shutil, "which", lambda name: None)
    p = pptx_builder.build_pptx(rfp, str(tmp_path / "d.pptx"))
    with pytest.raises(convert.ExportToolMissing, match="soffice"):
        convert.to_pdf(p, str(tmp_path / "out"))
    with pytest.raises(convert.ExportToolMissing, match="soffice"):
        convert.to_png_zip(p, str(tmp_path / "out"))


@needs_soffice
def test_to_pdf_has_one_page_per_slide(rfp, tmp_path):
    import pymupdf

    p = pptx_builder.build_pptx(rfp, str(tmp_path / "d.pptx"))
    pdf = convert.to_pdf(p, str(tmp_path / "out"))
    assert pdf.endswith(".pdf")
    assert len(pymupdf.open(pdf)) == 3


@needs_soffice
def test_to_png_zip_has_one_png_per_slide(rfp, tmp_path):
    p = pptx_builder.build_pptx(rfp, str(tmp_path / "d.pptx"))
    z = convert.to_png_zip(p, str(tmp_path / "out"))
    with zipfile.ZipFile(z) as zf:
        names = sorted(zf.namelist())
    assert len(names) == 3 and all(n.endswith(".png") for n in names)
