# Spec: RFP Assistant

Status: APPROVED by the user (2026-12-20). Phase: design.

## 1. Goal
A web app that helps a user produce a complete Request for Proposal as a slide deck. It learns from previously prepared RFPs and their templates, drafts content from an uploaded requirements document, and refines the deck through a chat. A human makes every final decision.

## 2. Users and tenancy
- Single organization. All users share one library of past RFPs and templates.
- No per-user isolation in v1. Authentication is out of scope for the design phase; the data model keeps a `created_by` field so auth can be added later.

## 3. Functional requirements

### FR1 RFP library
- Every completed RFP is stored with a unique, immutable `rfp_id` (UUID).
- Each RFP stores: metadata (title, date, use case, author), extracted full text per slide, the slide structure, the `template_id` used, and the final exported file.
- Slide and section text is embedded and indexed in a vector database for similarity search.

### FR2 Template library
- Every template has a unique `template_id` and a version.
- A template captures **structure and layout**: slide order, section titles, per-section guidance prompts, and the visual layout (master slides, placeholders, theme).
- Provenance: each RFP records exactly which `template_id` and version produced it, and each template can list the RFPs that used it.
- Templates come from three sources: existing library, user upload (PPTX or an example slide), or an AI-proposed template (flagged as AI-proposed until a human approves it and saves it to the library).

### FR3 Requirements upload
- User uploads a requirements document in PPT/PPTX, PDF, or DOC/DOCX.
- The system extracts text and structure, then summarizes the use case, scope, constraints and evaluation needs. The user can correct the summary before drafting.

### FR4 Template selection
- After reading the requirements, the assistant offers: (a) the best-matching existing templates, ranked from historical RFPs on similar use cases; (b) an AI-proposed template; (c) a prompt to upload a template or example slide.
- The user picks one. The assistant never silently chooses.

### FR5 Drafting
- The assistant drafts a complete RFP deck on the chosen template, one section per slide set, using the requirements and relevant passages retrieved from similar past RFPs.
- Past content is cited by `rfp_id` in the draft's side notes so the user can see where suggestions came from.

### FR6 Chat refinement
- A chatbot takes user instructions, edits the deck, and answers questions. It proactively suggests improvements ("a stronger proposal would add...") based on history and general RFP practice.
- Each edit is reviewable. The user can accept, reject or undo.

### FR7 Human final approval
- Only a human can mark a deck final. Finalizing stores it in the library (FR1) with its template provenance (FR2).

### FR8 Export / download
- A finished or in-progress deck can be downloaded as **PPTX, PDF, DOCX, or image** (PNG per slide, zipped).

## 4. Non-functional requirements
- Uploads: size and type limits, virus-scan hook, files stored outside the web root.
- Generated content must be traceable: every AI suggestion shows its source (past `rfp_id`) or is labeled as model-generated.
- Reproducibility: re-opening a stored RFP renders the same deck.
- LLM and embedding providers sit behind an interface so they can be swapped.

## 5. Architecture (target)
- **Backend:** Python (FastAPI). Services: ingestion/parsing, embedding and retrieval, template service, draft/chat orchestration, export.
- **Data:** relational store (Postgres) for RFPs, templates, provenance and chat state; vector store (pgvector, Qdrant as alternative) for slide and section embeddings; object storage for uploads and exports.
- **Slides/export:** python-pptx for PPTX; LibreOffice headless for PDF and image conversion; python-docx for DOCX.
- **Frontend:** React chat UI with a slide preview pane and template picker.

## 6. Data model (summary)
- `rfp(rfp_id, title, use_case, template_id, template_version, status, created_by, created_at, final_file_ref)`
- `rfp_slide(rfp_id, position, title, body, notes, embedding)`
- `template(template_id, version, name, source[library|upload|ai], status[draft|approved], structure_json, layout_file_ref)`
- `chat_session(session_id, rfp_id, messages, edits)`

## 7. Out of scope (v1 design)
Authentication and roles, multi-tenant isolation, billing, real-time co-editing, production hosting.

## 8. Acceptance criteria
1. Uploading a PDF, DOCX or PPTX produces a requirements summary the user can edit.
2. The assistant offers ranked existing templates plus an upload and an AI-proposed option.
3. A drafted deck cites at least the source `rfp_id` for suggestions drawn from history.
4. Chat edits change the deck and can be undone.
5. A finalized RFP is stored with a unique `rfp_id` and its `template_id`/version; querying a template lists its RFPs.
6. Export works for PPTX, PDF, DOCX and PNG.
7. A deck cannot be finalized without an explicit human action.

## 9. Assumptions and risks
- Layout capture from arbitrary PPTX is lossy; v1 supports standard master slides and placeholders.
- Retrieval quality depends on enough stored RFPs. With an empty library the assistant falls back to AI-proposed templates and says so.
- DOCX/PDF output of a slide deck is a rendering of the slides, not a re-flowed document.
