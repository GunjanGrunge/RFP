# Plan: mock slice (local vector store, mock LLM, sample data, drafting service)

Spec: `docs/specs/rfp-assistant.md` (approved). The user directed (2026-12-20): create a sample local vector database and templates for testing; no real use cases yet; the real LLM and APIs integrate later and are mocked with sample responses now. Providers stay behind interfaces (spec NFR, CLAUDE.md invariant 4).

## Tasks (disjoint file ownership; interfaces in `sdd/briefs2/_shared-interface.md`)
- **M0 store extension and hardening** (high, opus): `backend/store.py`, `backend/api/routes.py`, `backend/tests/test_store.py`, `backend/tests/test_api.py`. Adds public `get_rfp`, `list_templates`, `list_rfps`; removes T4's private-field fallback; closes the T1fix review's test gaps.
- **M1 vector store + embedder** (medium): `backend/vector/{__init__,base,hash_embedder,memory_store}.py`, `backend/tests/test_vector.py`.
- **M2 LLM interface + mock** (medium): `backend/llm/{__init__,base,mock}.py`, `backend/tests/test_llm.py`.
- **M3 sample templates and past RFPs** (low): `backend/samples/{__init__,templates,rfps,seed}.py`, `backend/tests/test_samples.py`.
- **M4 retrieval + drafting service** (medium, after M0-M3): `backend/services/{__init__,retrieval,drafting}.py`, `backend/tests/test_services.py`.
- **M5 tooling and docs** (low, after M4): `pyproject.toml`, `README.md` (declare pymupdf; document the mock slice truthfully).

## Order
Wave 1: M0, M1, M2, M3 in parallel. Wave 2: M4 and M5. Independent review of every task, then combined validation of the merged tree and integration.

## Definition of done
Tests first; `pytest backend/tests` green; independent review PASS per task; humans finalize (no auto-finalize); every AI suggestion cites a source `rfp_id` or is labelled model-generated.
