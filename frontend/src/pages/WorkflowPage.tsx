import { Component, useEffect, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { ApiError } from "../api/types";
import type { Api, DraftRequest, ExportFormat, Rfp, RequirementsSummary } from "../api/types";
import { AppShell } from "../components/AppShell";
import type { StepItem } from "../components/Stepper";
import { RequirementsPanel } from "../components/RequirementsPanel";
import { WorkflowGuide } from "../components/WorkflowGuide";
import { ApproachEditor } from "../components/ApproachEditor";
import { ExportLink } from "../components/ExportLink";
import { TemplatePicker } from "../components/TemplatePicker";
import type { TemplateChoice } from "../components/TemplatePicker";
import { DraftWorkspace } from "../components/DraftWorkspace";
import { acceptRfpReply } from "../components/SlideEditor";
import { CitationsPanel } from "../components/CitationsPanel";
import { ReviewBar } from "../components/ReviewBar";
import { FinalizePanel } from "../components/FinalizePanel";
import { isBlankName } from "../lib/names";
import { formatRoute } from "../router";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";
const BAD_DRAFT = "The server sent an unexpected draft (no slides). Please try again.";
const BAD_RFP = "The server sent an unexpected reply for this RFP. Please try again.";
const OLDER_REPLY =
  "The server's reply was older than what is shown, so it was ignored. Reload this RFP to check its current state.";

function errorMessage(e: unknown): string {
  return e instanceof ApiError && e.detail ? e.detail : GENERIC_ERROR;
}

const text = (v: unknown) => (typeof v === "string" ? v : "");

function usableRfp(r: unknown): r is Rfp {
  return !!r && typeof r === "object" && typeof (r as Rfp).rfp_id === "string" && (r as Rfp).rfp_id !== "" && Array.isArray((r as Rfp).slides);
}

const STEPS = [
  { id: "upload", label: "Upload requirements" },
  { id: "summary", label: "Review summary" },
  { id: "template", label: "Select template" },
  { id: "draft", label: "Draft & refine" },
  { id: "approve", label: "Approve & export" },
] as const;

const EXPORTS: { format: ExportFormat; label: string }[] = [
  { format: "pptx", label: "PPTX" },
  { format: "docx", label: "DOCX" },
  { format: "pdf", label: "PDF" },
  { format: "png", label: "PNG" },
];

export class ErrorBoundary extends Component<{ onReset: () => void; children?: ReactNode }, { failed: boolean }> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div role="alert" className="alert alert-error stack">
        <p>Something went wrong showing this step. Your work on the server is not lost.</p>
        <div>
          <button type="button" className="btn" onClick={this.props.onReset}>
            Start over
          </button>
        </div>
      </div>
    );
  }
}

/**
 * A step pane that stays mounted while inactive. The `hidden` attribute alone is not enough: the app's
 * `.stack { display:flex }` rule beats the browser's `[hidden]` rule, so an inactive pane also gets an
 * inline display:none and aria-hidden.
 */
function Pane({ id, active, className, children }: { id: string; active: boolean; className?: string; children: ReactNode }) {
  return (
    <div
      data-pane={id}
      className={className}
      hidden={!active}
      aria-hidden={active ? undefined : true}
      style={active ? undefined : { display: "none" }}
    >
      {children}
    </div>
  );
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null) return false;
  if (Array.isArray(a) !== Array.isArray(b)) return false;
  const ka = Object.keys(a as object);
  const kb = Object.keys(b as object);
  if (ka.length !== kb.length) return false;
  return ka.every((k) => deepEqual((a as Record<string, unknown>)[k], (b as Record<string, unknown>)[k]));
}

function choiceKey(c: TemplateChoice): { id: string; version: number } {
  return c.kind === "ai"
    ? { id: c.template.template_id, version: c.template.version }
    : { id: c.template_id, version: c.version };
}

