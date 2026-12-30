import { ApiError } from "./types";
import type { Api, ExportFormat } from "./types";

function describeDetail(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (item && typeof item === "object") {
          const { loc, msg } = item as { loc?: unknown; msg?: unknown };
          const where = Array.isArray(loc) ? loc.join(".") : "";
          const text = typeof msg === "string" ? msg : JSON.stringify(item);
          return where ? `${where}: ${text}` : text;
        }
        return String(item);
      })
      .join("; ");
  }
  return null;
}

async function toApiError(res: Response): Promise<ApiError> {
  const generic = `Request failed (${res.status})`;
  try {
    const body: unknown = await res.json();
    const detail =
      body && typeof body === "object" ? describeDetail((body as { detail?: unknown }).detail) : null;
    return new ApiError(res.status, detail || generic);
  } catch {
    return new ApiError(res.status, generic);
  }
}

/**
 * Error contract: an HTTP error status becomes an ApiError. A network failure
 * (rejected fetch) propagates as the raw TypeError and a 2xx response with a
 * non-JSON body as the raw SyntaxError; callers must treat anything that is
 * not an ApiError as "could not reach the server".
 */
export function createApi(fetchImpl: typeof fetch = (...a) => fetch(...a), base = "/api"): Api {
  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await fetchImpl(`${base}${path}`, init);
    if (!res.ok) throw await toApiError(res);
    return (await res.json()) as T;
  }

  const sendJson = <T>(method: string, path: string, body: unknown) =>
    request<T>(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  const postJson = <T>(path: string, body: unknown) => sendJson<T>("POST", path, body);

  const enc = encodeURIComponent;

  return {
    uploadRequirements(file) {
      const form = new FormData();
      form.append("file", file);
      return request("/uploads", { method: "POST", body: form });
    },
    summarize: (doc) => postJson("/requirements/summarize", doc),
    suggestTemplates: (summary) => postJson("/templates/suggest", summary),
    suggestApproach: (summary) => postJson("/approach/suggest", summary),
    createDraft: (req) => postJson("/rfps/draft", req),
    getRfp: (rfpId) => request(`/rfps/${enc(rfpId)}`),
    chat: (rfpId, instruction) => postJson(`/rfps/${enc(rfpId)}/chat`, { instruction }),
    getTemplate: (templateId, version) => request(`/templates/${enc(templateId)}/${version}`),
    approveTemplate: (templateId, version, approvedBy) =>
      postJson(`/templates/${enc(templateId)}/${version}/approve`, { approved_by: approvedBy }),
    finalize: (rfpId, finalizedBy) => postJson(`/rfps/${enc(rfpId)}/finalize`, { finalized_by: finalizedBy }),
    listRfps(opts = {}) {
      const q = new URLSearchParams();
      if (opts.status) q.set("status", opts.status);
      if (opts.order) q.set("order", opts.order);
      const qs = q.toString();
      return request(`/rfps${qs ? `?${qs}` : ""}`);
    },
    listTemplates: () => request("/templates"),
    submitForReview: (rfpId, submittedBy) =>
      postJson(`/rfps/${enc(rfpId)}/submit-for-review`, { submitted_by: submittedBy }),
    returnToDraft: (rfpId, returnedBy) =>
      postJson(`/rfps/${enc(rfpId)}/return-to-draft`, { returned_by: returnedBy }),
    updateSlide: (rfpId, position, patch) =>
      sendJson("PATCH", `/rfps/${enc(rfpId)}/slides/${enc(String(position))}`, patch),
    getCitations: (rfpId) => request(`/rfps/${enc(rfpId)}/citations`),
    exportUrl: (rfpId: string, format: ExportFormat) => `${base}/rfps/${enc(rfpId)}/export?format=${format}`,
  };
}

export const api = createApi();
