import os

from backend.models import NormalizedDoc, Section


class PptxParser:
    def parse(self, path: str) -> NormalizedDoc:
        from pptx import Presentation

        prs = Presentation(path)
        sections = []
        for i, slide in enumerate(prs.slides, 1):
            title_shape = slide.shapes.title
            title = title_shape.text_frame.text.strip() if title_shape is not None else ""
            parts = []
            for shape in slide.shapes:
                if shape is title_shape or not shape.has_text_frame:
                    continue
                if shape.text_frame.text.strip():
                    parts.append(shape.text_frame.text.strip())
            sections.append(Section(title or f"Slide {i}", "\n".join(parts), f"slide {i}"))
        return NormalizedDoc(os.path.basename(path), "pptx", sections)


class DocxParser:
    def parse(self, path: str) -> NormalizedDoc:
        from docx import Document

        sections: list[Section] = []
        title, lines = "", []

        def flush():
            if title or lines:
                n = len(sections) + 1
                sections.append(Section(title or f"Section {n}", "\n".join(lines), f"section {n}"))

        for p in Document(path).paragraphs:
            text = p.text.strip()
            if not text:
                continue
            if (p.style.name or "").startswith(("Heading", "Title")):
                flush()
                title, lines = text, []
            else:
                lines.append(text)
        flush()
        return NormalizedDoc(os.path.basename(path), "docx", sections)


class PdfParser:
    def parse(self, path: str) -> NormalizedDoc:
        from pypdf import PdfReader

        sections = []
        for i, page in enumerate(PdfReader(path).pages, 1):
            text = (page.extract_text() or "").strip()
            sections.append(Section(f"Page {i}", text, f"page {i}"))
        return NormalizedDoc(os.path.basename(path), "pdf", sections)


_PARSERS = {".pptx": PptxParser, ".docx": DocxParser, ".pdf": PdfParser}
_LEGACY = {".ppt", ".doc"}


def parse_file(path: str) -> NormalizedDoc:
    ext = os.path.splitext(path)[1].lower()
    if ext in _LEGACY:
        raise NotImplementedError(
            f"Legacy {ext} is not parsed directly; convert it first with LibreOffice: "
            f"soffice --headless --convert-to {ext}x <file>"
        )
    if ext not in _PARSERS:
        raise ValueError(f"Unsupported file type: {ext or 'none'}")
    return _PARSERS[ext]().parse(path)
