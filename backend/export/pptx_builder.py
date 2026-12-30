"""Build a PPTX from the stored slide model (the canonical form)."""
from __future__ import annotations

from pptx import Presentation

from backend.models import Rfp


def _clear_slides(prs: Presentation) -> None:
    """Drop slides from a template deck, keeping its masters and layouts."""
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        prs.part.drop_rel(sld_id.rId)
        sld_id_lst.remove(sld_id)


def _content_layout(prs: Presentation):
    layouts = prs.slide_layouts
    for layout in layouts:
        idxs = {p.placeholder_format.idx for p in layout.placeholders}
        if 0 in idxs and len(idxs) >= 2:
            return layout
    return layouts[1] if len(layouts) > 1 else layouts[0]


def build_pptx(rfp: Rfp, out_path: str, layout_file: str | None = None) -> str:
    prs = Presentation(layout_file) if layout_file else Presentation()
    if layout_file:
        _clear_slides(prs)
    layout = _content_layout(prs)
    for rs in sorted(rfp.slides, key=lambda s: s.position):
        slide = prs.slides.add_slide(layout)
        slide.shapes.title.text = rs.title
        body = next(
            (p for p in slide.placeholders if p.placeholder_format.idx != 0 and p.has_text_frame),
            None,
        )
        if body is not None:
            body.text_frame.text = rs.body
        if rs.notes:
            slide.notes_slide.notes_text_frame.text = rs.notes
    prs.save(out_path)
    return out_path
