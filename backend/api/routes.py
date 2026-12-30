"""HTTP routes. No route finalizes an RFP except the explicit finalize endpoint."""
import dataclasses
import os
import shutil
import tempfile

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from backend.export.convert import ExportToolMissing, to_docx, to_pdf, to_png_zip
from backend.export.pptx_builder import build_pptx
from backend.ingest import parse_file, save_upload, validate_upload
from backend.store import Store

_MEDIA = {
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "png": "application/zip",  # one PNG per slide, zipped
}
_SUFFIX = {"png": "zip"}


class FinalizeBody(BaseModel):
    finalized_by: str


def _get_rfp(store: Store, rfp_id: str):
    try:
        return store.get_rfp(rfp_id)
    except KeyError:
        raise HTTPException(404, f"rfp {rfp_id} not found") from None


def build_router(store: Store, upload_dir: str, max_upload_bytes: int) -> APIRouter:
    router = APIRouter()

    @router.post("/uploads")
    async def upload(file: UploadFile):
        data = await file.read(max_upload_bytes + 1)
        if len(data) > max_upload_bytes:
            raise HTTPException(413, f"File exceeds max size of {max_upload_bytes} bytes")
        try:
            kind = validate_upload(file.filename or "", data, max_upload_bytes)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        path = save_upload(data, upload_dir, kind)  # generated name; client filename never used
        try:
            doc = parse_file(path)
        except Exception:
            os.remove(path)
            raise HTTPException(422, "Could not parse the uploaded document") from None
        doc.filename = os.path.basename(file.filename or "").replace("\\", "/").split("/")[-1]
        return dataclasses.asdict(doc)

    @router.get("/templates")
    def templates():
        return [dataclasses.asdict(t) for t in store.list_templates()]

    @router.post("/rfps/{rfp_id}/finalize")
    def finalize(rfp_id: str, body: FinalizeBody):
        try:
            return dataclasses.asdict(store.finalize_rfp(rfp_id, body.finalized_by))
        except KeyError:
            raise HTTPException(404, f"rfp {rfp_id} not found") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @router.get("/rfps/{rfp_id}/export")
    def export(rfp_id: str, format: str = Query(...)):
        if format not in _MEDIA:
            raise HTTPException(400, f"Unsupported format: {format}")
        rfp = _get_rfp(store, rfp_id)
        layout = None
        if rfp.template_id is not None:
            ref = store.template_for_rfp(rfp_id).layout_file_ref
            layout = ref if ref and os.path.isfile(ref) else None
        work = tempfile.mkdtemp(prefix="rfp_export_")
        try:
            out = os.path.join(work, "deck.pptx" if format != "docx" else "deck.docx")
            if format == "docx":
                to_docx(rfp, out)
            else:
                build_pptx(rfp, out, layout)
                if format == "pdf":
                    out = to_pdf(out, work)
                elif format == "png":
                    out = to_png_zip(out, work)
            with open(out, "rb") as f:
                content = f.read()
        except ExportToolMissing as e:
            raise HTTPException(503, str(e)) from None
        finally:
            shutil.rmtree(work, ignore_errors=True)
        name = f"rfp-{rfp.rfp_id}.{_SUFFIX.get(format, format)}"
        return Response(content, media_type=_MEDIA[format],
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return router
