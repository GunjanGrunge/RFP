import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../api/types";
import type { Api, RequirementsSummary } from "../api/types";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";

function errorMessage(e: unknown): string {
  return e instanceof ApiError && e.detail ? e.detail : GENERIC_ERROR;
}

const toLines = (items: string[]) => items.join("\n");
const fromLines = (text: string) =>
  text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

interface Loaded {
  filename: string;
  sections: number;
  title: string;
  useCase: string;
  scope: string;
  constraints: string;
  evaluation: string;
}

export function RequirementsPanel({
  api,
  onConfirm,
}: {
  api: Api;
  onConfirm: (summary: RequirementsSummary) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<Loaded | null>(null);
  const [inputKey, setInputKey] = useState(0);
  const [dragging, setDragging] = useState(false);
  const run = useRef(0); // identifies the latest request; 0 after unmount
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function choose(file: File | undefined) {
    if (!file) return;
    const id = ++run.current;
    const current = () => alive.current && run.current === id;
    setError(null);
    setForm(null);
    setBusy("Uploading and reading the document...");
    try {
      const doc = await api.uploadRequirements(file);
      if (!current()) return;
      setBusy("Summarizing the requirements...");
      const s = await api.summarize(doc);
      if (!current()) return;
      setForm({
        filename: doc.filename,
        sections: doc.sections.length,
        title: s.title,
        useCase: s.use_case,
        scope: toLines(s.scope),
        constraints: toLines(s.constraints),
        evaluation: toLines(s.evaluation),
      });
      setBusy(null);
    } catch (e) {
      if (!current()) return;
      setBusy(null);
      setError(errorMessage(e));
      setInputKey((k) => k + 1);
    }
  }

  function reset() {
    run.current++;
    setForm(null);
    setError(null);
    setBusy(null);
    setInputKey((k) => k + 1);
  }

  function patch(p: Partial<Loaded>) {
    setForm((f) => (f ? { ...f, ...p } : f));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    if (!form) return;
    const title = form.title.trim();
    if (!title) {
      setError("Title is required.");
      return;
    }
    setError(null);
    onConfirm({
      title,
      use_case: form.useCase.trim(),
      scope: fromLines(form.scope),
      constraints: fromLines(form.constraints),
      evaluation: fromLines(form.evaluation),
    });
  }

  return (
    <section className="card stack intake-card" aria-labelledby="req-heading">
      <h3 id="req-heading">{form ? "Extracted requirements" : "Source document"}</h3>

      {!form && (
        <div className="field intake-field">
          <label className={dragging ? "intake-drop dragging" : "intake-drop"} htmlFor="req-file"
            onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => { event.preventDefault(); setDragging(false); void choose(event.dataTransfer.files[0]); }}>
            <span className="intake-paper" aria-hidden="true">↑</span>
            <strong>Drop your requirements document here</strong>
            <span>PDF, Word or PowerPoint</span>
            <span className="intake-browse">Browse files</span>
          <input
            key={inputKey}
            id="req-file"
            type="file"
            aria-label="Requirements document"
            className="visually-hidden"
            accept=".pptx,.docx,.pdf"
            aria-describedby="req-file-help"
            onChange={(e) => void choose(e.target.files?.[0])}
          />
          </label>
          <small id="req-file-help">
            Accepted formats: .pptx, .docx and .pdf. Save older .ppt or .doc files in the newer format first.
          </small>
        </div>
      )}
      {!form && !busy && <div className="intake-next"><strong>Next · Review summary</strong><p>Check the scope, constraints and evaluation criteria extracted from your document.</p></div>}

      <div role="status">{busy}</div>
      {error && (
        <div role="alert" className="alert alert-error">
          {error}
        </div>
      )}

      {form && (
        <form className="stack" onSubmit={submit} noValidate>
          <p>
            Uploaded <strong>{form.filename}</strong> ({form.sections} {form.sections === 1 ? "section" : "sections"}).
            Review and correct the summary before continuing.
          </p>
          <div className="field">
            <label htmlFor="req-title">Title</label>
            <input id="req-title" value={form.title} onChange={(e) => patch({ title: e.target.value })} required />
          </div>
          <div className="field">
            <label htmlFor="req-use-case">Use case</label>
            <input id="req-use-case" value={form.useCase} onChange={(e) => patch({ useCase: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="req-scope">Scope (one item per line)</label>
            <textarea id="req-scope" rows={5} value={form.scope} onChange={(e) => patch({ scope: e.target.value })} />
          </div>
          <div className="field">
            <label htmlFor="req-constraints">Constraints (one item per line)</label>
            <textarea
              id="req-constraints"
              rows={4}
              value={form.constraints}
              onChange={(e) => patch({ constraints: e.target.value })}
            />
          </div>
          <div className="field">
            <label htmlFor="req-evaluation">Evaluation criteria (one item per line)</label>
            <textarea
              id="req-evaluation"
              rows={4}
              value={form.evaluation}
              onChange={(e) => patch({ evaluation: e.target.value })}
            />
          </div>
          <div>
            <button type="submit" className="btn btn-primary">
              Use this summary
            </button>{" "}
            <button type="button" className="btn" onClick={reset}>
              Choose another file
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
