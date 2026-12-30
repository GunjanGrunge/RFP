# RFP Assistant

A web app that drafts a Request for Proposal as a slide deck from an uploaded requirements document. It learns from previously prepared RFPs and their templates. A person makes every final decision.

The full specification is in [docs/specs/rfp-assistant.md](docs/specs/rfp-assistant.md).

## Install

Requires Python 3.11 or newer. Run these from the project root:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

The quotes are needed in zsh, which otherwise treats `[dev]` as a glob pattern.

## Run the app locally

You need two terminals. The frontend needs Node 20.19 or newer (Node 20.20 is what this project was built and tested with). The frontend toolchain versions are pinned to ones that work on Node 20.

Terminal 1, backend (from the project root, with the virtualenv active):

```bash
python -m uvicorn --factory backend.api.dev:create_dev_app --port 8000 --reload --reload-dir backend
```

Terminal 2, frontend:

```bash
cd frontend && npm install && npm run dev
```

Open the `http://localhost:5173` URL that Vite prints. Vite proxies `/api` to the backend on `127.0.0.1:8000`.

### Windows and WSL

- Run both servers inside WSL (the backend and `npm run dev` in two WSL terminals), with the project in the WSL file system if you can. Mixing a Windows Node with a WSL Python, or the reverse, is the usual cause of odd failures.
- Activate the virtualenv with `. .venv/bin/activate` in WSL. In native Windows PowerShell the script is `.venv\Scripts\Activate.ps1` instead, and `python3` is usually just `python`.
- File watching is slow or unreliable on Windows drives mounted in WSL, which is why the backend command watches only `backend` (`--reload-dir backend`).

## Using the app

Routes are hash-based, so they work without server configuration:

| Route | Page |
| --- | --- |
| `#/` | Dashboard: counts and recent RFPs |
| `#/rfps` | All RFPs, newest first |
| `#/templates` | Template library (read-only) |
| `#/approvals` | RFPs waiting in review |
| `#/new` | Start a new RFP |
| `#/rfp/<id>` | Open one RFP in the workflow |

An RFP has one of three statuses: **Draft**, **In review** and **Approved**. Approved is the final state (`final` in the API).

The guided workflow has five steps:

1. **Upload requirements**: upload a `.pptx`, `.docx` or `.pdf`.
2. **Review summary**: check and edit the summary.
3. **Select template**: choose an existing template or the AI-proposed one. Nothing is preselected.
4. **Draft and refine**: enter your name to start the draft. A slide strip lets you pick a slide and edit its title and body directly, or ask for changes in the chat. A citations panel shows which past RFPs a slide was based on, or marks it as model-generated. A draft can be sent for review (with a typed name) and returned to draft by a person.
5. **Approve and export**: approve the AI template if you used one, then give final approval with a typed name. Export the deck as PPTX, DOCX, PDF or PNG.

Only a draft can be edited or chatted with. An RFP in review or approved is read-only; final approval works from Draft or In review.

## API summary

New endpoints (the full list is in `backend/api/`):

- `GET /rfps?status=draft|in_review|final&order=recent|id`: list summaries (default newest first).
- `POST /rfps/{id}/submit-for-review` with `{submitted_by}` and `POST /rfps/{id}/return-to-draft` with `{returned_by}`.
- `PATCH /rfps/{id}/slides/{position}` with `{title?, body?}`: direct edit, draft only; notes are never changed.
- `GET /rfps/{id}/citations`: per slide, the cited past RFPs (`rfp_id`, title, template name, excerpt) or `model_generated`.
- `GET /templates`: all templates with status and approval details.
- `POST /rfps/{id}/finalize` with `{finalized_by}`: allowed from draft or in review.

Errors are `{"detail": ...}`. Validation errors (422) do not echo the input, and JSON bodies over 6 MB get a 413.

## What is recorded

Each RFP records `created_by`, `created_at`, `updated_at`, and, when they happen, `submitted_by` / `submitted_at` and `finalized_by` / `finalized_at`. Each template records `created_at` and, once approved, `approved_by` / `approved_at`. Each edited slide is flagged `edited`.

