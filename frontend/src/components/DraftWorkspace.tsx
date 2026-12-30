import { useEffect, useRef, useState } from "react";
import type { Api, Rfp, RfpSlide } from "../api/types";
import { ChatPanel } from "./ChatPanel";
import { SlideEditor } from "./SlideEditor";
import { SlideStrip } from "./SlideStrip";

function validPositions(rfp: Rfp): number[] {
  const slides: unknown[] = Array.isArray(rfp.slides) ? rfp.slides : [];
  const out: number[] = [];
  for (const s of slides) {
    const p = s && typeof s === "object" ? (s as RfpSlide).position : undefined;
    if (typeof p === "number" && Number.isFinite(p)) out.push(p);
  }
  return out.sort((a, b) => a - b);
}

export function DraftWorkspace({
  api,
  rfp,
  onRfp,
  onSelectPosition,
  templateName,
}: {
  api: Api;
  rfp: Rfp;
  onRfp: (rfp: Rfp) => void;
  onSelectPosition?: (p: number) => void;
  /** Addition to the contract: shown instead of the template id when the caller knows it. */
  templateName?: string;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const positions = validPositions(rfp);
  // The selection is derived so it is always valid: fall back to the first slide.
  const selected = picked !== null && positions.includes(picked) ? picked : (positions[0] ?? null);

  const onSelectRef = useRef(onSelectPosition);
  onSelectRef.current = onSelectPosition;
  useEffect(() => {
    if (selected !== null) onSelectRef.current?.(selected);
  }, [selected]);

  // Chat replies arrive later: always merge into the latest rfp, never the one captured at send time.
  const rfpRef = useRef(rfp);
  rfpRef.current = rfp;
  const onRfpRef = useRef(onRfp);
  onRfpRef.current = onRfp;

  const chatBox = useRef<HTMLDivElement>(null);
  const draft = rfp.status === "draft";
  const slideCount = Array.isArray(rfp.slides) ? rfp.slides.length : 0;
  const hasTemplate = rfp.template_id != null;

  // ChatPanel owns its input, so a chip sets the textarea the way a user's typing would.
  function fillChat(value: string) {
    const ta = chatBox.current?.querySelector("textarea");
    if (!ta) return;
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    setter?.call(ta, value);
    ta.dispatchEvent(new Event("input", { bubbles: true }));
    ta.focus();
  }

  const renameN = selected ?? 1;
  const selectedSlide = rfp.slides?.find(slide => slide?.position === selected);

  if (!draft && (rfp.status === "in_review" || rfp.status === "final")) return (
    <section className="stack" aria-label="Read-only deck">
      <p className="hint">{rfp.status === "in_review" ? "Inspect each slide and its cited sources. Return the response to draft to make changes." : "Select a slide to read its approved content and inspect its sources."}</p>
      <SlideStrip slides={rfp.slides} selected={selected ?? NaN} onSelect={setPicked} />
      {selectedSlide && <article className="card slide-reading">
        <small>Slide {selectedSlide.position}</small><h3>{selectedSlide.title}</h3><p>{selectedSlide.body}</p>
      </article>}
    </section>
  );

  return (
    <section className="stack" aria-labelledby="workspace-heading">
      <h2 id="workspace-heading">Draft &amp; Refine Slides</h2>
      <div className="card">
        <p style={{ margin: 0 }}>
          <strong>{rfp.title}</strong>
        </p>
        <p className="hint" style={{ margin: 0 }}>
          {slideCount} {slideCount === 1 ? "slide" : "slides"}
          {hasTemplate && (
            <>
              {" · Template "}
              {templateName ? templateName : rfp.template_id}
              {rfp.template_version != null && ` v${rfp.template_version}`}
            </>
          )}
        </p>
      </div>
      <SlideStrip slides={rfp.slides} selected={selected ?? NaN} onSelect={setPicked} />
      <div className="side-panel">
        {selected !== null ? (
          <SlideEditor key={rfp.rfp_id} api={api} rfp={rfp} position={selected} onRfp={onRfp} />
        ) : null}
      </div>
      <div className="chips" role="group" aria-label="Suggestions">
        <button type="button" className="chip" disabled={!draft} onClick={() => fillChat("Add a slide about ")}>
          Add a slide about ...
        </button>
        <button
          type="button"
          className="chip"
          disabled={!draft}
          onClick={() => fillChat(`Rename slide ${renameN} to `)}
        >
          Rename slide {renameN} ...
        </button>
      </div>
      <div ref={chatBox}>
        <ChatPanel
          key={rfp.rfp_id}
          api={api}
          rfpId={rfp.rfp_id}
          disabled={!draft}
          onSlides={(slides) => onRfpRef.current({ ...rfpRef.current, slides })}
        />
      </div>
    </section>
  );
}
