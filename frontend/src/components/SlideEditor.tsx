import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/types";
import type { Api, Rfp, RfpSlide, SlidePatch } from "../api/types";
import { isBlankName } from "../lib/names";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";
const MAX_TITLE = 200;
const MAX_BODY = 5000;

function errorMessage(e: unknown): string {
  if (e instanceof ApiError && e.detail) return e.detail;
  return GENERIC_ERROR;
}

// An unsaved buffer keeps the slide text it was started from (baseTitle/baseBody). If the slide at
// that position no longer has that text (a chat reply renamed or renumbered it), the buffer is dropped.
interface Draft {
  title: string;
  body: string;
  baseTitle: string;
  baseBody: string;
}

interface Info {
  rfpId: string;
  position: number;
  text: string;
}

/**
 * Whether a server reply for an RFP may replace what the caller currently knows.
 * Same rfp_id is required; when both carry a numeric revision the reply must not be older.
 */
export function acceptRfpReply(current: Rfp, incoming: Rfp): boolean {
  if (!current || !incoming || incoming.rfp_id !== current.rfp_id) return false;
  if (typeof current.revision !== "number" || typeof incoming.revision !== "number") return true;
  return incoming.revision >= current.revision;
}

function findSlide(rfp: Rfp, position: number): RfpSlide | undefined {
  const slides = Array.isArray(rfp?.slides) ? rfp.slides : [];
  return slides.find((s) => s && typeof s === "object" && s.position === position);
}

const text = (v: unknown) => (typeof v === "string" ? v : "");

