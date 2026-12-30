import { useState } from "react";
import type { Api, Template } from "../api/types";
import { TemplatePreview } from "../components/TemplatePreview";
import { DateText, LoadError, WRAP, asList, text, useLoad } from "./RfpList";

export const AI_DRAFT_LABEL = "AI-proposed, draft until a person approves it";

const SOURCE_LABELS: Record<string, string> = { library: "Library", upload: "Uploaded", ai: "AI-proposed" };
const STATUS_LABELS: Record<string, string> = { draft: "Draft", approved: "Approved" };

/** Source and status badges; an AI template that is still a draft gets the exact warning text. */
export function TemplateBadges({ template }: { template: Template }) {
  const source = typeof template.source === "string" ? template.source : "";
  const status = typeof template.status === "string" ? template.status : "";
  if (source === "ai" && status === "draft") {
    return <span className="badge badge-ai">{AI_DRAFT_LABEL}</span>;
  }
  const has = (m: Record<string, string>, k: string) => Object.prototype.hasOwnProperty.call(m, k);
  return (
    <span style={{ display: "inline-flex", gap: "0.5rem", flexWrap: "wrap" }}>
      <span className={source === "ai" ? "badge badge-ai" : "badge"}>{has(SOURCE_LABELS, source) ? SOURCE_LABELS[source] : text(source, "Unknown source")}</span>
      <span className="badge">{has(STATUS_LABELS, status) ? STATUS_LABELS[status] : text(status, "Unknown status")}</span>
    </span>
  );
}

function sectionCount(t: Template): number {
  const s = t.structure && typeof t.structure === "object" ? t.structure.sections : undefined;
  return Array.isArray(s) ? s.length : 0;
}

export function TemplateLibrary({ api }: { api: Api }) {
  const [result, retry] = useLoad(() => api.listTemplates(), [api]);
  return (
    <section className="stack" aria-labelledby="tl-heading">
      <h2 id="tl-heading">Template library</h2>
      <div aria-live="polite">
        {result.state === "loading" && <p role="status">Loading templates...</p>}
        {result.state === "error" && <LoadError message={result.message} onRetry={retry} />}
        {result.state === "ok" && <Cards items={asList<Template>(result.data)} />}
      </div>
    </section>
  );
}

function Cards({ items }: { items: Template[] }) {
  const [preview, setPreview] = useState<Template | null>(null);
  if (items.length === 0) return <p className="hint">No templates yet.</p>;
  return (
    <>
      <ul className="template-library-grid">
      {items.map((t, i) => {
        const n = sectionCount(t);
        const hasApproval = typeof t.approved_by === "string" && t.approved_by.trim() !== "";
        return (
          <li key={`${typeof t.template_id === "string" ? t.template_id : "t"}-${typeof t.version === "number" ? t.version : 0}-${i}`} className="template-library-card">
            <div className="deck-cover" aria-hidden="true"><span>RFP Response</span></div>
            <div className="template-library-card-copy">
              <h3 style={WRAP}>{text(t.name, "(unnamed template)")}</h3>
              <TemplateBadges template={t} />
              <p className="hint">Version {typeof t.version === "number" ? t.version : "-"} · <span>{`${n} ${n === 1 ? "section" : "sections"}`}</span></p>
              {hasApproval && <p className="hint" style={WRAP}>Approved by {t.approved_by}{typeof t.approved_at === "string" && t.approved_at ? <> on <DateText value={t.approved_at} /></> : null}</p>}
            </div>
            <button type="button" className="btn template-preview-button" onClick={() => setPreview(t)}>
              <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M8 14h3m2 0h3M8 17h8"/></svg>
              Preview deck
            </button>
          </li>
        );
      })}
      </ul>
      {preview && <TemplatePreview template={preview} onClose={() => setPreview(null)} />}
    </>
  );
}