There is no login. Every name is an unverified label typed by the person. One rule decides whether a name is blank, on both the server and the client: after removing whitespace, control, zero-width, format, combining and other invisible characters (including the blank-looking Hangul and Braille fillers), nothing may be left. The server also rejects names longer than 200 characters and names containing control characters, line separators, bidi controls or lone surrogates (a 400 with a clear message). Names used for approving, finalizing, sending for review and returning to draft are trimmed before they are stored; the name that started an RFP (`created_by`) is stored exactly as sent.

## Run tests

Backend, from the project root:

```bash
python -m pytest backend/tests -q
```

Frontend, from `frontend/`:

```bash
npm test
npx tsc --noEmit
npm run build
```

`npm run build` also runs the TypeScript check before bundling.

## Current limits

- **Mock AI**: summaries, template proposals and slide text come from fixed rules, not a language model.
- **Data is in memory**: everything is lost when the backend restarts. The dev app seeds three sample templates and six fictional past RFPs.
- **Template upload is not supported yet**: the option is shown but disabled.
- **Export**: PDF and PNG need LibreOffice (`soffice`) on your `PATH`. PNG also needs `pymupdf` (a declared dependency) or `pdftoppm`. PPTX and DOCX need neither.
- **No login**: names (creator, reviewer, approver, finalizer) are recorded but not verified, so the record is a label, not proof of identity. The seeded sample templates have no approver recorded.
- **Settings and a separate Past RFPs page are not built.** The slide canvas and requirement coverage views are also not built.
- **Search index is built at startup**: RFPs finalized while the app runs cannot be retrieved as past examples until the backend restarts.
- **Providers**: real LLM, embedding and vector providers plug in later behind `LlmClient`, `Embedder` and `VectorStore` (`backend/llm/base.py`, `backend/vector/base.py`).
- **Testing**: the frontend is tested in jsdom with a fake API, and the backend through API calls. The project has not yet been tested by hand in a real browser.

## Troubleshooting

- **502 or a failed request from `/api`**: the backend is not running, or it is on a port other than 8000. Start it with the command above, or change the proxy target in `frontend/vite.config.ts`.
- **Port already in use**: stop the old process, or start the backend on another port (`--port 8001`) and update the proxy target to match. Vite picks the next free port by itself and prints it.
- **Node version errors from `npm install` or `npm test`**: check `node --version`. You need 20.19 or newer; the pinned toolchain is not meant for Node 18.
- **`pip install` fails on `[dev]` in zsh**: keep the quotes around `".[dev]"`.

## Backend-first development with offline model calls

Run the dev server above, then open http://127.0.0.1:8000/docs. The application
uses a local HTTP mock transport for model calls. It serializes requests and
validates responses in process. No credentials, network connection or separate
model server are needed. The private JSON messages are application-specific.

Try this sequence in Swagger UI against port 8000 (the Vite proxy adds /api).

1. POST /requirements/summarize with the JSON below, or pass the result of
   POST /uploads. Edit the returned summary before the next calls.

   ```json
   {"filename":"cloud.docx","kind":"docx","sections":[{"title":"Cloud","text":"Migrate reporting.","source_ref":"1"}]}
   ```

2. POST /approach/suggest with the summary. The response contains steps,
   source ("model-generated") and related_rfp_ids. Related IDs are retrieval
   matches, not evidence for individual claims. This call saves nothing.
3. POST /templates/suggest with the same summary. Let the author choose.
4. POST /rfps/draft with summary, template_id, version, created_by and an
   optional approach string (up to 5000 characters). Send the author's edited
   steps as newline-separated text. For a new AI template include ai_proposal
   from the suggestion's ai_proposed field. Omitting approach keeps the original
   workflow. The approach guides generation and is not stored separately.
5. POST /rfps/{rfp_id}/chat with {"instruction":"rename slide 1 to Pilot"}.
   Only drafts accept edits. Review the actual citations at GET /rfps/{rfp_id}/citations.

For an executable example see backend/tests/test_offline_workflow.py.
To switch models, implement backend.llm.base.LlmClient and pass the instance
to create_app(llm=provider). Keep credentials server-side. A real adapter needs
its own provider-specific request mapping, timeout handling, validated slide
content and server-verified source references. Retrieval is independently
configurable through DraftingService. The dev store is still in memory.
