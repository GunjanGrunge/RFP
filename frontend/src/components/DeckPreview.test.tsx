import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { DeckPreview } from "./DeckPreview";
import type { RfpSlide } from "../api/types";

const slides: RfpSlide[] = [
  { position: 2, title: "Second", body: "line one\nline two", notes: "Based on past RFP rfp-7" },
  { position: 1, title: "First", body: "intro", notes: "Model-generated (no past RFP source)" },
];

describe("DeckPreview", () => {
  it("renders slides in position order with number and title", () => {
    render(<DeckPreview slides={slides} />);
    const items = screen.getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent("1");
    expect(items[0]).toHaveTextContent("First");
    expect(items[1]).toHaveTextContent("2");
    expect(items[1]).toHaveTextContent("Second");
  });

  it("does not mutate the slides prop", () => {
    const fresh: RfpSlide[] = [
      { position: 2, title: "B", body: "", notes: "n" },
      { position: 1, title: "A", body: "", notes: "n" },
    ];
    render(<DeckPreview slides={fresh} />);
    expect(fresh.map((s) => s.title)).toEqual(["B", "A"]);
  });

  it("shows 'No source recorded' for empty or missing notes and tolerates missing body", () => {
    const sloppy = [{ position: 1, title: "T" }, { position: 2, title: "U", body: "b", notes: "" }] as unknown as RfpSlide[];
    render(<DeckPreview slides={sloppy} />);
    expect(screen.getAllByText("No source recorded")).toHaveLength(2);
  });

  it("tolerates duplicate and missing positions without key warnings", () => {
    const err = vi.spyOn(console, "error").mockImplementation(() => {});
    const dup = [
      { position: 1, title: "Same", body: "a", notes: "n" },
      { position: 1, title: "Same", body: "b", notes: "n" },
      { title: "NoPos", body: "c", notes: "n" },
      { position: NaN, title: "Nan", body: "d", notes: "n" },
    ] as unknown as RfpSlide[];
    render(<DeckPreview slides={dup} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(4);
    expect(err).not.toHaveBeenCalled();
    err.mockRestore();
  });

  it.each([[undefined], [null], ["x"]])("shows the empty state for non-array slides (%s)", (v) => {
    render(<DeckPreview slides={v as unknown as RfpSlide[]} />);
    expect(screen.getByText(/no slides/i)).toBeInTheDocument();
  });

  it("tolerates missing title", () => {
    render(<DeckPreview slides={[{ position: 1, body: "b", notes: "n" }] as unknown as RfpSlide[]} />);
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
  });

  it("shows notes in a labelled Source area", () => {
    render(<DeckPreview slides={slides} />);
    const items = screen.getAllByRole("listitem");
    expect(within(items[0]).getByText("Source")).toBeInTheDocument();
    expect(items[0]).toHaveTextContent("Model-generated (no past RFP source)");
    expect(items[1]).toHaveTextContent("Based on past RFP rfp-7");
  });

  it("preserves line breaks in the body text", () => {
    render(<DeckPreview slides={slides} />);
    const body = screen.getByText((_, el) => el?.textContent === "line one\nline two" && el.children.length === 0);
    expect(body).toBeInTheDocument();
    expect(body.style.whiteSpace).toBe("pre-wrap");
  });

  it("renders HTML in a body as text, never as elements", () => {
    const evil = '<img src=x onerror="alert(1)"><b>hi</b>';
    const { container } = render(
      <DeckPreview slides={[{ position: 1, title: "<i>t</i>", body: evil, notes: "<script>x</script>" }]} />,
    );
    expect(container.querySelector("img, b, i, script")).toBeNull();
    expect(container).toHaveTextContent(evil);
  });

  it("shows an empty state", () => {
    render(<DeckPreview slides={[]} />);
    expect(screen.getByText(/no slides/i)).toBeInTheDocument();
    expect(screen.queryByRole("listitem")).toBeNull();
  });
});
