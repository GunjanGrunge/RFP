import os
import zipfile

import pytest
from docx import Document
from pptx import Presentation

from backend.ingest.parsers import DocxParser, PdfParser, PptxParser, parse_file
from backend.ingest.upload import save_upload, validate_upload


def make_pptx(path):
    prs = Presentation()
    for title, body in [("Scope", "Build a portal"), ("Constraints", "Budget 1M")]:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = body
    prs.save(str(path))


def make_docx(path):
    d = Document()
    d.add_heading("Scope", level=1)
    d.add_paragraph("Build a portal")
    d.add_heading("Constraints", level=1)
    d.add_paragraph("Budget 1M")
    d.save(str(path))


def make_pdf(path, pages=("Scope Build a portal", "Constraints Budget 1M")):
    objs = []
    n = len(pages)
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>")
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, text in enumerate(pages):
        content = f"BT /F1 12 Tf 50 700 Td ({text}) Tj ET"
        objs.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>"
        )
        objs.append(f"<< /Length {len(content)} >>\nstream\n{content}\nendstream")
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(out)


def test_pptx_parses_to_sections(tmp_path):
    p = tmp_path / "r.pptx"
    make_pptx(p)
    doc = PptxParser().parse(str(p))
    assert doc.kind == "pptx" and doc.filename == "r.pptx"
    assert [s.title for s in doc.sections] == ["Scope", "Constraints"]
    assert "Build a portal" in doc.sections[0].text
    assert [s.source_ref for s in doc.sections] == ["slide 1", "slide 2"]


def test_docx_parses_to_sections(tmp_path):
    p = tmp_path / "r.docx"
    make_docx(p)
    doc = DocxParser().parse(str(p))
    assert doc.kind == "docx"
    assert [s.title for s in doc.sections] == ["Scope", "Constraints"]
    assert "Budget 1M" in doc.sections[1].text
    assert doc.sections[0].source_ref == "section 1"


def test_pdf_parses_one_section_per_page(tmp_path):
    p = tmp_path / "r.pdf"
    make_pdf(p)
    doc = PdfParser().parse(str(p))
    assert doc.kind == "pdf"
    assert [s.source_ref for s in doc.sections] == ["page 1", "page 2"]
    assert "Build a portal" in doc.sections[0].text


def test_parse_file_dispatches_and_rejects_legacy(tmp_path):
    p = tmp_path / "r.pptx"
    make_pptx(p)
    assert parse_file(str(p)).kind == "pptx"
    for name in ("old.ppt", "old.doc"):
        with pytest.raises(NotImplementedError, match="LibreOffice"):
            parse_file(str(tmp_path / name))
    with pytest.raises(ValueError):
        parse_file(str(tmp_path / "x.txt"))


def test_validate_accepts_each_type(tmp_path):
    for name, mk in [("a.pptx", make_pptx), ("a.docx", make_docx), ("a.pdf", make_pdf)]:
        p = tmp_path / name
        mk(p)
        assert validate_upload(name, p.read_bytes(), 10_000_000) == name.split(".")[1]


def test_validate_rejects_oversize(tmp_path):
    p = tmp_path / "a.pdf"
    make_pdf(p)
    with pytest.raises(ValueError, match="size"):
        validate_upload("a.pdf", p.read_bytes(), 10)


def test_validate_rejects_wrong_content(tmp_path):
    with pytest.raises(ValueError):
        validate_upload("a.pdf", b"not a pdf at all", 1000)
    with pytest.raises(ValueError):
        validate_upload("a.pptx", b"%PDF-1.4 fake", 1000)
    with pytest.raises(ValueError):
        validate_upload("a.exe", b"MZ", 1000)
    # docx content renamed to pptx: zip is fine but inner part is wrong
    d = tmp_path / "a.docx"
    make_docx(d)
    with pytest.raises(ValueError):
        validate_upload("a.pptx", d.read_bytes(), 10_000_000)
    # arbitrary zip
    z = tmp_path / "z.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("hello.txt", "x")
    with pytest.raises(ValueError):
        validate_upload("a.docx", z.read_bytes(), 10_000_000)


def test_save_upload_uses_generated_name_inside_dest(tmp_path):
    dest = tmp_path / "uploads"
    path = save_upload(b"%PDF-1.4", str(dest), "pdf")
    assert os.path.dirname(os.path.realpath(path)) == os.path.realpath(dest)
    assert path.endswith(".pdf")
    assert open(path, "rb").read() == b"%PDF-1.4"
    assert save_upload(b"x", str(dest), "pdf") != path


def test_save_upload_ignores_hostile_extension(tmp_path):
    dest = tmp_path / "uploads"
    path = save_upload(b"x", str(dest), "../../evil")
    assert os.path.dirname(os.path.realpath(path)) == os.path.realpath(dest)
    assert ".." not in os.path.basename(path)
