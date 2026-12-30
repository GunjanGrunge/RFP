import { describe, expect, it, vi } from "vitest";
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SlideStrip } from "./SlideStrip";
import type { RfpSlide } from "../api/types";

const mk = (): RfpSlide[] => [
  { position: 3, title: "Third", body: "line3a\nline3b", notes: "" },
  { position: 1, title: "First", body: "Intro text\nsecond line", notes: "" },
  { position: 2, title: "Second", body: "", notes: "" },
];

const items = () => screen.getAllByRole("button");

describe("SlideStrip", () => {
  it("renders slides sorted by position with title and only the first body line, without mutating the prop", () => {
    const slides = mk();
    render(<SlideStrip slides={slides} selected={1} onSelect={vi.fn()} />);
    expect(items().map((b) => b.textContent)).toEqual([
      expect.stringContaining("First"),
      expect.stringContaining("Second"),
      expect.stringContaining("Third"),
    ]);
    expect(screen.getByText("Intro text")).toBeInTheDocument();
    expect(screen.queryByText(/second line/)).toBeNull();
    expect(slides.map((s) => s.position)).toEqual([3, 1, 2]);
  });

  it("marks only the selected slide with aria-current", () => {
    render(<SlideStrip slides={mk()} selected={2} onSelect={vi.fn()} />);
    const cur = items().filter((b) => b.getAttribute("aria-current") === "true");
    expect(cur).toHaveLength(1);
    expect(cur[0]).toHaveTextContent("Second");
  });

  it("calls onSelect with the position on click", async () => {
    const onSelect = vi.fn();
    render(<SlideStrip slides={mk()} selected={1} onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("button", { name: /Third/ }));
    expect(onSelect).toHaveBeenCalledWith(3);
  });

  it("arrow keys, Home and End move the selection (and focus)", async () => {
    const onSelect = vi.fn();
    function Host() {
      const [sel, setSel] = useState(2);
      return <SlideStrip slides={mk()} selected={sel} onSelect={(p) => { onSelect(p); setSel(p); }} />;
    }
    render(<Host />);
    items()[1].focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(onSelect).toHaveBeenLastCalledWith(3);
    expect(items()[2]).toHaveFocus();
    await userEvent.keyboard("{ArrowLeft}");
    expect(onSelect).toHaveBeenLastCalledWith(2);
    await userEvent.keyboard("{Home}");
    expect(onSelect).toHaveBeenLastCalledWith(1);
    expect(items()[0]).toHaveAttribute("aria-current", "true");
    await userEvent.keyboard("{End}");
    expect(onSelect).toHaveBeenLastCalledWith(3);
  });

  it("does not move past the ends", async () => {
    const onSelect = vi.fn();
    render(<SlideStrip slides={mk()} selected={3} onSelect={onSelect} />);
    items()[2].focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("shows an empty state for no slides or a non-array", () => {
    const { rerender } = render(<SlideStrip slides={[]} selected={1} onSelect={vi.fn()} />);
    expect(screen.getByText(/no slides/i)).toBeInTheDocument();
    rerender(<SlideStrip slides={undefined as unknown as RfpSlide[]} selected={1} onSelect={vi.fn()} />);
    expect(screen.getByText(/no slides/i)).toBeInTheDocument();
  });

  it("survives duplicate, missing and NaN positions and sloppy slides with unique keys", async () => {
    const err = vi.spyOn(console, "error").mockImplementation(() => {});
    const slides = [
      { position: 1, title: "A", body: "a", notes: "" },
      { position: 1, title: "B", body: "b", notes: "" },
      { title: "NoPos", body: "x", notes: "" },
      { position: NaN, title: "Nan", body: "x", notes: "" },
      null,
      { position: 4, title: 5, body: null, notes: "" },
      "junk",
    ] as unknown as RfpSlide[];
    const onSelect = vi.fn();
    render(<SlideStrip slides={slides} selected={1} onSelect={onSelect} />);
    expect(screen.getByText("A")).toBeInTheDocument();
    expect(screen.getByText("B")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /NoPos/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: /NoPos/ }));
    expect(onSelect).not.toHaveBeenCalled();
    expect(err).not.toHaveBeenCalled();
    err.mockRestore();
  });

  it("renders server text as text, not HTML", () => {
    const slides = [{ position: 1, title: "<img src=x onerror=alert(1)>", body: "<b>x</b>", notes: "" }];
    render(<SlideStrip slides={slides} selected={1} onSelect={vi.fn()} />);
    expect(document.querySelector("img")).toBeNull();
    expect(document.querySelector("b")).toBeNull();
  });
});
