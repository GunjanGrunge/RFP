import { useEffect, useRef, useState } from "react";
import { ApiError } from "../api/types";
import type { Api, Citation, CitationsResult, SlideCitations } from "../api/types";

const GENERIC_ERROR = "Could not reach the server. Check that the backend is running and try again.";
const EXCERPT_LIMIT = 300;
const CARD_LIMIT = 25;

function errorMessage(e: unknown): string {
  if (e instanceof ApiError && e.detail) return e.detail;
  return GENERIC_ERROR;
}

function matches(n: number): string {
  return n === 1 ? "1 match" : `${n} matches`;
}

function str(v: unknown): string {
  return typeof v === "string" ? v : "";
}

interface CleanCitation {
  rfp_id: string;
  title: string | null;
  template_name: string;
  excerpt: string;
}

function cleanCitations(raw: unknown): CleanCitation[] {
  if (!Array.isArray(raw)) return [];
  const out: CleanCitation[] = [];
  for (const c of raw as Array<Partial<Citation> | null>) {
    if (!c || typeof c !== "object") continue;
    out.push({
      rfp_id: str(c.rfp_id),
      title: str(c.rfp_title).trim() || null,
      template_name: str(c.template_name).trim(),
      excerpt: str(c.excerpt),
    });
  }
  return out;
}

function CitationCard({ c }: { c: CleanCitation }) {
  const [expanded, setExpanded] = useState(false);
  const long = c.excerpt.length > EXCERPT_LIMIT;
  const shown = long && !expanded ? c.excerpt.slice(0, EXCERPT_LIMIT) + "..." : c.excerpt;
  return (
    <div className="card">
      <strong>{c.title ?? `Past RFP ${c.rfp_id}`}</strong>
      {c.title && c.rfp_id && <a className="text-action" href={`#/rfp/${encodeURIComponent(c.rfp_id)}`} target="_blank" rel="noopener noreferrer">Open source RFP ↗</a>}
      {c.title !== null && c.rfp_id && <div className="hint">ID: {c.rfp_id}</div>}
      {c.template_name && (
        <div>
          <span className="badge">{c.template_name}</span>
        </div>
      )}
      <p style={{ overflowWrap: "anywhere", whiteSpace: "pre-wrap" }}>{shown}</p>
      {long && (
        <button type="button" className="btn" onClick={() => setExpanded((v) => !v)}>
          {expanded ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}

export function CitationsPanel({
  api,
  rfpId,
  position,
  refreshKey,
}: {
  api: Api;
  rfpId: string;
  position: number | null;
  refreshKey: number;
}) {
  const [result, setResult] = useState<CitationsResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [showAll, setShowAll] = useState(false);

  // Bumped whenever the request identity changes and on unmount; a reply applies only if still current.
  const generation = useRef(0);

  useEffect(() => {
    generation.current += 1;
    const token = generation.current;
    setResult(null);
    setError(null);
    api
      .getCitations(rfpId)
      .then((r) => {
        if (token !== generation.current) return;
        if (!r || typeof r !== "object") {
          setError("The server sent an unexpected reply. Please try again.");
          return;
        }
        setResult(r);
      })
      .catch((e) => {
        if (token !== generation.current) return;
        setError(errorMessage(e));
      });
    return () => {
      generation.current += 1;
    };
  }, [api, rfpId, refreshKey, attempt]);

  useEffect(() => {
    setShowAll(false);
  }, [rfpId, position, refreshKey]);

  let body: React.ReactNode;
  if (error) {
    body = (
      <div className="stack">
        <div role="alert" className="alert alert-error">
          {error}
        </div>
        <div>
          <button type="button" className="btn" onClick={() => setAttempt((n) => n + 1)}>
            Retry
          </button>
        </div>
      </div>
    );
  } else if (!result) {
    body = <p role="status">Loading citations...</p>;
  } else {
    const slides: SlideCitations[] = Array.isArray(result.slides) ? result.slides : [];
    const total = typeof result.total_matches === "number" ? result.total_matches : 0;
    const slide = position === null ? undefined : slides.find((s) => s && s.position === position);
    let slideView: React.ReactNode;
    if (position === null) {
      slideView = <p>Select a slide</p>;
    } else if (!slide) {
      slideView = <p>No citation data for this slide</p>;
    } else {
      const cites = cleanCitations(slide.citations);
      const visible = showAll ? cites : cites.slice(0, CARD_LIMIT);
      slideView = (
        <div className="stack">
          {slide.edited === true && (
            <div role="status" className="alert">
              Edited since drafting: these sources may no longer match the text
            </div>
          )}
          {slide.model_generated === true && (
            <p>
              <span className="badge badge-ai">Model-generated (no past RFP source)</span>
            </p>
          )}
          <p>
            <strong>{matches(cites.length)} from past RFPs</strong>
          </p>
          <ul
            aria-label="Matches for this slide"
            className="stack"
            style={{ listStyle: "none", padding: 0, margin: 0 }}
          >
            {visible.map((c, i) => (
              <li key={`${c.rfp_id}-${i}`}>
                <CitationCard c={c} />
              </li>
            ))}
          </ul>
          {cites.length > visible.length && (
            <div>
              <button type="button" className="btn" onClick={() => setShowAll(true)}>
                Show all {cites.length}
              </button>
            </div>
          )}
        </div>
      );
    }
    body = (
      <div className="stack">
        {slideView}
        <p className="hint">{matches(total)} across all slides</p>
      </div>
    );
  }

  return (
    <aside className="side-panel stack" aria-labelledby="citations-heading">
      <h2 id="citations-heading">Source citations</h2>
      <div aria-live="polite">{body}</div>
    </aside>
  );
}
