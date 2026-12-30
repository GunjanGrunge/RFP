import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/types";
import type { Api, RequirementsSummary, Template, TemplateChoices } from "../api/types";
import { TemplatePreview } from "./TemplatePreview";

export type TemplateChoice =
  | { kind: "existing"; template_id: string; version: number; name: string }
  | { kind: "ai"; template: Template };

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";

function errorMessage(e: unknown): string {
  if (e instanceof ApiError && e.detail) return e.detail;
  return GENERIC_ERROR;
}

// Decorative bar width relative to the top-ranked score in the list.
const barWidth = (score: number, top: number) => (top > 0 ? Math.max(0, Math.min(100, (score / top) * 100)) : 0);

const AI_KEY = "ai";
const existingKey = (id: string, version: number) => `existing:${id}:${version}`;

export function TemplatePicker({
  api,
  summary,
  onChoose,
}: {
  api: Api;
  summary: RequirementsSummary;
  onChoose: (choice: TemplateChoice) => void;
}) {
  const [choices, setChoices] = useState<TemplateChoices | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const previewRun = useRef(0);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewLoading, setPreviewLoading] = useState<string | null>(null);
  const [preview, setPreview] = useState<Template | null>(null);

  useEffect(() => {
    let cancelled = false;
    setChoices(null);
    setError(null);
    setSelected(null);
    setPreview(null);
    setPreviewError(null);
    setPreviewLoading(null);
    api.suggestTemplates(summary).then(
      (result) => {
        if (!cancelled) setChoices(result);
      },
      (e: unknown) => {
        if (!cancelled) setError(errorMessage(e));
      },
    );
    return () => {
      cancelled = true;
      previewRun.current++;
    };
  }, [api, summary, attempt]);

  if (error) {
    return (
      <section className="stack" aria-labelledby="tp-heading">
        <h2 id="tp-heading">Choose a template</h2>
        <div role="alert" className="alert alert-error">
          {error}
        </div>
        <div>
          <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
            Retry
          </button>
        </div>
      </section>
    );
  }

  if (!choices) {
    return (
      <section className="stack" aria-labelledby="tp-heading">
        <h2 id="tp-heading">Choose a template</h2>
        <p role="status">Loading template suggestions...</p>
      </section>
    );
  }

  async function openPreview(id: string, version: number) {
    const run = ++previewRun.current;
    setPreviewError(null);
    setPreviewLoading(existingKey(id, version));
    try {
      const item = await api.getTemplate(id, version);
      if (run === previewRun.current) setPreview(item);
    } catch (e) {
      if (run === previewRun.current) setPreviewError(errorMessage(e));
    } finally {
      if (run === previewRun.current) setPreviewLoading(null);
    }
  }

  function confirm() {
    if (!choices || !selected) return;
    if (selected === AI_KEY) {
      onChoose({ kind: "ai", template: choices.ai_proposed });
      return;
    }
    const match = choices.existing.find((s) => existingKey(s.template_id, s.version) === selected);
    if (match) {
      onChoose({ kind: "existing", template_id: match.template_id, version: match.version, name: match.name });
    }
  }

  const ai = choices.ai_proposed;
  const top = Math.max(0, ...choices.existing.map((s) => s.score));

  return (
    <section className="stack" aria-labelledby="tp-heading">
      <h2 id="tp-heading">Choose a template</h2>
      <fieldset className="stack">
        <legend>Pick one template for this RFP</legend>

        <h3>Existing templates</h3>
        {choices.existing.length === 0 && <p role="status">There are no existing templates to suggest.</p>}
        {choices.existing.map((s) => {
          const key = existingKey(s.template_id, s.version);
          return (
            <div key={key} className="card template-choice-card">
              <div className="template-choice-copy">
                <label className="template-choice-label"><input type="radio" name="template" checked={selected === key} onChange={() => setSelected(key)} />{" "}<strong>{s.name}</strong></label>
                <div>Version {s.version}</div>
                <div>Relevance: {s.score.toFixed(2)}{" "}<span className="hint">(higher means more similar past RFPs)</span></div>
                <div aria-hidden="true" className="template-score-track"><span style={{ width: `${barWidth(s.score, top)}%` }} /></div>
                <div>Similar past RFPs: {s.rfp_ids.length}</div>
              </div>
              <button type="button" className="btn template-preview-button" onClick={() => void openPreview(s.template_id, s.version)} disabled={previewLoading !== null}>
                {previewLoading === key ? "Opening preview…" : "Preview deck"}
              </button>
            </div>
          );
        })}

        <h3>AI-proposed template</h3>
        <div className="card template-choice-card">
          <div className="template-choice-copy">
            <label className="template-choice-label"><input type="radio" name="template" checked={selected === AI_KEY} onChange={() => setSelected(AI_KEY)} />{" "}<strong>{ai.name}</strong></label>
            <span className="badge badge-ai">AI-proposed, draft until a person approves it</span>
            <div>Sections:</div>
            <ol>{ai.structure.sections.map((sec, i) => <li key={i}>{sec.title}</li>)}</ol>
          </div>
          <button type="button" className="btn template-preview-button" disabled={previewLoading !== null} onClick={() => { setPreviewError(null); setPreview(ai); }}>Preview deck</button>
        </div>

        <h3>Upload your own</h3>
        <label className="card">
          <input type="radio" name="template" disabled /> <span>{choices.upload_prompt}</span>
          <div>Uploading a template is not supported yet</div>
        </label>
      </fieldset>
      {previewError && <p role="alert" className="alert alert-error">{previewError} Choose Preview deck to retry.</p>}
      <div>
        <button type="button" className="btn btn-primary" disabled={!selected} onClick={confirm}>
          Use this template
        </button>
      </div>
      {preview && <TemplatePreview template={preview} onClose={() => setPreview(null)} />}
    </section>
  );
}
