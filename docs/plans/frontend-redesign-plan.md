# Plan: guided-workflow redesign + dashboard + citations + direct editing

Spec: `docs/specs/rfp-assistant.md` + `docs/specs/rfp-assistant-addendum-1.md` (approved by the user with this plan, 2026-12-21). Design: `docs/design/frontend-direction.md` and the image next to it. Contract: `sdd/briefs4/_shared-contract.md`.
The user chose direction 2 (Guided workflow) and all three extras (citations panel, RFP list and dashboard, direct slide editing).

## What changes underneath
The dashboard and statuses need backend support that does not exist: an RFP list, timestamps, an `in_review` state, a way to edit slides directly, and structured citations. While the store is open, the plan also closes the top open gap from the last slice: one server-side blank-name rule used by every human action, with approver/finalizer/timestamps recorded (the audit trail), and the 500 on deeply nested JSON.

## Tasks (disjoint file ownership)
Backend
- **B1 store and models** (high, opus): `backend/models.py`, `backend/store.py`, `backend/tests/test_store.py`.
- **B2 API endpoints + hardening** (high, opus; after B1 is reviewed): `backend/api/app.py`, `backend/api/drafting_routes.py`, `backend/tests/test_drafting_api.py`, `backend/tests/test_rfp_api.py`.
Frontend
- **G0 API types/client, name rule, router** (medium): `frontend/src/api/{types,client,client.test}.ts`, `frontend/src/test/fakeApi.ts`, `frontend/src/lib/names{,.test}.ts`, `frontend/src/router{,.test}.ts`.
- **G1 design system + shell** (medium): `frontend/src/styles.css`, `components/AppShell`, `Stepper`, `StatusBadge` (+ tests).
- **G2 dashboard and lists** (medium; after G0+G1): `frontend/src/pages/{Dashboard,RfpList,TemplateLibrary}` (+ tests).
- **G3 slide strip, editor, draft workspace** (medium; after G0+G1): `components/{SlideStrip,SlideEditor,DraftWorkspace}` (+ tests).
- **G4 citations panel** (medium; after G0+G1): `components/CitationsPanel` (+ test).
- **G5 app wiring** (medium; after G2-G4): `App.tsx`, `App.test.tsx`, `main.tsx`, `pages/WorkflowPage`, `components/ReviewBar`, `components/FinalizePanel` (+ tests).
- **G6 docs** (low; last): `README.md`.

## Order
Wave 1: B1, G0, G1. Wave 2: B2, G2, G3, G4. Wave 3: G5, then G6. At most 2 sonnet workers at a time (the configured cap); opus tasks run alongside. Every task gets an independent review; a failed review is never recorded: it is fixed through an agent, then a fresh reviewer re-reviews. Final validation on the merged tree: backend and frontend suites, `tsc`, `vite build`, both real servers with the whole flow driven through the proxy (including send for review, direct edit, citations, approve, finalize), then integration.

## Honest limits that stay
Mock AI and in-memory data; no login (names are labels); no template upload; PDF/PNG export needs LibreOffice; no real-browser testing by the project team yet (jsdom + API-level checks only); "Settings", a separate "Past RFPs" page and the slide canvas (design 3) and requirement coverage (design 4) are not built.

## Budget
The estimate is about 330k tokens for implementation plus reviews, and fix cycles will add to it, so the plan needs a higher token ceiling than the current 500k (estimates are heuristics, since the host exposes no real telemetry).
