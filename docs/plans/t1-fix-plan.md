# Plan: T1 fix run (template approval bypass)

Parent: `docs/plans/rfp-assistant-plan.md`. Spec: `docs/specs/rfp-assistant.md`.

## Why
The first run's independent review of T1 (`.sia/runs/20261220T074329Z-b09edb65/tasks/T1/`, report `sdd/reports/T1-review.md`) returned FAIL. T2, T3, T4 and T5 passed review in that run and are unchanged. Reproduced defect: `new_template_version(ai_id, source="library", status="approved")` yields an approved version under an AI template's id, and an RFP finalizes on it with no human approval of the template. This violates the spec rule that an AI template stays `draft` until a human approves it, and CLAUDE.md invariant 2.

## Task T1fix, risk high (routes to the strong tier)
Owns: `backend/store.py`, `backend/tests/test_store.py`. Does not touch `backend/models.py`.
- A template id's `source` is fixed by version 1 and can never change in later versions.
- `new_template_version` rejects `source`, `status`, `version`, `template_id` in `changes` (ValueError).
- `save_template` accepts a new id only at version 1 and an existing id only at latest+1, with the same source as before.
- A new version of an `ai` template is `draft`; a new version of any other template inherits its parent's status.
- Tests for each rule above; finalize-failure tests assert the RFP is still `draft`; approving one version leaves others unchanged.

## Definition of done
Whole suite green (`pytest backend/tests`), independent review PASS, then combined-validation evidence and integration.
