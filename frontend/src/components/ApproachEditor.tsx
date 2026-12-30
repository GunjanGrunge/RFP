import { useState } from "react";
import type { Api, ApproachSuggestion, RequirementsSummary } from "../api/types";

export function ApproachEditor({ api, summary, value, onChange }: {
  api: Api;
  summary: RequirementsSummary;
  value: string;
  onChange: (value: string) => void;
}) {
  const [plan, setPlan] = useState<ApproachSuggestion>();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [names, setNames] = useState(new Map<string, string>());

  async function suggest() {
    setBusy(true);
    setFailed(false);
    try {
      const result = await api.suggestApproach(summary);
      if (!result.steps?.length || !Array.isArray(result.related_rfp_ids)) throw new Error();
      setPlan(result);
      if (result.related_rfp_ids.length) {
        void api.listRfps({ status: "final" }).then(rows => {
          setNames(new Map(rows.map(row => [row.rfp_id, row.title])));
        }).catch(() => setNames(new Map()));
      }
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }

  const suggestion = plan?.steps.join("\n") ?? "";
  return (
    <section className="approach-editor stack" aria-labelledby="approach-heading">
      <div className="section-heading">
        <h3 id="approach-heading">Response approach</h3>
        {!plan && <button type="button" className="btn" disabled={busy} onClick={suggest}>
          {busy ? "Preparing…" : failed ? "Retry suggestion" : "Suggest an approach"}
        </button>}
      </div>
      {failed && <p role="alert">The suggestion is unavailable. You can still write your own approach.</p>}
      {plan && <div className="approach-result">
        <strong>Model suggestion</strong>
        <ol>{plan.steps.map((item, index) => <li key={index}>{item}</li>)}</ol>
        {plan.related_rfp_ids.length > 0 && <details>
          <summary>Related past RFPs ({plan.related_rfp_ids.length})</summary>
          {plan.related_rfp_ids.map(id => <a key={id} href={`#/rfp/${encodeURIComponent(id)}`} target="_blank" rel="noopener noreferrer">{names.get(id) || id} ↗</a>)}
        </details>}
        <button type="button" className="btn" disabled={value === suggestion || suggestion.length > 5000}
          onClick={() => onChange(suggestion)}>{value ? "Replace my text with suggestion" : "Use suggested approach"}</button>
      </div>}
      <div className="field">
        <label htmlFor="approach">Your approach (optional)</label>
        <textarea id="approach" rows={4} maxLength={5000} value={value} onChange={event => onChange(event.target.value)}
          placeholder="For example, pilot with one team before rolling out to all regions." aria-describedby="approach-help" />
        <small id="approach-help">Only the text in this box guides the draft alongside your requirements. {value.length} / 5,000</small>
      </div>
    </section>
  );
}
