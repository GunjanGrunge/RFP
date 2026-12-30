# Template upload: plan

Status: PROPOSED, not yet approved. No code has been written.

## 1. What the spec says
- FR2: templates come from three sources, one being "user upload (PPTX or an example slide)". A template captures structure (section titles, guidance prompts) and layout (master slides, placeholders, theme).
- FR4: the picker offers (c) a prompt to upload a template. The user picks; the assistant never silently chooses (CLAUDE.md invariant 6).
- NFR: uploads are size- and type-limited, have a virus-scan hook, and are stored outside the web root (invariant 5).
- Risk section: layout capture from arbitrary PPTX is lossy; v1 supports standard master slides and placeholders only.
- Addendum 1 lists "template upload" as out of scope for the redesign. This plan is the follow-up that lifts that exclusion; the addendum limits line must be updated when it ships.
- Provenance skill: an RFP pins template_id + version; a template edit makes a new version; a draft template cannot act as approved without a human.

## 2. What exists today
- `Template.layout_file_ref` exists but every seeded or AI template has `None`, so every export uses python-pptx's default blank design.
- `build_pptx(rfp, out, layout_file)` already opens a template PPTX, drops its slides, keeps masters/layouts, and fills one title + one body placeholder per slide. The export route (`routes.py`) passes `layout_file_ref` if the path is a file.
- `/uploads` accepts requirements documents (PPTX/DOCX/PDF, 25 MB, content-sniffed, generated filename, stored under a temp upload dir).
- The picker shows an upload radio, disabled.
- F0 protections: the draft route never accepts a `layout_file_ref` from the caller, never reuses an existing template id, rejects forged sources. These must keep holding (re-run the attack script).

## 3. Gaps found while reading (must be fixed by this work)
1. **Upload templates can be saved as approved.** `InMemoryStore.save_template` forces `draft` only for `source == "ai"`. An upload-sourced template would keep a caller-supplied `approved` status. Fix: force `draft` (and clear approval fields) for `upload` too. Only `approve_template` by a named human may approve.
2. **FinalizePanel only offers "Approve this template" for `source === "ai"`.** An uploaded draft template would block finalize with no way to approve it. Extend to `upload`.
3. **`layout_file_ref` is an absolute server path, trusted by the export route if it is a file.** Once users can cause files to be stored, a stored path is an attack surface. Store an opaque generated file name and resolve it against the template-files directory with a containment check (resolved path must stay inside the directory, no symlinks followed outside).
4. **The body-size middleware exempts only the exact path `/uploads`.** A new multipart route needs its own exemption and its own cap, or it will 413 at 6 MiB.
5. **`suggest_templates` offers approved templates only**, so a fresh upload (draft) will not appear in the choices. The upload response must be handed straight back to the picker as a selectable "your uploaded template" with a visible "needs approval before this RFP can be finalized" note.

## 4. Decisions proposed (please confirm or change)
| # | Decision | Reason |
|---|---|---|
| D1 | New route `POST /templates/upload` (multipart: `file`, `name`), separate from `/uploads` | Keeps requirements parsing and template storage apart; separate cap and exemption |
| D2 | PPTX only in v1 (`.potx` and `.pptm` rejected). "Example slide" = a one-slide PPTX | Spec risk section limits v1 to standard masters/placeholders; macros are refused |
| D3 | Uploaded template is created as `source="upload"`, `status="draft"`, version 1, new uuid; a human approves via the existing approve route | Same rule as AI templates; provenance skill |
| D4 | `structure` is derived from the PPTX: one section per slide that has a title (title + body text as the guidance prompt); if the file has no slides, one section per usable layout name | Gives the drafter section structure without asking the user to retype it |
| D5 | The upload route requires a named human (`uploaded_by`) and records it on the template as new field `created_by` | Audit trail consistency (AR2). NOTE: this adds a field to the reviewed model/store; see open question Q1 |
| D6 | Files live in a template-files directory (config, default under the temp dir, never the web root), named by generated uuid, content-addressed refs are opaque | Invariant 5 and gap 3 |
| D7 | A scan hook interface `scan_upload(data) -> None \| raises`; default is a no-op, documented | NFR "virus-scan hook"; no real scanner in v1 |
| D8 | Exported PPTX keeps the template's theme, masters and layouts; per slide we use one content layout (title + body), as today | Matches the risk section; richer per-slide layout choice is a later item |

## 5. Validation rules for an uploaded template (server side, in order)
1. Size <= 25 MB (existing cap) and name valid via `store.validate_name`-style rules (<= 200 chars, no control/bidi/lone surrogate).
2. Extension `.pptx` only; content must be a zip with `ppt/presentation.xml`.
3. Zip safety: reject if any member is encrypted, member count > 2000, total uncompressed size > 200 MB, or any member's compression ratio is absurd (zip bomb); reject path-traversal member names.
4. Reject macros and embedded executables: `ppt/vbaProject.bin`, any `*.bin` OLE object under `ppt/embeddings/` is stripped or the file is rejected (decision: reject, simplest and safest).
5. Reject external relationships (`TargetMode="External"`): remote images, linked OLE, hyperlinks to files are a data-leak and SSRF-style risk when LibreOffice renders.
6. Must open with python-pptx and have at least one slide layout with a title placeholder and a body placeholder; otherwise reject with a clear message ("this file has no usable title+body layout").
7. Scan hook runs before anything is written.
8. Write the file only after every check passes; if saving the template then fails, delete the file (no orphans, and no orphan template if the file write fails: write file first, then template, and clean up the file on failure).

