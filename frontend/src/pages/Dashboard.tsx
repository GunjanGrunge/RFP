import { useState } from "react";
import { TemplatePreview } from "../components/TemplatePreview";
import type { Api, RfpSummary, Template } from "../api/types";
import type { Route } from "../router";
import { StatusBadge } from "../components/StatusBadge";
import { DateText, LoadError, OpenButton, WRAP, asList, text, useLoad } from "./RfpList";
import { TemplateBadges } from "./TemplateLibrary";

const STEPS: { title: string; hint: string; destination: "new" | "templates" | "rfps" | "approvals"; icon: string }[] = [
  { title: "Upload Requirements", destination: "new", hint: "PDF, DOCX, or PPTX", icon: "M6 19a5 5 0 0 1-.7-9.95A6.8 6.8 0 0 1 18.6 8a5.5 5.5 0 0 1-.1 11Z" },
  { title: "Review Summary", destination: "new", hint: "Check scope and approach", icon: "M6 4h12v16H6zM9 8h6M9 12h6M9 16h4" },
  { title: "Select Template", destination: "templates", hint: "Choose a response deck", icon: "M4 5h16v14H4zM7 8h10M7 11h10M7 14h6" },
  { title: "Draft & Refine", destination: "rfps", hint: "Open a response to edit", icon: "M12 3 14 9l6 3-6 2-2 7-2-7-6-2 6-3z" },
  { title: "Final Approval & Export", destination: "approvals", hint: "Human review, then export", icon: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm-5-10 3 3 7-7" },
];

export function Dashboard({ api, onNavigate }: { api: Api; onNavigate: (route: Route) => void }) {
  const [rfps, retryRfps] = useLoad(() => api.listRfps({ order: "recent" }), [api]);
  const [templates, retryTemplates] = useLoad(() => api.listTemplates(), [api]);

  return (
    <div className="dashboard-page">
      <section className="dashboard-hero" aria-labelledby="dash-welcome">
        <div className="dashboard-hero-copy">
          <h2 id="dash-welcome">Welcome to RFP Assistant</h2>
          <p className="dashboard-lede">Start a proposal from a requirements document or continue a recent response.</p>
        </div>
      </section>

      <section className="dashboard-flow" aria-labelledby="dash-flow-heading">
        <h3 id="dash-flow-heading" className="visually-hidden">Start an RFP workflow</h3>
        <ol className="dashboard-steps">
          {STEPS.map((s, i) => (
            <li key={s.title} className="dashboard-step">
              <button
                type="button"
                className="dashboard-step-button"
                onClick={() => onNavigate({ name: s.destination })}
              >
                <span className={`dashboard-step-icon dashboard-step-icon-${i + 1}`} aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    {i === 4 ? <><circle cx="12" cy="12" r="10" fill="currentColor" /><path d="m7.7 12 2.9 3 5.9-6" stroke="white" /></> :
                      <path d={s.icon} fill={i === 0 ? "currentColor" : "none"} />}
                    {i === 0 && <path d="M12 16v-6m-2.7 2.7L12 10l2.7 2.7" stroke="white" strokeWidth="1.6" />}
                  </svg>
                </span>
                <span className="dashboard-step-copy">
                  <strong>{s.title}</strong>
                  <span>{s.hint}</span>
                </span>
                <span className="dashboard-step-arrow" aria-hidden="true">→</span>
              </button>
            </li>
          ))}
        </ol>
      </section>

      <div className="dashboard-libraries">
        <section className="dashboard-panel stack" aria-labelledby="dash-recent">
          <div className="section-heading">
            <div>
              <h3 id="dash-recent">Recent RFPs</h3>
            </div>
            <button type="button" className="text-action" onClick={() => onNavigate({ name: "rfps" })}>
              View all <span aria-hidden="true">↗</span>
            </button>
          </div>
          <div aria-live="polite">
            {rfps.state === "loading" && <p role="status">Loading recent RFPs...</p>}
            {rfps.state === "error" && <LoadError message={rfps.message} onRetry={retryRfps} />}
            {rfps.state === "ok" && <Recent rows={asList<RfpSummary>(rfps.data).slice(0, 5)} onNavigate={onNavigate} />}
          </div>
        </section>

        <section className="dashboard-panel stack" aria-labelledby="dash-templates">
          <div className="section-heading">
            <div>
              <h3 id="dash-templates">Templates</h3>
            </div>
            <button type="button" className="text-action" onClick={() => onNavigate({ name: "templates" })}>
              View library <span aria-hidden="true">↗</span>
            </button>
          </div>
          <div aria-live="polite">
            {templates.state === "loading" && <p role="status">Loading templates...</p>}
            {templates.state === "error" && <LoadError message={templates.message} onRetry={retryTemplates} />}
            {templates.state === "ok" && <Strip items={asList<Template>(templates.data).slice(0, 3)} />}
          </div>
        </section>
      </div>
    </div>
  );
}

function Recent({ rows, onNavigate }: { rows: RfpSummary[]; onNavigate: (r: Route) => void }) {
  if (rows.length === 0) return <p className="hint">No RFPs yet. Start one with the steps above.</p>;
  return (
    <div className="table-wrap">
      <table className="table dashboard-table">
        <caption className="visually-hidden">Recent RFPs</caption>
        <thead>
          <tr>
            <th scope="col">RFP</th>
            <th scope="col">Status</th>
            <th scope="col">Updated</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={`${typeof r.rfp_id === "string" ? r.rfp_id : "row"}-${i}`}>
              <th scope="row" style={{ ...WRAP, fontWeight: "normal", maxWidth: "28rem" }}>
                <OpenButton
                  title={r.title}
                  disabled={typeof r.rfp_id !== "string" || r.rfp_id === ""}
                  onClick={() => onNavigate({ name: "rfp", rfpId: r.rfp_id })}
                />
              </th>
              <td>
                <StatusBadge status={r.status} />
              </td>
              <td>
                <DateText value={r.updated_at} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Strip({ items }: { items: Template[] }) {
  const [preview, setPreview] = useState<Template | null>(null);
  if (items.length === 0) return <p className="hint">No templates yet.</p>;
  return (
    <><ul className="template-strip">
      {items.map((t, i) => (
        <li key={`${typeof t.template_id === "string" ? t.template_id : "t"}-${i}`} className="template-tile">
          <span className="deck-cover" aria-hidden="true">
            <span>RFP Response</span>
          </span>
          <strong style={WRAP}>{text(t.name, "(unnamed template)")}</strong>
          <button type="button" className="text-action" aria-label={`Preview ${t.name}`} onClick={() => setPreview(t)}>Preview</button>
          <span className="visually-hidden"><TemplateBadges template={t} /></span>
        </li>
      ))}
    </ul>{preview && <TemplatePreview template={preview} onClose={() => setPreview(null)} />}</>
  );
}

