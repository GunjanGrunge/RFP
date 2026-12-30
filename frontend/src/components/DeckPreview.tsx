import type { RfpSlide } from "../api/types";

export function DeckPreview({ slides }: { slides: RfpSlide[] }) {
  if (!Array.isArray(slides) || slides.length === 0) {
    return (
      <section className="stack" aria-labelledby="dp-heading">
        <h2 id="dp-heading">Deck preview</h2>
        <p>No slides yet.</p>
      </section>
    );
  }
  const pos = (s: RfpSlide) => (Number.isFinite(s.position) ? s.position : Infinity);
  const ordered = slides
    .map((s, index) => ({ s, index }))
    .sort((a, b) => (pos(a.s) < pos(b.s) ? -1 : pos(a.s) > pos(b.s) ? 1 : a.index - b.index));
  return (
    <section className="stack" aria-labelledby="dp-heading">
      <h2 id="dp-heading">Deck preview</h2>
      <ol className="stack" style={{ listStyle: "none", padding: 0, margin: 0 }}>
        {ordered.map(({ s, index }) => (
          <li key={index} className="card stack">
            <h3>
              {Number.isFinite(s.position) && (
                <>
                  <span className="badge" aria-label={`Slide ${s.position}`}>
                    {s.position}
                  </span>{" "}
                </>
              )}
              {s.title ?? ""}
            </h3>
            <p style={{ whiteSpace: "pre-wrap", margin: 0 }}>{s.body ?? ""}</p>
            <div>
              <strong>Source</strong>
              <p style={{ margin: 0 }}>{s.notes ? s.notes : "No source recorded"}</p>
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
