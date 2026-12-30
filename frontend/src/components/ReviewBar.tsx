import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { ApiError } from "../api/types";
import type { Api, Rfp } from "../api/types";
import { isBlankName } from "../lib/names";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";
const NOT_CONFIRMED =
  "The server did not confirm this change, so it is not shown as done. Reload and check before trying again.";

/** A stale copy: HTTP 409, or a message saying the RFP changed / should be reloaded. */
export function isStaleError(e: unknown): boolean {
  if (!(e instanceof ApiError)) return false;
  if (e.status === 409) return true;
  return /\b(changed|reload|stale)\b/i.test(e.detail ?? "");
}

function describe(e: unknown): { text: string; stale: boolean } {
  if (e instanceof ApiError && e.detail) return { text: e.detail, stale: isStaleError(e) };
  return { text: GENERIC_ERROR, stale: false };
}

type Kind = "submit" | "return";

export function ReviewBar({ api, rfp, onRfp }: { api: Api; rfp: Rfp; onRfp: (rfp: Rfp) => void }) {
  const [submitName, setSubmitName] = useState("");
  const [returnName, setReturnName] = useState("");
  const [busy, setBusy] = useState<Kind | "reload" | null>(null);
  const [error, setError] = useState<{ text: string; stale: boolean } | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const live = useRef(`${rfp.rfp_id}|${rfp.status}`);
  const [stateKey, setStateKey] = useState(`${rfp.rfp_id}|${rfp.status}`);
  const [stateRfpId, setStateRfpId] = useState(rfp.rfp_id);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const key = `${rfp.rfp_id}|${rfp.status}`;
  if (stateKey !== key) {
    // A different RFP, or the same RFP in another status (the other form): nothing typed or in flight
    // for the old one may carry over, so a name typed in one field is never reused in the other.
    setStateKey(key);
    setSubmitName("");
    setReturnName("");
    setBusy(null);
    setError(null);
    inFlight.current = false;
    if (stateRfpId !== rfp.rfp_id) {
      setStateRfpId(rfp.rfp_id);
      setInfo(null);
    }
  }
  live.current = key;

  const status = rfp.status;

  async function act(kind: Kind) {
    if (inFlight.current) return;
    const typed = kind === "submit" ? submitName : returnName;
    if (isBlankName(typed)) {
      setInfo(null);
      setError({ text: "Enter your name to continue.", stale: false });
      return;
    }
    inFlight.current = true;
    const sentId = rfp.rfp_id;
    const sentKey = `${rfp.rfp_id}|${rfp.status}`;
    const expected = kind === "submit" ? "in_review" : "draft";
    const isCurrent = () => mounted.current && live.current === sentKey;
    setBusy(kind);
    setError(null);
    setInfo(null);
    try {
      const result =
        kind === "submit"
          ? await api.submitForReview(sentId, typed.trim())
          : await api.returnToDraft(sentId, typed.trim());
      if (!isCurrent()) return;
      if (result && typeof result === "object" && result.rfp_id === sentId && result.status === expected) {
        if (kind === "submit") setSubmitName("");
        else setReturnName("");
        setInfo(kind === "submit" ? "Sent for review." : "Returned to draft.");
        onRfp(result);
      } else {
        setError({ text: NOT_CONFIRMED, stale: false });
      }
    } catch (e) {
      if (isCurrent()) setError(describe(e));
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
    const sentId = rfp.rfp_id;
    const sentKey = `${rfp.rfp_id}|${rfp.status}`;
    const isCurrent = () => mounted.current && live.current === sentKey;
    setBusy("reload");
    try {
      const result = await api.getRfp(sentId);
      if (!isCurrent()) return;
      if (result && typeof result === "object" && result.rfp_id === sentId && Array.isArray(result.slides)) {
        setError(null);
        setInfo("Reloaded the latest version.");
        onRfp(result);
      } else {
        setError({ text: NOT_CONFIRMED, stale: false });
      }
    } catch (e) {
      if (isCurrent()) setError(describe(e));
    } finally {
      if (isCurrent()) {
        inFlight.current = false;
        setBusy(null);
      }
    }
  }

  const disabled = busy !== null;
  const field = (kind: Kind) => {
    const isSubmit = kind === "submit";
    const id = isSubmit ? "review-name-submit" : "review-name-return";
    return (
      <form
        className="stack"
        noValidate
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          void act(kind);
        }}
      >
        <div className="field">
          <label htmlFor={id}>{isSubmit ? "Your name (sending for review)" : "Your name (returning to draft)"}</label>
          <input
            id={id}
            maxLength={200}
            type="text"
            value={isSubmit ? submitName : returnName}
            disabled={disabled}
            onChange={(e) => (isSubmit ? setSubmitName(e.target.value) : setReturnName(e.target.value))}
          />
          <small>{isSubmit ? "Your name appears on the review submission." : "Enter your name to reopen this response for editing."}</small>
        </div>
        <div>
          <button type="submit" className="btn" disabled={disabled}>
            {isSubmit ? "Send for review" : "Return to draft"}
          </button>
        </div>
      </form>
    );
  };

  return (
    <section className="card stack" aria-labelledby="review-heading">
      <h2 id="review-heading" tabIndex={-1}>
        Review
      </h2>
      {status === "draft" && (
        <>
          <p>Send the response to the Approvals queue. Slide edits and chat pause during review.</p>
          {field("submit")}
        </>
      )}
      {status === "in_review" && (
        <>
          <p>This RFP is in review. You can return it to draft to keep editing.</p>
          {field("return")}
        </>
      )}
      {status === "final" && <p>This RFP is final, so it can no longer be sent for review or returned to draft.</p>}
      {status !== "draft" && status !== "in_review" && status !== "final" && (
        <p>The review state of this RFP is unknown, so no review actions are offered.</p>
      )}
      {busy && busy !== "reload" && <p role="status">{busy === "submit" ? "Sending for review..." : "Returning to draft..."}</p>}
      {info && !busy && <p role="status">{info}</p>}
      {error && (
        <div role="alert" className="alert alert-error stack">
          <span>{error.text}</span>
          {error.stale && (
            <div>
              <button type="button" className="btn" disabled={disabled} onClick={() => void reload()}>
                Reload this RFP
              </button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