function StartDraft({
  summary,
  choice,
  creating,
  error,
  onStart,
  onCancel,
}: {
  summary: RequirementsSummary;
  choice: TemplateChoice;
  creating: boolean;
  error: string | null;
  onStart: (req: DraftRequest) => void;
  onCancel: (() => void) | null;
}) {
  const [name, setName] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  function submit(e: FormEvent) {
    e.preventDefault();
    if (creating) return;
    if (isBlankName(name)) {
      setLocalError("Enter your name to start the draft.");
      return;
    }
    setLocalError(null);
    const { id, version } = choiceKey(choice);
    const req: DraftRequest = { summary, template_id: id, version, created_by: name.trim() };
    if (choice.kind === "ai") req.ai_proposal = choice.template;
    onStart(req);
  }

  const shown = localError ?? error;
  const chosenName = choice.kind === "ai" ? choice.template.name : choice.name;
  return (
    <section className="card stack" aria-labelledby="draft-heading">
      <h3 id="draft-heading">Start your draft</h3>
      <p>
        Template: <strong>{chosenName}</strong>
        {choice.kind === "ai" && <> (AI-proposed, draft until a person approves it)</>}
      </p>
      <form className="stack" onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor="draft-name">Your name (draft author)</label>
          <input id="draft-name" type="text" autoFocus maxLength={200} aria-describedby="author-help" value={name} disabled={creating} onChange={(e) => setName(e.target.value)} />
          <small id="author-help">Your name will appear under Created by when this draft is saved.</small>
        </div>
        {shown && (
          <div role="alert" className="alert alert-error">
            {shown}
          </div>
        )}
        {creating && <p role="status">Creating your draft...</p>}
        <div>
          <button type="submit" className="btn btn-primary" disabled={creating}>
            Start draft
          </button>{" "}
          {onCancel && (
            <button type="button" className="btn" onClick={onCancel} disabled={creating}>
              Keep my current draft
            </button>
          )}
        </div>
      </form>
    </section>
  );
}

function SummaryView({ summary, onContinue, onEdit, children }: { summary: RequirementsSummary; onContinue: () => void; onEdit: () => void; children: ReactNode }) {
  const list = (label: string, items: unknown) => {
    const rows = Array.isArray(items) ? items.filter((i): i is string => typeof i === "string") : [];
    return (
      <div>
        <h3>{label}</h3>
        {rows.length === 0 ? (
          <p className="hint">None listed.</p>
        ) : (
          <ul>
            {rows.map((r, i) => (
              <li key={`${i}-${r}`}>{r}</li>
            ))}
          </ul>
        )}
      </div>
    );
  };
  return (
    <section className="card stack" aria-labelledby="summary-heading">
      <h3 id="summary-heading">Requirements summary</h3>
      <p>
        <strong>{text(summary.title)}</strong>
      </p>
      <p>{text(summary.use_case)}</p>
      {list("Scope", summary.scope)}
      {list("Constraints", summary.constraints)}
      {list("Evaluation criteria", summary.evaluation)}
      {children}
      <div>
        <button type="button" className="btn btn-primary" onClick={onContinue}>
          Continue to select a template
        </button>{" "}
        <button type="button" className="btn" onClick={onEdit}>
          Edit requirements
        </button>
      </div>
    </section>
  );
}

