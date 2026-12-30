# Plan: RFP Assistant, first slice (backend foundation)

Spec: `docs/specs/rfp-assistant.md`. Status: APPROVED by the user (2026-12-20).

Scope of this plan: the backend foundation that the spec's invariants depend on. Retrieval, LLM drafting/chat and the React frontend are a later plan, because they depend on the LLM and vector-store provider choices.

## Shared interfaces (defined by T1, consumed by the rest)
- `backend/models.py`: dataclasses `Rfp`, `RfpSlide`, `Template`, `NormalizedDoc`, `Section`.
- `backend/store.py`: `Store` protocol with `save_rfp`, `finalize_rfp`, `save_template`, `rfps_for_template`, `template_for_rfp`. An in-memory implementation ships with it; Postgres comes later.
- `backend/ingest/base.py` (T2): `Parser` protocol `parse(path) -> NormalizedDoc`.

## Tasks (disjoint file ownership)

### T1 data model and store, risk high, complexity normal
Owns: `backend/__init__.py`, `backend/models.py`, `backend/store.py`, `backend/tests/test_store.py`
- UUID `rfp_id`/`template_id`, template versioning, `finalize_rfp` requires template id+version and an explicit human flag, AI templates stay `draft` until approved, provenance queries both directions.
- Skill: `template-provenance`.

### T2 requirements ingestion, risk medium, complexity normal
Owns: `backend/ingest/__init__.py`, `backend/ingest/base.py`, `backend/ingest/parsers.py`, `backend/ingest/upload.py`, `backend/tests/test_ingest.py`
- Upload validation (type by content, size limit), PPTX/DOCX/PDF parsers to `NormalizedDoc`. Depends on the `NormalizedDoc` shape in T1's `models.py`, which T2 reads but does not edit.
- Skill: `requirements-ingestion`.

### T3 deck export, risk medium, complexity normal
Owns: `backend/export/__init__.py`, `backend/export/pptx_builder.py`, `backend/export/convert.py`, `backend/tests/test_export.py`
- Build PPTX from a stored deck, convert to PDF/PNG with LibreOffice, render DOCX. Clear error if LibreOffice is missing.
- Skill: `deck-export`.

### T4 API surface, risk medium, complexity simple
Owns: `backend/api/__init__.py`, `backend/api/app.py`, `backend/api/routes.py`, `backend/tests/test_api.py`
- FastAPI routes for upload, finalize, template listing, and export download, wired to the interfaces above. Runs after T1-T3.

### T5 project tooling, risk low, complexity simple
Owns: `pyproject.toml`, `README.md`
- Dependencies (fastapi, python-pptx, python-docx, pytest), pytest config, short run instructions.

## Order
T1, T2, T3 and T5 run in parallel (T2 and T3 code against the T1 interface in this plan). T4 follows. Independent review of each task precedes integration; integration runs the whole `pytest` suite once on the combined diff.

## Definition of done
Every task: tests written first and passing, only owned files touched, a non-empty report written. Combined: `pytest` green on the merged tree.
