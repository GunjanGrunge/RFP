import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/types";
import type { Api, ExportFormat, Rfp, Template } from "../api/types";
import { isBlankName } from "../lib/names";
import { isStaleError } from "./ReviewBar";
import { DateText } from "../pages/RfpList";
import { ExportLink } from "./ExportLink";
import { TemplatePreview } from "./TemplatePreview";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";
const NOT_CONFIRMED = "The server did not confirm this change, so it is not shown as done. Reload and check before trying again.";

function errorMessage(e: unknown): string {
  if (e instanceof ApiError && e.detail) return e.detail;
  return GENERIC_ERROR;
}

// One shared rule for blank names (client mirror of the server's); kept exported so older imports work.
export { isBlankName };

const FORMATS: { format: ExportFormat; label: string }[] = [
  { format: "pptx", label: "PPTX" },
  { format: "docx", label: "DOCX" },
  { format: "pdf", label: "PDF" },
  { format: "png", label: "PNG" },
];

export function FinalizePanel({ api, rfp, onRfp }: { api: Api; rfp: Rfp; onRfp: (rfp: Rfp) => void }) {
  const [template, setTemplate] = useState<Template | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [approverName, setApproverName] = useState("");
  const [finalName, setFinalName] = useState("");
  const [busy, setBusy] = useState<null | "approve" | "finalize" | "reload">(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionStale, setActionStale] = useState(false);
  const inFlight = useRef(false);
  const [stateRfpId, setStateRfpId] = useState(rfp.rfp_id);
  const live = useRef({ rfpId: rfp.rfp_id, templateId: "", version: -1 });
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  if (stateRfpId !== rfp.rfp_id) {
    // A different RFP is on screen: nothing typed or fetched for the old one may carry over.
    setStateRfpId(rfp.rfp_id);
    setTemplate(null);
    setPreviewOpen(false);
    setLoadError(null);
    setApproverName("");
    setFinalName("");
    setBusy(null);
    setActionError(null);
    setActionStale(false);
    inFlight.current = false;
  }
  live.current = {
    rfpId: rfp.rfp_id,
    templateId: template?.template_id ?? "",
    version: template?.version ?? -1,
  };

  const templateId = rfp.template_id;
  const templateVersion = rfp.template_version;

  useEffect(() => {
    setTemplate(null);
    setLoadError(null);
    if (templateId === null || templateVersion === null) {
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api.getTemplate(templateId, templateVersion).then(
      (t) => {
        if (cancelled) return;
        if (!t || t.template_id !== templateId || t.version !== templateVersion) {
          setLoadError(NOT_CONFIRMED);
        } else {
          setTemplate(t);
        }
        setLoading(false);
      },
      (e: unknown) => {
        if (cancelled) return;
        setLoadError(errorMessage(e));
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [api, rfp.rfp_id, templateId, templateVersion, attempt]);

  const isFinal = rfp.status === "final";
  const isApproved = template?.status === "approved";
  const needsApproval = template !== null && template.status === "draft";

  async function approve() {
    if (inFlight.current || !template || isBlankName(approverName)) return;
    inFlight.current = true;
    const sent = { rfpId: rfp.rfp_id, templateId: template.template_id, version: template.version };
    const isCurrent = () =>
      mounted.current &&
      live.current.rfpId === sent.rfpId &&
      live.current.templateId === sent.templateId &&
      live.current.version === sent.version;
    setBusy("approve");
    setActionError(null);
    try {
      const result = await api.approveTemplate(sent.templateId, sent.version, approverName.trim());
      if (!isCurrent()) return;
      if (
        result &&
        result.status === "approved" &&
        result.template_id === sent.templateId &&
        result.version === sent.version
      ) {
        setTemplate(result);
      } else {
        setActionError(NOT_CONFIRMED);
      }
    } catch (e) {
      if (isCurrent()) setActionError(errorMessage(e));
    } finally {
      if (isCurrent()) {
        inFlight.current = false;
        setBusy(null);
      }
    }
  }

  async function finalize() {
    if (inFlight.current || !isApproved || isFinal || isBlankName(finalName)) return;
    inFlight.current = true;
    const sentRfpId = rfp.rfp_id;
    const isCurrent = () => mounted.current && live.current.rfpId === sentRfpId;
    setBusy("finalize");
    setActionError(null);
    setActionStale(false);
    try {
      const result = await api.finalize(sentRfpId, finalName.trim());
      if (!isCurrent()) return;
      if (result && result.status === "final" && result.rfp_id === sentRfpId) {
        onRfp(result);
      } else {
        setActionError(NOT_CONFIRMED);
      }
    } catch (e) {
      if (isCurrent()) {
        setActionError(errorMessage(e));
        setActionStale(isStaleError(e));
      }
    } finally {
      if (isCurrent()) {
        inFlight.current = false;
        setBusy(null);
      }
    }
  }

  async function reload() {
    if (inFlight.current) return;
    inFlight.current = true;
    const sentRfpId = rfp.rfp_id;
    const isCurrent = () => mounted.current && live.current.rfpId === sentRfpId;
    setBusy("reload");
    try {
      const result = await api.getRfp(sentRfpId);
      if (!isCurrent()) return;
      if (result && typeof result === "object" && result.rfp_id === sentRfpId && Array.isArray(result.slides)) {
        setActionError(null);
        setActionStale(false);
        onRfp(result);
      } else {
        setActionError(NOT_CONFIRMED);
        setActionStale(false);
      }
    } catch (e) {
      if (isCurrent()) {
        setActionError(errorMessage(e));
        setActionStale(false);
      }
    } finally {
      if (isCurrent()) {
        inFlight.current = false;
        setBusy(null);
      }
    }
  }

  let blockReason: string | null = null;
  if (isFinal) blockReason = "This RFP is already final.";
  else if (templateId === null || templateVersion === null) blockReason = "This RFP has no template, so it cannot be finalized.";
  else if (loading) blockReason = "Waiting for the template to load.";
  else if (loadError) blockReason = "The template could not be loaded, so finalizing is unavailable.";
  else if (needsApproval) blockReason = "The template must be approved by a person before this RFP can be finalized.";
  const finalizeDisabled = busy !== null || blockReason !== null || isBlankName(finalName);

  const downloads = (
    <section className="card release-downloads" aria-label="Download response">
      <h3>Download response</h3>
      <p>Choose a format for your {isFinal ? "approved response" : "current response"}.</p>
      <ul>{FORMATS.map(({ format, label }) => (
        <li key={format}><ExportLink href={api.exportUrl(rfp.rfp_id, format)} format={format} id={rfp.rfp_id}>
          <strong>Download {label}</strong><span aria-hidden="true">↓</span>
        </ExportLink></li>
      ))}</ul>
      <small>PNG downloads as a ZIP of slide images. PDF and PNG require LibreOffice on the server.</small>
    </section>
  );

  if (isFinal) return (
    <div className="release-layout">
      <section className="card release-record" aria-labelledby="approval-heading">
        <span className="release-status">✓ Approved</span>
        <h3 id="approval-heading">Approval record</h3>
        <p>This response is locked for editing and ready to download.</p>
        <dl>
          <dt>Approved by</dt><dd>{rfp.finalized_by || "Not recorded"}</dd>
          <dt>Approval date</dt><dd>{rfp.finalized_at ? <DateText value={rfp.finalized_at} /> : "Not recorded"}</dd>
          <dt>Prepared by</dt><dd>{rfp.created_by || "Not recorded"}</dd>
          <dt>Slides</dt><dd>{rfp.slides.length}</dd>
          <dt>Template</dt><dd>{template ? <>{template.name} · v{template.version}</> : loadError ? <>Unavailable <button type="button" className="text-action" onClick={() => setAttempt(n => n + 1)}>Retry</button></> : templateId && templateVersion != null ? "Loading template…" : "Not recorded"}</dd>
        </dl>
      </section>
      {downloads}
    </div>
  );

  return (
    <section className="stack" aria-labelledby="fp-heading">
      <h2 id="fp-heading">Finalize</h2>
      <p>{rfp.status === "in_review" ? (rfp.submitted_by ? `Submitted for review by ${rfp.submitted_by}.` : "This response is in review.") : "This response is a draft."} Review the slides and sources before signing off.</p>

      <div className="stack">
        <h3>Template</h3>
        {loading && <p role="status">Loading template...</p>}
        {loadError && (
          <>
            <div role="alert" className="alert alert-error">
              {loadError}
            </div>
            <div>
              <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
                Retry
              </button>
            </div>
          </>
        )}
        {template && (
          <div className="card">
            <strong>{template.name}</strong>
            <button type="button" className="text-action" onClick={() => setPreviewOpen(true)}>Preview template</button>
            <div>
              Version {template.version}, status: {template.status}
            </div>
            {template.source === "ai" && template.status === "draft" && (
              <span className="badge badge-ai">AI-proposed, draft until a person approves it</span>
            )}
          </div>
        )}
      </div>

      {needsApproval && (
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void approve();
          }}
        >
          <h3>Approve this template</h3>
          <div className="field">
            <label htmlFor="fp-approver">Your name (approver)</label>
            <small id="fp-approver-help">Enter your name if you have reviewed this template and approve its use.</small>
            <input
              id="fp-approver"
              maxLength={200}
              aria-describedby="fp-approver-help"
              type="text"
              value={approverName}
              disabled={isFinal || busy !== null}
              onChange={(e) => setApproverName(e.target.value)}
            />
          </div>
          <div>
            <button
              type="submit"
              className="btn"
              disabled={isFinal || busy !== null || isBlankName(approverName)}
            >
              Approve this template
            </button>
          </div>
        </form>
      )}

      <form
        className="stack"
        onSubmit={(e) => {
          e.preventDefault();
          void finalize();
        }}
      >
        <h3>Finalize this RFP</h3>
        <p>
          Finalize after reviewing the deck. This records your approval and locks the slides for editing.
        </p>
        <div className="field">
          <label htmlFor="fp-name">Your name</label>
          <small id="fp-name-help">Enter your name as the person approving this response. It will appear in the approval record.</small>
          <input
            id="fp-name"
            maxLength={200}
            aria-describedby="fp-name-help"
            type="text"
            value={finalName}
            disabled={isFinal || busy !== null}
            onChange={(e) => setFinalName(e.target.value)}
          />
        </div>
        {blockReason && <p className="hint">{blockReason}</p>}
        <div>
          <button type="submit" className="btn btn-primary" disabled={finalizeDisabled}>
            Finalize RFP
          </button>
        </div>
        {busy && <p role="status">{busy === "approve" ? "Approving..." : busy === "reload" ? "Reloading..." : "Finalizing..."}</p>}
        {actionError && (
          <div role="alert" className="alert alert-error stack">
            <span>{actionError}</span>
            {actionStale && (
              <div>
                <button type="button" className="btn" disabled={busy !== null} onClick={() => void reload()}>
                  Reload this RFP
                </button>
              </div>
            )}
          </div>
        )}
      </form>

      {downloads}
      {template && previewOpen && <TemplatePreview template={template} onClose={() => setPreviewOpen(false)} />}
    </section>
  );
}
