# Plan: frontend slice (React + Vite in `frontend/`) with the HTTP endpoints it needs

Spec: `docs/specs/rfp-assistant.md` (approved). The user asked (2026-12-20) to plan a React + Vite frontend in `frontend/`, to be tested against the mock backend. Everything still runs on the mocks; real providers come later.

## Findings that shape the plan
- No frontend exists. The drafting service (summarize, suggest templates, draft, chat) is not exposed over HTTP, so a UI has nothing to call: this slice adds those endpoints first.
- Toolchain must work on this machine's **Node 20.20.2**. The newest Vitest/jsdom/jest-dom require Node 22+, so versions are pinned (verified by installing, testing and building on both ext4 and the `/mnt/c` drive): `vite ^8.0.0`, `@vitejs/plugin-react ^6.0.0`, `vitest ^4.1.0`, `jsdom ^27.4.0`, `@testing-library/react ^16.3.0`, `@testing-library/user-event ^14.6.0`, `@testing-library/jest-dom 6.6.3` (exact), `typescript ^5.9.0`, `react`/`react-dom ^19.1.0`, `@types/react`/`@types/react-dom ^19.1.0`, `@types/node ^20.19.0`.
- Browser to API: Vite dev **proxy** `/api` to `http://127.0.0.1:8000` (path prefix stripped). No CORS surface is added to the backend.
- Template upload (spec FR4c) needs a PPTX-to-template parser that does not exist; the UI shows it as "not supported yet". Not hidden.
- Human final call: no auto-finalize anywhere; finalize and AI-template approval each need a typed name and an explicit action.

## Tasks (disjoint file ownership; contract in `sdd/briefs3/_shared-contract.md`)
Wave 1
- **F0 backend drafting API** (high, opus): `backend/api/app.py`, `backend/api/drafting_routes.py`, `backend/api/dev.py`, `backend/tests/test_drafting_api.py`.
- **F1 frontend scaffold + API client** (medium): everything in `frontend/` except `src/main.tsx`, `src/App.tsx`, `src/App.test.tsx`, `src/components/*`.
Wave 2 (after F1; parallel)
- **F2 requirements panel** (medium): `frontend/src/components/RequirementsPanel.tsx` + test.
- **F3 template picker** (medium): `frontend/src/components/TemplatePicker.tsx` + test.
- **F4 deck preview + chat** (medium): `frontend/src/components/DeckPreview.tsx`, `ChatPanel.tsx` + tests.
- **F5 finalize panel** (medium): `frontend/src/components/FinalizePanel.tsx` + test (approve AI template, finalize, export links).
Wave 3
- **F6 app shell** (medium): `frontend/src/main.tsx`, `src/App.tsx`, `src/App.test.tsx`; first full `vite build`.
- **F7 tooling and docs** (low): `pyproject.toml` (declare uvicorn), `README.md` (run backend + frontend, zsh quoting, honest status).

## Order and checks
F0 and F1 first, then F2-F5, then F6 and F7. Independent review of every task; failures are fixed through an agent and re-reviewed (a FAIL receipt is never recorded). Final validation on the merged tree: backend `pytest`, frontend `npm test`, `tsc --noEmit`, `vite build`, and a live check of both servers through the proxy with the sample data.

## Definition of done
Tests first; every suite green; each task independently reviewed PASS; the user can run backend + frontend locally and click through upload, summary, template choice, draft, chat, approve, finalize and export (PDF/PNG only where LibreOffice is installed).
