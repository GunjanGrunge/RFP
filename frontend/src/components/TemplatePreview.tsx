import { useEffect, useRef, useState } from "react";
import type { Template } from "../api/types";

/** A structure preview for templates whose source deck is not exposed as browser media. */
export function TemplatePreview({ template, onClose }: { template: Template; onClose: () => void }) {
  const sections = Array.isArray(template.structure?.sections) ? template.structure.sections : [];
  const [active, setActive] = useState(0);
  const closeRef = useRef<HTMLButtonElement>(null);
  const total = sections.length + 1;

  useEffect(() => {
    const opener = document.activeElement;
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Tab") {
        const buttons = closeRef.current?.closest('[role="dialog"]')?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)");
        const first = buttons?.[0];
        const last = buttons?.[buttons.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
      if (event.key === "Escape") onClose();
      if (event.key === "ArrowRight") setActive((n) => Math.min(total - 1, n + 1));
      if (event.key === "ArrowLeft") setActive((n) => Math.max(0, n - 1));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [onClose, total]);

  const section = active > 0 ? sections[active - 1] : null;
  return (
    <div className="template-preview-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <section className="template-preview-dialog" role="dialog" aria-modal="true" aria-labelledby="template-preview-title">
        <header className="template-preview-header">
          <div>
            <p className="eyebrow">Template structure preview</p>
            <h2 id="template-preview-title">{template.name}</h2>
            <p>Version {template.version} · {sections.length} {sections.length === 1 ? "section" : "sections"}</p>
          </div>
          <button ref={closeRef} className="btn template-preview-close" type="button" onClick={onClose} aria-label="Close template preview">×</button>
        </header>
        <div className="template-preview-layout">
          <div className="template-preview-stage">
            <div className={`template-preview-slide${active === 0 ? " template-preview-cover" : ""}`}>
              <div className="template-preview-brand">RFP RESPONSE</div>
              <div className="template-preview-rule" />
              <h3>{section?.title ?? template.name}</h3>
              {section ? <p>{section.prompt || "Section content will be created for the selected RFP."}</p> : <p>Response deck · {sections.length} content {sections.length === 1 ? "section" : "sections"}</p>}
              <span className="template-preview-page">{String(active + 1).padStart(2, "0")}</span>
            </div>
            <div className="template-preview-controls">
              <button type="button" className="btn" onClick={() => setActive((n) => Math.max(0, n - 1))} disabled={active === 0}>Previous</button>
              <span aria-live="polite">{active === 0 ? "Overview" : `Section ${active} of ${sections.length}`}</span>
              <button type="button" className="btn" onClick={() => setActive((n) => Math.min(total - 1, n + 1))} disabled={active === total - 1}>Next</button>
            </div>
          </div>
          <aside className="template-preview-outline" aria-label="Slide outline">
            <h3>Deck outline</h3>
            <button type="button" className={`template-preview-item${active === 0 ? " is-active" : ""}`} onClick={() => setActive(0)}>
              <span className="template-preview-thumb template-preview-thumb-cover" aria-hidden="true" />
              <span><small>OVERVIEW</small><strong>{template.name}</strong></span>
            </button>
            {sections.map((item, i) => (
              <button key={`${item.title}-${i}`} type="button" className={`template-preview-item${active === i + 1 ? " is-active" : ""}`} onClick={() => setActive(i + 1)}>
                <span className="template-preview-thumb" aria-hidden="true"><i /><i /><i /></span>
                <span><small>SECTION {i + 1}</small><strong>{item.title}</strong></span>
              </button>
            ))}
            {sections.length === 0 && <p className="hint">This template has no section outline yet.</p>}
          </aside>
        </div>
        <p className="template-preview-note">This is a structure preview. Final slide content is generated from your RFP requirements.</p>
      </section>
    </div>
  );
}
