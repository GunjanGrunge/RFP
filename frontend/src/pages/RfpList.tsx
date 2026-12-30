import { useEffect, useState } from "react";
import { ApiError } from "../api/types";
import type { Api, RfpStatus, RfpSummary } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";

export const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";

export function errorMessage(e: unknown): string {
  return e instanceof ApiError && e.detail ? e.detail : GENERIC_ERROR;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Human date ("21 Dec 2026", UTC); an unparseable value falls back to the raw string. */
export function formatDate(raw: unknown): string {
  if (typeof raw !== "string" || raw.trim() === "") return "-";
  const t = Date.parse(raw);
  if (Number.isNaN(t)) return raw;
  const d = new Date(t);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** A date as a <time> element: human text, raw ISO kept in datetime and title. */
export function DateText({ value }: { value: unknown }) {
  if (typeof value !== "string" || value.trim() === "") return <span>-</span>;
  return (
    <time dateTime={value} title={value}>
      {formatDate(value)}
    </time>
  );
}

export type Loaded<T> = { state: "loading" } | { state: "error"; message: string } | { state: "ok"; data: T };

/** Loads on mount and whenever `deps` change; replies for an older load never apply. */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[]): [Loaded<T>, () => void] {
  const [result, setResult] = useState<Loaded<T>>({ state: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let live = true;
    setResult({ state: "loading" });
    let p: Promise<T>;
    try {
      p = Promise.resolve(load());
    } catch (e) {
      p = Promise.reject(e);
    }
    p.then(
      (data) => {
        if (live) setResult({ state: "ok", data });
      },
      (e: unknown) => {
        if (live) setResult({ state: "error", message: errorMessage(e) });
      },
    );
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, attempt]);
  return [result, () => setAttempt((n) => n + 1)];
}

/** Keeps only object entries of an array reply; anything else is an empty list. */
export function asList<T>(data: unknown): T[] {
  return Array.isArray(data) ? (data.filter((x) => x && typeof x === "object") as T[]) : [];
}

export const WRAP = { overflowWrap: "anywhere", textAlign: "left" } as const;

export function text(v: unknown, fallback = "-"): string {
  return typeof v === "string" && v.trim() !== "" ? v : fallback;
}

export function LoadError({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className="stack">
      <div role="alert" className="alert alert-error">
        {message}
      </div>
      <div>
        <button type="button" className="btn" onClick={onRetry}>
          Retry
        </button>
      </div>
    </div>
  );
}

const FILTERS: { label: string; value: RfpStatus | undefined }[] = [
  { label: "All", value: undefined },
  { label: "Draft", value: "draft" },
  { label: "In review", value: "in_review" },
  { label: "Approved", value: "final" },
];

export function OpenButton({ title, onClick, disabled }: { title: unknown; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" className="btn" style={{ ...WRAP, minWidth: 0 }} onClick={onClick} disabled={disabled}>
      {text(title, "(untitled)")}
    </button>
  );
}

export function RfpList({
  api,
  title,
  status,
  onOpen,
}: {
  api: Api;
  title: string;
  status?: RfpStatus;
  onOpen: (rfpId: string) => void;
}) {
  const [filter, setFilter] = useState<RfpStatus | undefined>(undefined);
  const effective = status ?? filter;
  const [result, retry] = useLoad(() => api.listRfps({ status: effective, order: "recent" }), [api, effective]);

  return (
    <section className="stack" aria-labelledby="rfplist-heading">
      <h2 id="rfplist-heading">{title}</h2>
      <p className="list-purpose">{status === "in_review"
        ? "Open a submitted response to inspect its slides, approve it, or return it for edits."
        : status === "final" ? "Open an approved response to inspect its sources, approval record and downloads."
        : "Open a response to continue drafting, review its slides or download the deck."}</p>
      {status === undefined && (
        <div className="chips" role="group" aria-label="Filter by status">
          {FILTERS.map((f) => (
            <button
              key={f.label}
              type="button"
              className="chip"
              aria-pressed={filter === f.value}
              onClick={() => setFilter(f.value)}
            >
              {f.label}
            </button>
          ))}
        </div>
      )}
      <div aria-live="polite">
        {result.state === "loading" && <p role="status">Loading RFPs...</p>}
        {result.state === "error" && <LoadError message={result.message} onRetry={retry} />}
        {result.state === "ok" && <ListBody rows={asList<RfpSummary>(result.data)} title={title} status={status} onOpen={onOpen} />}
      </div>
    </section>
  );
}

function ListBody({ rows, title, status, onOpen }: { rows: RfpSummary[]; title: string; status?: RfpStatus; onOpen: (id: string) => void }) {
  if (rows.length === 0) return <p className="hint">{status === "in_review" ? "No responses are waiting for review." : status === "final" ? "Approved responses will appear here after finalization." : "No RFPs to show here yet."}</p>;
  return (
    <div className="table-wrap">
      <table className="table" style={{ tableLayout: "auto" }}>
        <caption className="visually-hidden">{title}</caption>
        <thead>
          <tr>
            <th scope="col">RFP</th>
            <th scope="col">Status</th>
            <th scope="col">{status === "in_review" ? "Submitted by" : status === "final" ? "Approved by" : "Created by"}</th>
            <th scope="col">Updated</th>
            <th scope="col">Template</th>
            <th scope="col">Slides</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${typeof r.rfp_id === "string" ? r.rfp_id : "row"}-${i}`}>
              <th scope="row" style={{ ...WRAP, fontWeight: "normal", maxWidth: "28rem" }}>
                <OpenButton
                  title={r.title}
                  disabled={typeof r.rfp_id !== "string" || r.rfp_id === ""}
                  onClick={() => onOpen(r.rfp_id)}
                />
              </th>
              <td>
                <StatusBadge status={r.status} />
              </td>
              <td style={WRAP}>{text(status === "in_review" ? r.submitted_by : status === "final" ? r.finalized_by : r.created_by, "Not recorded")}</td>
              <td>
                <DateText value={r.updated_at} />
              </td>
              <td style={WRAP}>{text(r.template_name)}</td>
              <td>{typeof r.slide_count === "number" ? r.slide_count : "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
