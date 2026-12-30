import { useRef } from "react";
import type { KeyboardEvent } from "react";
import type { RfpSlide } from "../api/types";

interface Entry {
  index: number;
  position: number | null; // null when the server sent no usable position
  title: string;
  firstLine: string;
}

function toEntry(raw: unknown, index: number): Entry {
  const s = (raw && typeof raw === "object" ? raw : {}) as Partial<RfpSlide>;
  const position = typeof s.position === "number" && Number.isFinite(s.position) ? s.position : null;
  const title = typeof s.title === "string" ? s.title : "";
  const body = typeof s.body === "string" ? s.body : "";
  const firstLine = body.split(/\r?\n/).find((l) => l.trim() !== "") ?? "";
  return { index, position, title, firstLine };
}

export function SlideStrip({
  slides,
  selected,
  onSelect,
}: {
  slides: RfpSlide[];
  selected: number;
  onSelect: (position: number) => void;
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const list = Array.isArray(slides) ? slides : [];
  // Sort a copy: valid positions first (stable), unusable ones last.
  const entries = list
    .map(toEntry)
    .sort((a, b) => {
      if (a.position === null && b.position === null) return a.index - b.index;
      if (a.position === null) return 1;
      if (b.position === null) return -1;
      return a.position - b.position || a.index - b.index;
    });

  if (entries.length === 0) {
    return (
      <section aria-labelledby="strip-heading">
        <h3 id="strip-heading" className="visually-hidden">
          Slides
        </h3>
        <p className="hint">No slides yet.</p>
      </section>
    );
  }

  // Only the first slide at a duplicated selected position is "current".
  const currentIdx = entries.findIndex((e) => e.position !== null && e.position === selected);
  const tabStop = currentIdx >= 0 ? currentIdx : entries.findIndex((e) => e.position !== null);
  const selectable = entries.map((e, i) => (e.position !== null ? i : -1)).filter((i) => i >= 0);

  function go(i: number) {
    const e = entries[i];
    if (!e || e.position === null) return;
    onSelect(e.position);
    refs.current[i]?.focus();
  }

  function onKeyDown(ev: KeyboardEvent<HTMLUListElement>) {
    if (selectable.length === 0) return;
    const focused = refs.current.findIndex((r) => r === document.activeElement);
    const from = focused >= 0 ? focused : currentIdx;
    const at = selectable.indexOf(from);
    let target: number | undefined;
    if (ev.key === "ArrowRight" || ev.key === "ArrowDown") target = selectable[at + 1];
    else if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") target = at > 0 ? selectable[at - 1] : undefined;
    else if (ev.key === "Home") target = selectable[0];
    else if (ev.key === "End") target = selectable[selectable.length - 1];
    else return;
    ev.preventDefault();
    if (target !== undefined && target !== from) go(target);
  }

  return (
    <section aria-labelledby="strip-heading">
      <h3 id="strip-heading" className="visually-hidden">
        Slides
      </h3>
      <ul className="thumb-strip" onKeyDown={onKeyDown}>
        {entries.map((e, i) => (
          <li key={`${e.index}-${e.position ?? "x"}`}>
            <button
              type="button"
              className="thumb"
              ref={(el) => {
                refs.current[i] = el;
              }}
              aria-current={i === currentIdx ? "true" : undefined}
              disabled={e.position === null}
              tabIndex={i === tabStop ? 0 : -1}
              onClick={() => go(i)}
            >
              <strong>{e.position !== null ? `${e.position}. ` : ""}</strong>
              <span>{e.title || "Untitled"}</span>
              <br />
              <span className="hint">{e.firstLine}</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}