function Workflow({ api, rfpId, onStartOver }: { api: Api; rfpId?: string; onStartOver: () => void }) {
  const deepLink = rfpId !== undefined;
  const [step, setStep] = useState(deepLink ? 4 : 1);
  const [summary, setSummary] = useState<RequirementsSummary | null>(null);
  const [approach, setApproach] = useState("");
  const [draftApproach, setDraftApproach] = useState("");
  const [rfp, setRfp] = useState<Rfp | null>(null);
  const [load, setLoad] = useState<{ state: "loading" | "ok" | "notfound" | "error"; message?: string }>({
    state: deepLink ? "loading" : "ok",
  });
  const [attempt, setAttempt] = useState(0);
  const [draftChoice, setDraftChoice] = useState<TemplateChoice | null>(null);
  const [pendingChoice, setPendingChoice] = useState<TemplateChoice | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const [draftError, setDraftError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [draftSummary, setDraftSummary] = useState<RequirementsSummary | null>(null);
  const [summaryChanged, setSummaryChanged] = useState<TemplateChoice | null>(null);
  const [citationsKey, setCitationsKey] = useState(0);
  const [selectedPos, setSelectedPos] = useState<number | null>(null);
  const [reviewTick, setReviewTick] = useState(0);
  const [exportOpen, setExportOpen] = useState(false);

  const rfpRef = useRef<Rfp | null>(null);
  const alive = useRef(true);
  const generation = useRef(0);
  const refreshSeq = useRef(0);
  // The create-draft guard lives here (not in the keyed StartDraft form) so a remount cannot reset it.
  const createSeq = useRef(0);
  const creatingRef = useRef(false);
  const stepHeading = useRef<HTMLHeadingElement>(null);
  const exportToggle = useRef<HTMLButtonElement>(null);
  const root = useRef<HTMLDivElement>(null);
  const previousStep = useRef(step);

  useEffect(() => {
    alive.current = true;
    generation.current += 1;
    return () => {
      alive.current = false;
      generation.current += 1;
    };
  }, []);

  /** Apply a server copy of the CURRENT rfp: never lets an older reply overwrite a newer state. */
  function adopt(incoming: unknown): boolean {
    if (!usableRfp(incoming)) return false;
    const cur = rfpRef.current;
    if (cur && !acceptRfpReply(cur, incoming)) return false;
    rfpRef.current = incoming;
    setRfp(incoming);
    return true;
  }

  function adoptWithNotice(incoming: unknown): boolean {
    const ok = adopt(incoming);
    if (!ok) setNotice(OLDER_REPLY);
    return ok;
  }

  // Deep link: load the RFP; a changed rfpId remounts this component (keyed by the parent), so all state is fresh.
  useEffect(() => {
    if (rfpId === undefined) return;
    const token = generation.current;
    setLoad({ state: "loading" });
    api.getRfp(rfpId).then(
      (r) => {
        if (!alive.current || token !== generation.current) return;
        if (!usableRfp(r) || r.rfp_id !== rfpId) {
          setLoad({ state: "error", message: BAD_RFP });
          return;
        }
        const first = rfpRef.current === null;
        if (adopt(r)) {
          if (first) setStep(r.status === "draft" ? 4 : 5);
          setLoad({ state: "ok" });
        }
      },
      (e: unknown) => {
        if (!alive.current || token !== generation.current) return;
        if (e instanceof ApiError && e.status === 404) setLoad({ state: "notfound" });
        else setLoad({ state: "error", message: errorMessage(e) });
      },
    );
    // adopt only touches refs and stable setters
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, rfpId, attempt]);

  async function refresh() {
    const cur = rfpRef.current;
    if (!cur) return;
    const id = cur.rfp_id;
    const seq = ++refreshSeq.current;
    const token = generation.current;
    const stillCurrent = () =>
      alive.current && token === generation.current && seq === refreshSeq.current && rfpRef.current?.rfp_id === id;
    try {
      const r = await api.getRfp(id);
      if (!stillCurrent()) return;
      if (!usableRfp(r) || r.rfp_id !== id) {
        setNotice(BAD_RFP);
        return;
      }
      setNotice(null);
      if (adopt(r)) setCitationsKey((k) => k + 1);
    } catch (e) {
      if (stillCurrent()) setNotice(errorMessage(e));
    }
  }

  // The workspace reports every saved edit and every chat reply here.
  function onWorkspaceRfp(incoming: Rfp) {
    const before = rfpRef.current;
    if (!adoptWithNotice(incoming)) return;
    setCitationsKey((k) => k + 1);
    // A chat reply only carries slides (the workspace merges them into the revision it already had), so
    // fetch the server's copy to pick up its revision. A confirmed newer revision needs no refresh.
    const known = typeof before?.revision === "number" ? before.revision : null;
    if (known === null || typeof incoming.revision !== "number" || incoming.revision <= known) void refresh();
  }

  function startCreate(req: DraftRequest) {
    if (creatingRef.current) return;
    creatingRef.current = true;
    const seq = ++createSeq.current;
    const token = generation.current;
    const sentSummary = req.summary;
    const direction = approach.trim();
    if (direction) req.approach = direction;
    setCreating(true);
    setDraftError(null);
    setInfo(null);
    const current = () => alive.current && token === generation.current && seq === createSeq.current;
    const finish = () => {
      if (seq === createSeq.current) creatingRef.current = false;
      if (current()) setCreating(false);
    };
    api.createDraft(req).then(
      (created) => {
        finish();
        if (!current()) return;
        if (!usableRfp(created)) {
          setDraftError(BAD_DRAFT);
          return;
        }
        setDraftApproach(direction);
        onCreated(created, sentSummary);
      },
      (e: unknown) => {
        finish();
        if (current()) setDraftError(errorMessage(e));
      },
    );
  }

  function onCreated(created: Rfp, from: RequirementsSummary) {
    const cur = rfpRef.current;
    if (cur && cur.rfp_id === created.rfp_id) {
      adoptWithNotice(created);
    } else {
      // A brand new RFP replaces the one on screen: drop everything that belonged to the old one.
      refreshSeq.current += 1;
      rfpRef.current = created;
      setRfp(created);
      setNotice(null);
      setCitationsKey(0);
      setSelectedPos(null);
    }
    setDraftSummary(from);
    setDraftChoice(null);
    setSummaryChanged(null);
    setInfo(null);
    setStep(4);
    // Put the RFP in the URL without remounting (replaceState fires no hashchange).
    window.history.replaceState(null, "", formatRoute({ name: "rfp", rfpId: created.rfp_id }));
  }

  function onConfirmSummary(s: RequirementsSummary) {
    if (!deepEqual(summary, s)) setApproach("");
    setSummary(s);
    setPendingChoice(null);
    setDraftChoice(null);
    setSummaryChanged(null);
    setStep(2);
  }

  function onChoose(c: TemplateChoice) {
    if (creatingRef.current) {
      setInfo("A draft is being created. Wait for it to finish before choosing another template.");
      return;
    }
    setInfo(null);
    const cur = rfpRef.current;
    if (!cur) {
      setDraftChoice(c);
      return;
    }
    const k = choiceKey(c);
    if (cur.template_id === k.id && cur.template_version === k.version) {
      setDraftChoice(null);
      // Same template: the draft is only reused as-is if it was made from the summary now confirmed.
      if (summary && draftSummary && (!deepEqual(summary, draftSummary) || approach.trim() !== draftApproach)) setSummaryChanged(c);
      else {
        setSummaryChanged(null);
        setStep(4);
      }
      return;
    }
    setSummaryChanged(null);
    setPendingChoice(c);
  }

  const reachable = (n: number): boolean => {
    if (n === 1) return !deepLink;
    if (n === 2) return summary !== null;
    if (n === 3) return summary !== null && (rfp !== null || draftChoice !== null || step >= 3);
    return rfp !== null;
  };
  const stepItems = STEPS.map<StepItem>((s, i) => ({
    id: s.id,
    label: i === 3 && rfp?.status === "in_review" ? "Inspect slides" : s.label,
    number: i + 1,
    state: i + 1 === step ? "current" : !reachable(i + 1) ? "upcoming" : i + 1 < step ? "done" : "available",
  })).filter(item => !deepLink || (item.number ?? 0) >= 4);
  function goToStep(id: string) {
    const n = STEPS.findIndex((s) => s.id === id) + 1;
    if (n > 0 && reachable(n)) setStep(n);
  }

  // Focus moves to the step heading when the step changes (not on first render).
  useEffect(() => {
    if (previousStep.current === step) return;
    previousStep.current = step;
    stepHeading.current?.focus();
  }, [step]);

  // The header's Send for review / Return to draft button goes to step 4 and focuses the review name field.
  useEffect(() => {
    if (reviewTick === 0) return;
    root.current?.querySelector<HTMLInputElement>("#review-name-submit, #review-name-return")?.focus();
  }, [reviewTick]);

  const approved = rfp?.status === "final";
  const stepLabel = approved ? (step === 5 ? "Approval & downloads" : "Response deck") : stepItems.find(item => item.number === step)?.label ?? STEPS[step - 1].label;
  const rfpTitle = rfp ? text(rfp.title) : "";
  useEffect(() => {
    document.title = rfpTitle ? `${stepLabel} - ${rfpTitle} - RFP Assistant` : `${stepLabel} - RFP Assistant`;
  }, [stepLabel, rfpTitle]);

  const status = rfp?.status;
  const headerRight = (
    <>
      {rfp && (
        <>
          {(status === "draft" || status === "in_review") && (
            <button
              type="button"
              className="btn"
              onClick={() => {
                setStep(4);
                setReviewTick((n) => n + 1);
              }}
            >
              {status === "draft" ? "Send for review" : "Return to draft"}
            </button>
          )}
          {!approved && step !== 5 && <button type="button" className="btn btn-primary" onClick={() => setStep(5)}>
            Final approval
          </button>}
          {step !== 5 && <div
            style={{ position: "relative" }}
            onKeyDown={(e) => {
              if (e.key === "Escape" && exportOpen) {
                setExportOpen(false);
                exportToggle.current?.focus();
              }
            }}
          >
            <button
              type="button"
              ref={exportToggle}
              className="btn"
              aria-expanded={exportOpen}
              aria-controls="export-menu"
              onClick={() => setExportOpen((o) => !o)}
            >
              Export
            </button>
            {exportOpen && (
              <div id="export-menu" className="card stack">
                <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
                  {EXPORTS.map(({ format, label }) => (
                    <li key={format}>
                      <ExportLink href={api.exportUrl(rfp.rfp_id, format)} format={format} id={rfp.rfp_id}>
                        Export {label}
                      </ExportLink>
                    </li>
                  ))}
                </ul>
                <p className="hint">PDF and PNG need LibreOffice on the server.</p>
              </div>
            )}
          </div>}
        </>
      )}
    </>
  );

  const title = rfp
    ? rfpTitle || "Untitled RFP"
    : deepLink
      ? load.state === "loading"
        ? "Loading RFP"
        : "RFP"
      : "New RFP";

  let content: ReactNode;
  if (deepLink && !rfp) {
    if (load.state === "loading") content = <p role="status">Loading this RFP...</p>;
    else if (load.state === "notfound")
      content = (
        <div className="stack">
          <div role="alert" className="alert alert-error">
            This RFP was not found. It may have been removed, or the link is wrong.
          </div>
          <p>
            <a href="#/rfps">Back to the RFP list</a>
          </p>
        </div>
      );
    else
      content = (
        <div className="stack">
          <div role="alert" className="alert alert-error">
            {load.message ?? GENERIC_ERROR}
          </div>
          <div>
            <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
              Retry
            </button>
          </div>
        </div>
      );
  } else {
    content = (
      <div className={step <= 3 ? "workflow-workspace with-guide" : "workflow-workspace"}>
        <div className="workflow-intro">
          <p>RFP workspace <span aria-hidden="true">/</span> {approved ? rfpTitle : `Step ${step} of ${STEPS.length}`}</p>
          <h2 ref={stepHeading} tabIndex={-1}>{stepLabel}</h2>
          {step === 1 && <p>Upload the buyer’s document and check the extracted requirements. Your RFP is saved when you start its draft.</p>}
          {step === 2 && <p>Check the scope, constraints and evaluation criteria below. These guide the template suggestions and first draft.</p>}
        </div>
        <div className="workflow-task stack">
        {notice && (
          <div role="alert" className="alert alert-error stack">
            <span>{notice}</span>
            <div>
              <button type="button" className="btn" onClick={() => void refresh()}>
                Reload this RFP
              </button>
            </div>
          </div>
        )}

        {!deepLink && (
          <Pane id="upload" active={step === 1}>
            <RequirementsPanel api={api} onConfirm={onConfirmSummary} />
          </Pane>
        )}

        {step === 2 && summary && (
          <SummaryView summary={summary} onContinue={() => setStep(3)} onEdit={() => setStep(1)}>
            <ApproachEditor api={api} summary={summary} value={approach} onChange={setApproach} />
          </SummaryView>
        )}

        {summary && (
          <Pane id="template" active={step === 3} className="stack">
            <TemplatePicker api={api} summary={summary} onChoose={onChoose} />
            {info && <p role="status">{info}</p>}
            {summaryChanged && (
              <div role="alertdialog" aria-labelledby="summary-changed-title" className="alert stack">
                <p id="summary-changed-title">
                  {!deepEqual(summary, draftSummary) ? "Your summary changed since this draft was created." : "Your approach changed since this draft was created."} The existing draft still reflects the previous instructions.
                </p>
                <div>
                  <button type="button" className="btn" onClick={() => setSummaryChanged(null)}>
                    Keep the existing draft
                  </button>{" "}
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      setDraftChoice(summaryChanged);
                      setSummaryChanged(null);
                    }}
                  >
                    Create a new draft from the new summary
                  </button>
                </div>
              </div>
            )}
            {pendingChoice && (
              <div role="alertdialog" aria-labelledby="confirm-title" className="alert stack">
                <p id="confirm-title">
                  You already have a draft. Using a different template creates a new draft; your current draft is left
                  as it is.
                </p>
                <div>
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => {
                      setDraftChoice(pendingChoice);
                      setPendingChoice(null);
                    }}
                  >
                    Create a new draft with this template
                  </button>{" "}
                  <button type="button" className="btn" onClick={() => setPendingChoice(null)}>
                    Keep my current draft
                  </button>
                </div>
              </div>
            )}
            {draftChoice && (
              <StartDraft
                key={`${choiceKey(draftChoice).id}:${choiceKey(draftChoice).version}`}
                summary={summary}
                choice={draftChoice}
                creating={creating}
                error={draftError}
                onStart={startCreate}
                onCancel={rfp ? () => setDraftChoice(null) : null}
              />
            )}
          </Pane>
        )}

        {rfp && (
          <Pane id="draft" active={step === 4} className="stack">
            <div style={{ display: "flex", flexWrap: "wrap", gap: 16, alignItems: "flex-start" }}>
              <div style={{ flex: "2 1 22rem", minWidth: 0 }}>
                <DraftWorkspace key={rfp.rfp_id} api={api} rfp={rfp} onRfp={onWorkspaceRfp} onSelectPosition={setSelectedPos} />
              </div>
              <div style={{ flex: "1 1 16rem", minWidth: 0 }}>
                <CitationsPanel
                  key={rfp.rfp_id}
                  api={api}
                  rfpId={rfp.rfp_id}
                  position={selectedPos}
                  refreshKey={citationsKey}
                />
              </div>
            </div>
            {!approved && <ReviewBar key={rfp.rfp_id} api={api} rfp={rfp} onRfp={(r) => void adoptWithNotice(r)} />}
          </Pane>
        )}

        {rfp && step === 5 && (
          <FinalizePanel key={rfp.rfp_id} api={api} rfp={rfp} onRfp={(r) => void adoptWithNotice(r)} />
        )}
        </div>
        {step <= 3 && <WorkflowGuide />}
      </div>
    );
  }

  return (
    <div ref={root} className="workflow-shell">
      <AppShell
        nav={[
          { id: "dashboard", label: "Dashboard", href: "#/" },
          { id: "rfps", label: "All RFPs", href: "#/rfps" },
          { id: "templates", label: "Templates", href: "#/templates" },
          { id: "library", label: "Library", href: "#/library" },
          { id: "approvals", label: "Approvals", href: "#/approvals" },
        ]}
        steps={stepItems}
        responseViews={approved && (
          <ul className="approved-nav">
            {[{ id: 4, title: "Response deck" }, { id: 5, title: "Approval & downloads" }].map(view => (
              <li key={view.id}><button type="button" className="rail-link" aria-current={view.id === step ? "page" : undefined} onClick={() => setStep(view.id)}>{view.title}</button></li>
            ))}
          </ul>
        )}
        onStepClick={goToStep}
        header={{
          title,
          status: rfp?.status,
          right: headerRight,
        }}
      >
        <ErrorBoundary onReset={onStartOver}>{content}</ErrorBoundary>
      </AppShell>
    </div>
  );
}

export function WorkflowPage({ api, rfpId }: { api: Api; rfpId?: string }) {
  const [epoch, setEpoch] = useState(0);
  // Keyed by RFP and epoch: a different rfpId (or Start over) remounts everything, so no per-RFP state,
  // generation counter or in-flight reply can leak into the next RFP.
  return <Workflow key={`${rfpId ?? "new"}:${epoch}`} api={api} rfpId={rfpId} onStartOver={() => setEpoch((n) => n + 1)} />;
}

