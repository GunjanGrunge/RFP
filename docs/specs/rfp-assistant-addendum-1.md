# Spec addendum 1: guided workflow redesign, dashboard, citations, direct editing

Parent: `docs/specs/rfp-assistant.md` (approved). Status: APPROVED by the user on 2026-12-21 (requested the same day: design direction 2 "Guided workflow" from `docs/design/frontend-design-directions.png`, plus citations side panel, RFP list and dashboard, direct slide editing).

## New requirements
- **AR1 Statuses.** An RFP is `draft`, `in_review` or `final`. `in_review` is entered only by an explicit "Send for review" action by a named person and means "frozen for approval": chat edits and direct slide edits are rejected until a named person returns it to draft. `final` is unchanged (only the existing finalize action; needs a named human and an approved pinned template). The UI labels them Draft, In review, Approved.
- **AR2 Audit trail.** The store records who and when: `created_at`/`updated_at` on RFPs, `created_at` on templates, `submitted_by/at` and `finalized_by/at` on RFPs, `approved_by/at` on templates. (Templates have no `updated_at`: versions are immutable apart from approval, which has its own timestamp. Returning an RFP to draft checks the name but does not record who returned it.) Timestamps are assigned by the server, never by a client. There is still no login: a name is a typed label, not an identity.
- **AR3 One name rule.** The server has one definition of a "blank" name (whitespace, control, format, separator, unassigned/private/surrogate characters, combining-only names, and blank-rendering letters such as U+3164, U+2800, U+115F, U+1160, U+FFA0), used by draft, approve, submit, return and finalize. The client mirrors the same rule.
- **AR4 RFP list.** `GET /rfps` lists RFPs (optionally by status, most recently updated first) with the fields the dashboard needs.
- **AR5 Direct slide editing.** A person can edit a slide's title and body in place (draft only). Edited slides are flagged `edited` so their citations are shown as possibly out of date.
- **AR6 Citations panel.** `GET /rfps/{id}/citations` returns, per slide, the structured source citations (past RFP id and title, template name, excerpt), whether the slide is model-generated, and whether it was edited, plus a total match count.
- **AR7 Hardening carried from the last slice.** Deeply nested JSON must not return 500 (422 without echoing the input); JSON bodies get a size cap; suggest's output clamp must not crash on a section without a prompt.

## Explicitly not in this addendum
Login/roles/permissions, a real "Approvals" workflow beyond the in-review list, a Settings page, slide canvas/visual layout rendering (design 3), requirement-by-requirement coverage (design 4), template upload, persistence beyond process memory, real LLM/embedding providers.