## 6. Work breakdown (SIA tasks, each with an owned file set)
Order: U0 -> U1 -> (U2, U4 in parallel) -> U3 -> U5 -> combined validation.

- **U0 Contract** (`sdd/briefs5/_shared-contract.md`): endpoint shape, response, error codes, the opaque file ref, structure derivation, the new fields, and the exact UI states. Authoritative for U1-U5.
- **U1 Backend core.** Owned: `backend/ingest/template_pptx.py` (validation, safety checks, structure derivation, scan hook), `backend/store.py` and `backend/models.py` (force draft for upload, `created_by` on Template if Q1 = yes, template-files directory helper), their tests. Test-first. Proves: gap 1 closed (upload saved as approved comes back draft), validation matrix from section 5 (one fail-first test per rule, including a real zip bomb fixture and a macro fixture), structure derivation.
- **U2 API + export wiring.** Owned: `backend/api/app.py`, `backend/api/drafting_routes.py` (or a new `template_routes.py`), `backend/api/routes.py` (export containment), tests. Proves: route works; own size cap, exempt from the 6 MiB JSON cap; no caller-supplied path is ever stored; export resolves the ref with a containment check (a ref like `../../etc/passwd`, an absolute path, and a symlink out all fail safely and fall back to the default design, never 500); 404/400/413 messages; F0 attack script still 27/27; draft on an upload template works, finalize blocked until a named human approves.
- **U3 Exporter.** Owned: `backend/export/pptx_builder.py`, tests. Proves: with a real branded PPTX fixture (custom theme colours, two masters, extra layouts) the output keeps the theme and masters, drops the template's own slides, fills title/body, keeps notes; speaker notes citations survive; a template whose best layout has no body placeholder is handled; PDF/PNG paths are tested only where LibreOffice exists (skip otherwise, say so).
- **U4 Frontend.** Owned: `frontend/src/components/TemplatePicker.tsx` (+ test), `frontend/src/components/FinalizePanel.tsx` (+ test), `frontend/src/api/client.ts` and `types.ts` and `test/fakeApi.ts` (the upload call, `created_by`). Proves: upload control enabled; name + file + your name fields; shows detected sections; errors shown verbatim from the server; the uploaded template is selectable, never preselected; the existing confirm dialog still gates the choice; FinalizePanel offers approval for `upload` drafts; the disabled radio and its test are replaced.
- **U5 Docs.** Owned: `README.md`, `docs/specs/rfp-assistant-addendum-1.md` (add AR8: template upload now in scope). Update the limits, API summary, security notes (what is rejected and why), and the "LibreOffice needed for PDF/PNG" note.
- **Reviews:** an independent review after each task (opus for U1 and U2, which carry the security risk; sonnet for U3-U5), then a combined validation: full backend and frontend suites, a live run in a real browser uploading a real branded PPTX, exporting PPTX and inspecting it (theme colours and masters present), plus the abuse cases (zip bomb, macro file, external link, wrong type, oversize, path-like names) against a live server.

## 7. Test strategy (concrete fixtures)
- Branded PPTX built in the test with python-pptx: set a theme colour, add a custom layout, put a logo-like shape on the master. Export an RFP on it and assert, by reading the output PPTX XML, that the theme colour and master shape are present.
- Hostile files built in tests: zip bomb (high ratio), encrypted-flag member, traversal member name, `vbaProject.bin`, external relationship, a `.pptx` that is really a PDF, a truncated zip.
- Mutation checks on the validators and on the containment check, as in B2.

## 8. Risks and honest limits
- Layout fidelity: only title + body placeholders are filled. Images, charts, multi-column layouts and per-slide layouts in the template are kept available but not used. State this in the UI ("Your design's theme, fonts and master are kept; content goes in title and body").
- PDF/PNG rendering cannot be verified on this machine (no LibreOffice). PPTX is the verified path.
- In-memory store: templates are lost on restart while files remain on disk. Add a startup note and a cleanup of unreferenced files; real persistence is a separate, already-listed limit.
- No real virus scanning: only the hook.
- Name rule and "no login": the uploader name is an unverified label, like every other name.

## 9. Open questions for the owner
- **Q1** Record who uploaded a template (`created_by` on Template)? Recommended yes; it touches the already-reviewed model and store, so it needs a small re-review of those two files.
- **Q2** PPTX only in v1, or also accept a `.potx` (PowerPoint template file)? Recommended PPTX only; `.potx` can be added with the same validator.
- **Q3** Should an uploaded template be usable for drafting while still `draft` (like AI templates), with approval only needed to finalize? Recommended yes, consistent with the AI flow.
- **Q4** Reject files with macros/external links (recommended), or strip them silently? Recommended reject with a clear message; silent stripping hides what happened.
