import { vi } from "vitest";
import type { Api, Rfp, RfpSummary } from "../api/types";

const METHODS = [
  "uploadRequirements",
  "summarize",
  "suggestTemplates",
  "suggestApproach",
  "createDraft",
  "getRfp",
  "chat",
  "getTemplate",
  "approveTemplate",
  "finalize",
  "listRfps",
  "listTemplates",
  "submitForReview",
  "returnToDraft",
  "updateSlide",
  "getCitations",
] as const;

/** Every method rejects with "not mocked: <name>" unless overridden. */
export function makeFakeApi(overrides: Partial<Api> = {}): Api {
  const base: Record<string, unknown> = {};
  for (const name of METHODS) {
    base[name] = vi.fn(() => Promise.reject(new Error(`not mocked: ${name}`)));
  }
  base.exportUrl = vi.fn(
    (rfpId: string, format: string) => `/api/rfps/${encodeURIComponent(rfpId)}/export?format=${format}`,
  );
  return { ...(base as unknown as Api), ...overrides };
}

/** Fresh Rfp fixture (new object and slides array on every call). */
export function makeRfp(overrides: Partial<Rfp> = {}): Rfp {
  return {
    rfp_id: "rfp-1",
    title: "Test RFP",
    use_case: "Test use case",
    status: "draft",
    created_by: "Ann",
    created_at: "2026-12-21T09:30:00Z",
    updated_at: "2026-12-21T09:30:00Z",
    submitted_by: null,
    submitted_at: null,
    finalized_by: null,
    finalized_at: null,
    template_id: "tpl-1",
    template_version: 1,
    slides: [{ position: 1, title: "Intro", body: "Body", notes: "", edited: false }],
    final_file_ref: null,
    revision: 0,
    ...overrides,
  };
}

/** Fresh RfpSummary fixture. */
export function makeSummary(overrides: Partial<RfpSummary> = {}): RfpSummary {
  return {
    rfp_id: "rfp-1",
    title: "Test RFP",
    use_case: "Test use case",
    status: "draft",
    created_by: "Ann",
    created_at: "2026-12-21T09:30:00Z",
    updated_at: "2026-12-21T09:30:00Z",
    slide_count: 1,
    template_id: "tpl-1",
    template_version: 1,
    template_name: null,
    submitted_by: null,
    submitted_at: null,
    finalized_by: null,
    finalized_at: null,
    ...overrides,
  };
}