export function SlideEditor({
  api,
  rfp,
  position,
  onRfp,
}: {
  api: Api;
  rfp: Rfp;
  position: number;
  onRfp: (rfp: Rfp) => void;
}) {
  const rfpId = rfp.rfp_id;
  // Unsaved edits are kept per slide of the current RFP (so switching away and back loses nothing);
  // they are dropped on Save, on Discard, or when the RFP changes.
  const [drafts, setDrafts] = useState<{ rfpId: string; byPosition: Record<number, Draft> }>({
    rfpId,
    byPosition: {},
  });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<Info | null>(null);
  const titleRef = useRef<HTMLInputElement>(null);

  // The newest rfp this editor has seen (props or accepted replies); never goes backwards.
  const latestRfp = useRef(rfp);
  if (latestRfp.current.rfp_id !== rfp.rfp_id || acceptRfpReply(latestRfp.current, rfp)) latestRfp.current = rfp;
  // Request sequence: with no revisions, a reply older than one already applied is ignored.
  const requestSeq = useRef(0);
  const appliedSeq = useRef(0);

  // rfpGeneration: bumped on rfp_id change and on unmount. A successful reply for the same rfp is the
  // server's truth and is passed to the parent even if the user has since selected another slide.
  // viewGeneration: bumped on rfp_id/position change and on unmount. Busy state and errors belong to
  // the visible slide, so a late error (or busy reset) for a slide no longer shown is dropped silently.
  const rfpGeneration = useRef(0);
  const viewGeneration = useRef(0);
  const inFlight = useRef(false);

  useEffect(() => {
    rfpGeneration.current += 1;
    return () => {
      rfpGeneration.current += 1;
    };
  }, [rfpId]);

  useEffect(() => {
    viewGeneration.current += 1;
    inFlight.current = false;
    setBusy(false);
    setError(null);
    setInfo(null);
    return () => {
      viewGeneration.current += 1;
    };
  }, [rfpId, position]);

  useEffect(() => {
    setDrafts((d) => (d.rfpId === rfpId ? d : { rfpId, byPosition: {} }));
  }, [rfpId]);

  const slide = findSlide(rfp, position);
  const storedTitle = text(slide?.title);
  const storedBody = text(slide?.body);
  const rawDraft = drafts.rfpId === rfpId ? drafts.byPosition[position] : undefined;
  const drifted = !!slide && !!rawDraft && (rawDraft.baseTitle !== storedTitle || rawDraft.baseBody !== storedBody);

  // Declared after the view-reset effect so its notice survives the reset on the same commit.
  useEffect(() => {
    if (!drifted) return;
    setDrafts((d) => {
      if (d.rfpId !== rfpId) return d;
      const byPosition = { ...d.byPosition };
      delete byPosition[position];
      return { rfpId, byPosition };
    });
    setInfo({
      rfpId,
      position,
      text: `Your unsaved changes to slide ${position} were discarded because the slide changed`,
    });
  }, [drifted, rfpId, position]);

  if (!slide) {
    return (
      <section className="stack" aria-labelledby="editor-heading">
        <h3 id="editor-heading">Edit slide</h3>
        <p className="hint">No slide selected.</p>
      </section>
    );
  }

  const draft = drifted ? undefined : rawDraft;
  const titleValue = draft ? draft.title : storedTitle;
  const bodyValue = draft ? draft.body : storedBody;
  const dirty = !!draft && (draft.title !== storedTitle || draft.body !== storedBody);
  const readOnly = rfp.status !== "draft";
  const knownStatus = rfp.status === "in_review" || rfp.status === "final";
  const liveText = busy ? "Saving slide..." : info && info.rfpId === rfpId && info.position === position ? info.text : "";

  function setDraftAt(at: number, next: Draft | null) {
    setDrafts((d) => {
      const base = d.rfpId === rfpId ? d.byPosition : {};
      const byPosition = { ...base };
      if (next) byPosition[at] = next;
      else delete byPosition[at];
      return { rfpId, byPosition };
    });
  }
  const setDraft = (next: Draft | null) => setDraftAt(position, next);
  const edit = (title: string, body: string) => {
    setInfo(null);
    setDraft({
      title,
      body,
      baseTitle: draft ? draft.baseTitle : storedTitle,
      baseBody: draft ? draft.baseBody : storedBody,
    });
  };

  function discard() {
    if (busy) return;
    setDraft(null);
    setError(null);
    setInfo(null);
    titleRef.current?.focus();
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (readOnly || inFlight.current || !dirty) return;
    const newTitle = titleValue.trim();
    if (isBlankName(newTitle)) {
      setError("The title cannot be blank.");
      return;
    }
    if (newTitle.length > MAX_TITLE) {
      setError(`The title can be at most ${MAX_TITLE} characters.`);
      return;
    }
    if (bodyValue.length > MAX_BODY) {
      setError(`The body can be at most ${MAX_BODY} characters.`);
      return;
    }
    const patch: SlidePatch = {};
    if (newTitle !== storedTitle) patch.title = newTitle;
    if (bodyValue !== storedBody) patch.body = bodyValue;
    if (patch.title === undefined && patch.body === undefined) {
      // Only whitespace around the title differed: nothing to send. Drop the buffer and say so.
      setDraft(null);
      setInfo({ rfpId, position, text: "No changes to save" });
      return;
    }

    const sentTitle = titleValue;
    const sentBody = bodyValue;
    const seq = ++requestSeq.current;
    const rfpToken = rfpGeneration.current;
    const viewToken = viewGeneration.current;
    const savedPosition = position;
    inFlight.current = true;
    setBusy(true);
    setError(null);
    try {
      const result = await api.updateSlide(rfpId, savedPosition, patch);
      if (rfpToken !== rfpGeneration.current) return; // rfp changed or unmounted: drop
      if (!result || result.rfp_id !== rfpId || !Array.isArray(result.slides)) {
        if (viewToken === viewGeneration.current) setError("The server sent an unexpected reply. Please try again.");
        return;
      }
      // Superseded (older revision than what we already know, or an older request than one applied): drop quietly.
      if (!acceptRfpReply(latestRfp.current, result) || seq < appliedSeq.current) return;
      appliedSeq.current = seq;
      latestRfp.current = result;
      // Saved on the server: clear only that slide's buffer, and only if it still holds what was sent.
      // Newer typing is kept and rebased onto the saved slide so it stays "unsaved" instead of lost.
      setDrafts((d) => {
        const cur = d.rfpId === rfpId ? d.byPosition[savedPosition] : undefined;
        if (!cur) return d;
        const byPosition = { ...d.byPosition };
        if (cur.title === sentTitle && cur.body === sentBody) delete byPosition[savedPosition];
        else {
          const saved = findSlide(result, savedPosition);
          byPosition[savedPosition] = { ...cur, baseTitle: text(saved?.title), baseBody: text(saved?.body) };
        }
        return { rfpId, byPosition };
      });
      onRfp(result);
      if (viewToken === viewGeneration.current) {
        setInfo({ rfpId, position: savedPosition, text: "Saved" });
        titleRef.current?.focus();
      }
    } catch (err) {
      if (viewToken !== viewGeneration.current) return;
      setError(errorMessage(err));
    } finally {
      if (viewToken === viewGeneration.current) {
        inFlight.current = false;
        setBusy(false);
      }
    }
  }

  return (
    <section className="stack" aria-labelledby="editor-heading">
      <h3 id="editor-heading">
        Edit slide {position}{" "}
        {slide.edited === true && <span className="badge">Edited</span>}
      </h3>
      {rfp.status === "in_review" && <p role="status">This RFP is in review. Return to draft to edit.</p>}
      {rfp.status === "final" && <p role="status">Approved RFPs cannot be edited.</p>}
      {readOnly && !knownStatus && <p role="status">This RFP cannot be edited in its current state.</p>}
      <p role="status" aria-live="polite">
        {liveText}
      </p>
      <form className="stack" onSubmit={submit} noValidate>
        <div className="field">
          <label htmlFor="slide-title">Slide title</label>
          <input
            id="slide-title"
            ref={titleRef}
            type="text"
            value={titleValue}
            readOnly={readOnly || busy}
            onChange={(e) => edit(e.target.value, bodyValue)}
          />
        </div>
        <div className="field">
          <label htmlFor="slide-body">Slide body</label>
          <textarea
            id="slide-body"
            rows={6}
            value={bodyValue}
            readOnly={readOnly || busy}
            onChange={(e) => edit(titleValue, e.target.value)}
          />
        </div>
        {dirty && !readOnly && <p role="status">You have unsaved changes. Nothing is saved until you click Save changes.</p>}
        {error && (
          <div role="alert" className="alert alert-error">
            {error}
          </div>
        )}
        {!readOnly && (
          <div style={{ display: "flex", gap: "var(--space-2, 8px)" }}>
            <button type="submit" className="btn btn-primary" disabled={!dirty || busy}>
              {busy ? "Saving..." : "Save changes"}
            </button>
            <button type="button" className="btn" disabled={!dirty || busy} onClick={discard}>
              Discard
            </button>
          </div>
        )}
      </form>
    </section>
  );
}
