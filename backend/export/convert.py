"""PDF, PNG (zip) and DOCX exports. PDF/PNG need LibreOffice (soffice)."""
from __future__ import annotations

import os
import shutil
import subprocess
import zipfile

from docx import Document

from backend.models import Rfp


class ExportToolMissing(RuntimeError):
    """A required external tool (soffice, PDF rasteriser) is not installed."""


def _soffice() -> str:
    exe = shutil.which("soffice") or shutil.which("libreoffice")
    if not exe:
        raise ExportToolMissing(
            "LibreOffice 'soffice' was not found on PATH; install LibreOffice to export PDF or PNG."
        )
    return exe


def to_pdf(pptx_path: str, out_dir: str) -> str:
    exe = _soffice()
    os.makedirs(out_dir, exist_ok=True)
    subprocess.run(
        [exe, "--headless", "--convert-to", "pdf", "--outdir", out_dir, pptx_path],
        check=True, capture_output=True, timeout=180,
    )
    pdf = os.path.join(out_dir, os.path.splitext(os.path.basename(pptx_path))[0] + ".pdf")
    if not os.path.exists(pdf):
        raise RuntimeError(f"soffice did not produce {pdf}")
    return pdf


def _render_pngs(pdf_path: str, png_dir: str) -> list[str]:
    os.makedirs(png_dir, exist_ok=True)
    try:
        import pymupdf
    except ImportError:
        pymupdf = None
    if pymupdf is not None:
        paths = []
        with pymupdf.open(pdf_path) as doc:
            for i, page in enumerate(doc, 1):
                p = os.path.join(png_dir, f"slide-{i:03d}.png")
                page.get_pixmap(dpi=110).save(p)
                paths.append(p)
        return paths
    exe = shutil.which("pdftoppm")
    if not exe:
        raise ExportToolMissing(
            "No PDF rasteriser found; install pymupdf or poppler-utils (pdftoppm) for PNG export."
        )
    subprocess.run([exe, "-png", "-r", "110", pdf_path, os.path.join(png_dir, "slide")],
                   check=True, capture_output=True, timeout=180)
    return sorted(os.path.join(png_dir, f) for f in os.listdir(png_dir) if f.endswith(".png"))


def to_png_zip(pptx_path: str, out_dir: str) -> str:
    pdf = to_pdf(pptx_path, out_dir)
    base = os.path.splitext(os.path.basename(pptx_path))[0]
    pngs = _render_pngs(pdf, os.path.join(out_dir, base + "_png"))
    zip_path = os.path.join(out_dir, base + "_slides.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in pngs:
            zf.write(p, os.path.basename(p))
    return zip_path


def to_docx(rfp: Rfp, out_path: str) -> str:
    doc = Document()
    doc.add_heading(rfp.title, level=0)
    for s in sorted(rfp.slides, key=lambda s: s.position):
        doc.add_heading(s.title, level=1)
        for line in s.body.splitlines() or [""]:
            doc.add_paragraph(line)
        if s.notes:
            p = doc.add_paragraph()
            p.add_run("Notes: ").bold = True
            p.add_run(s.notes).italic = True
    doc.save(out_path)
    return out_path
