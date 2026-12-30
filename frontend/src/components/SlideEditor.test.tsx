import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SlideEditor, acceptRfpReply } from "./SlideEditor";
import { useState } from "react";
import { makeFakeApi, makeRfp } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { Api, Rfp, SlidePatch } from "../api/types";

const twoSlides = (o: Partial<Rfp> = {}) =>
  makeRfp({
    slides: [
      { position: 1, title: "Intro", body: "Body one", notes: "", edited: false },
      { position: 2, title: "Scope", body: "Body two", notes: "", edited: false },
    ],
    ...o,
  });

const title = () => screen.getByLabelText("Slide title") as HTMLInputElement;
const body = () => screen.getByLabelText("Slide body") as HTMLTextAreaElement;
const saveBtn = () => screen.getByRole("button", { name: "Save changes" });
const discardBtn = () => screen.getByRole("button", { name: "Discard" });

function deferred() {
  const calls: { id: string; pos: number; patch: SlidePatch; resolve: (r: Rfp) => void; reject: (e: unknown) => void }[] = [];
  const updateSlide = vi.fn(
    (id: string, pos: number, patch: SlidePatch) =>
      new Promise<Rfp>((resolve, reject) => {
        calls.push({ id, pos, patch, resolve, reject });
      }),
  );
  return { calls, updateSlide, api: makeFakeApi({ updateSlide }) };
}

function setup(over: Partial<Api> = {}, rfp: Rfp = twoSlides(), position = 1) {
  const onRfp = vi.fn();
  const api = makeFakeApi(over);
  const utils = render(<SlideEditor api={api} rfp={rfp} position={position} onRfp={onRfp} />);
  return { api, onRfp, ...utils };
}

describe("SlideEditor", () => {
  it("shows the selected slide in labelled inputs with Save changes and Discard", () => {
    setup();
    expect(title().value).toBe("Intro");
    expect(body().value).toBe("Body one");
    expect(saveBtn()).toBeDisabled();
    expect(discardBtn()).toBeDisabled();
  });

  it("typing alone never calls the API (no autosave)", async () => {
    const { api } = setup();
    await userEvent.type(title(), " more");
    await userEvent.type(body(), " more");
    expect(api.updateSlide).not.toHaveBeenCalled();
    expect(screen.getByText(/unsaved changes/i)).toBeInTheDocument();
    expect(saveBtn()).toBeEnabled();
  });

  it("saves only the changed title and calls onRfp with the result", async () => {
    const saved = twoSlides({ title: "Saved" });
    const { api, onRfp } = setup({ updateSlide: vi.fn().mockResolvedValue(saved) });
    await userEvent.clear(title());
    await userEvent.type(title(), "New title");
    await userEvent.click(saveBtn());
    expect(api.updateSlide).toHaveBeenCalledWith("rfp-1", 1, { title: "New title" });
    await waitFor(() => expect(onRfp).toHaveBeenCalledWith(saved));
  });

  it("saves only the changed body", async () => {
    const { api } = setup({ updateSlide: vi.fn().mockResolvedValue(twoSlides()) });
    fireEvent.change(body(), { target: { value: "Different body" } });
    await userEvent.click(saveBtn());
    expect(api.updateSlide).toHaveBeenCalledWith("rfp-1", 1, { body: "Different body" });
  });

  it("saves both fields when both changed, sending the trimmed title", async () => {
    const { api } = setup({ updateSlide: vi.fn().mockResolvedValue(twoSlides()) });
    fireEvent.change(title(), { target: { value: "  T2  " } });
    fireEvent.change(body(), { target: { value: "B2" } });
    await userEvent.click(saveBtn());
    expect(api.updateSlide).toHaveBeenCalledWith("rfp-1", 1, { title: "T2", body: "B2" });
  });

  it("Discard restores the stored text and clears the notice", async () => {
    setup();
    await userEvent.type(title(), "xyz");
    await userEvent.click(discardBtn());
    expect(title().value).toBe("Intro");
    expect(screen.queryByText(/unsaved changes/i)).toBeNull();
    expect(saveBtn()).toBeDisabled();
  });

  it("shows an Edited badge only when the slide is edited", () => {
    const edited = twoSlides();
    edited.slides[0].edited = true;
    const { unmount } = setup({}, edited);
    expect(screen.getByText("Edited")).toBeInTheDocument();
    unmount();
    setup();
    expect(screen.queryByText("Edited")).toBeNull();
  });

  describe("validation", () => {
    it("rejects a blank title (including invisible characters) without calling the API", async () => {
      const { api } = setup();
      fireEvent.change(title(), { target: { value: " ​ㅤ " } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toHaveTextContent(/title/i);
      expect(api.updateSlide).not.toHaveBeenCalled();
      expect(title().value).toBe(" ​ㅤ ");
    });

    it("rejects a title over 200 characters", async () => {
      const { api } = setup();
      fireEvent.change(title(), { target: { value: "a".repeat(201) } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toHaveTextContent(/200/);
      expect(api.updateSlide).not.toHaveBeenCalled();
    });

    it("accepts a title of exactly 200 and a body of exactly 5000", async () => {
      const { api } = setup({ updateSlide: vi.fn().mockResolvedValue(twoSlides()) });
      fireEvent.change(title(), { target: { value: "a".repeat(200) } });
      fireEvent.change(body(), { target: { value: "b".repeat(5000) } });
      await userEvent.click(saveBtn());
      expect(api.updateSlide).toHaveBeenCalledTimes(1);
    });

    it("rejects a body over 5000 characters", async () => {
      const { api } = setup();
      fireEvent.change(body(), { target: { value: "b".repeat(5001) } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toHaveTextContent(/5000/);
      expect(api.updateSlide).not.toHaveBeenCalled();
    });
  });

  describe("failures keep the user's text", () => {
    it("shows ApiError detail", async () => {
      const { onRfp } = setup({ updateSlide: vi.fn().mockRejectedValue(new ApiError(400, "RFP is not a draft")) });
      fireEvent.change(title(), { target: { value: "Mine" } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toHaveTextContent("RFP is not a draft");
      expect(title().value).toBe("Mine");
      expect(onRfp).not.toHaveBeenCalled();
    });

    it.each([
      ["TypeError", new TypeError("Failed to fetch")],
      ["SyntaxError", new SyntaxError("bad json")],
    ])("shows the generic message for %s", async (_n, err) => {
      setup({ updateSlide: vi.fn().mockRejectedValue(err) });
      fireEvent.change(body(), { target: { value: "Mine" } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toHaveTextContent(/could not reach the server/i);
      expect(body().value).toBe("Mine");
      expect(saveBtn()).toBeEnabled();
    });

    it("rejects a malformed success reply without calling onRfp", async () => {
      const { onRfp } = setup({ updateSlide: vi.fn().mockResolvedValue({ nope: true }) });
      fireEvent.change(title(), { target: { value: "Mine" } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(onRfp).not.toHaveBeenCalled();
      expect(title().value).toBe("Mine");
    });
  });

  describe("read-only states", () => {
    it("in review: read-only with 'Return to draft to edit' and no save controls", async () => {
      const { api } = setup({}, twoSlides({ status: "in_review" }));
      expect(screen.getByText(/return to draft to edit/i)).toBeInTheDocument();
      expect(title()).toHaveAttribute("readonly");
      expect(body()).toHaveAttribute("readonly");
      expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
      expect(screen.queryByRole("button", { name: "Discard" })).toBeNull();
      await userEvent.type(title(), "zzz");
      expect(title().value).toBe("Intro");
      expect(api.updateSlide).not.toHaveBeenCalled();
    });

    it("final: read-only with 'Approved RFPs cannot be edited'", () => {
      setup({}, twoSlides({ status: "final" }));
      expect(screen.getByText(/approved rfps cannot be edited/i)).toBeInTheDocument();
      expect(title()).toHaveAttribute("readonly");
      expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
    });

    it("does not submit from a read-only form via submit event", () => {
      const { api } = setup({}, twoSlides({ status: "final" }));
      fireEvent.submit(title().closest("form")!);
      expect(api.updateSlide).not.toHaveBeenCalled();
    });
  });

  describe("double submit", () => {
    it("a second form submit while pending sends nothing", async () => {
      const d = deferred();
      const { onRfp } = setup({ updateSlide: d.updateSlide });
      fireEvent.change(title(), { target: { value: "One" } });
      const form = title().closest("form")!;
      fireEvent.submit(form);
      fireEvent.submit(form);
      expect(d.updateSlide).toHaveBeenCalledTimes(1);
      await act(async () => d.calls[0].resolve(twoSlides()));
      expect(onRfp).toHaveBeenCalledTimes(1);
    });
  });

  describe("switching slides and RFPs", () => {
    it("keeps unsaved text per slide, with a notice, until Discard or Save", async () => {
      const rfp = twoSlides();
      const api = makeFakeApi();
      const onRfp = vi.fn();
      const { rerender } = render(<SlideEditor api={api} rfp={rfp} position={1} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "Draft one" } });
      rerender(<SlideEditor api={api} rfp={rfp} position={2} onRfp={onRfp} />);
      expect(title().value).toBe("Scope");
      expect(screen.queryByText(/unsaved changes/i)).toBeNull();
      rerender(<SlideEditor api={api} rfp={rfp} position={1} onRfp={onRfp} />);
      expect(title().value).toBe("Draft one");
      expect(screen.getByText(/unsaved changes/i)).toBeInTheDocument();
      await userEvent.click(discardBtn());
      expect(title().value).toBe("Intro");
    });

    it("drops unsaved text when the rfp changes", () => {
      const api = makeFakeApi();
      const onRfp = vi.fn();
      const { rerender } = render(<SlideEditor api={api} rfp={twoSlides()} position={1} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "Draft one" } });
      rerender(<SlideEditor api={api} rfp={twoSlides({ rfp_id: "rfp-2" })} position={1} onRfp={onRfp} />);
      expect(title().value).toBe("Intro");
      expect(screen.queryByText(/unsaved changes/i)).toBeNull();
    });

    it("a late success after switching slide still reaches the parent once, without touching the new slide's inputs or buffer", async () => {
      const d = deferred();
      const rfp = twoSlides();
      const onRfp = vi.fn();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { rerender } = render(<SlideEditor api={api} rfp={rfp} position={1} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "Saved one" } });
      await userEvent.click(saveBtn());
      rerender(<SlideEditor api={api} rfp={rfp} position={2} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "Typing on two" } });
      const reply = twoSlides();
      reply.slides[0].title = "Saved one";
      await act(async () => d.calls[0].resolve(reply));
      expect(onRfp).toHaveBeenCalledTimes(1);
      expect(onRfp).toHaveBeenCalledWith(reply);
      // slide 2's inputs and unsaved notice are untouched
      expect(title().value).toBe("Typing on two");
      expect(screen.getByText(/unsaved changes/i)).toBeInTheDocument();
      expect(screen.queryByRole("alert")).toBeNull();
      // the save button of slide 2 is usable (not left busy by slide 1's reply)
      expect(saveBtn()).toBeEnabled();
      // slide 1's buffer was cleared because it was saved
      rerender(<SlideEditor api={api} rfp={reply} position={1} onRfp={onRfp} />);
      expect(title().value).toBe("Saved one");
      expect(screen.queryByText(/unsaved changes/i)).toBeNull();
      // a later server-side change to slide 1 is not masked by a stale buffer
      const later = twoSlides();
      later.slides[0].title = "Renamed by chat";
      rerender(<SlideEditor api={api} rfp={later} position={1} onRfp={onRfp} />);
      expect(title().value).toBe("Renamed by chat");
      // and slide 2's buffer is intact after coming back
      rerender(<SlideEditor api={api} rfp={reply} position={2} onRfp={onRfp} />);
      expect(title().value).toBe("Typing on two");
    });

    it("a late reply for slide 1 does not unlock slide 2's pending save", async () => {
      const d = deferred();
      const rfp = twoSlides();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { rerender } = render(<SlideEditor api={api} rfp={rfp} position={1} onRfp={vi.fn()} />);
      fireEvent.change(title(), { target: { value: "One" } });
      await userEvent.click(saveBtn());
      rerender(<SlideEditor api={api} rfp={rfp} position={2} onRfp={vi.fn()} />);
      fireEvent.change(title(), { target: { value: "Two" } });
      await userEvent.click(saveBtn());
      expect(d.calls).toHaveLength(2);
      await act(async () => d.calls[0].resolve(twoSlides()));
      expect(screen.getByRole("button", { name: "Saving..." })).toBeDisabled();
      fireEvent.submit(title().closest("form")!);
      expect(d.calls).toHaveLength(2);
    });

    it("a malformed late reply for another slide shows no error on the visible slide", async () => {
      const d = deferred();
      const rfp = twoSlides();
      const onRfp = vi.fn();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { rerender } = render(<SlideEditor api={api} rfp={rfp} position={1} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "One" } });
      await userEvent.click(saveBtn());
      rerender(<SlideEditor api={api} rfp={rfp} position={2} onRfp={onRfp} />);
      await act(async () => d.calls[0].resolve(twoSlides({ rfp_id: "other" })));
      expect(screen.queryByRole("alert")).toBeNull();
      expect(onRfp).not.toHaveBeenCalled();
    });

    it("a late success must not clear the buffer of another slide", async () => {
      const d = deferred();
      const rfp = twoSlides();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { rerender } = render(<SlideEditor api={api} rfp={rfp} position={1} onRfp={vi.fn()} />);
      fireEvent.change(title(), { target: { value: "Saved one" } });
      await userEvent.click(saveBtn());
      rerender(<SlideEditor api={api} rfp={rfp} position={2} onRfp={vi.fn()} />);
      fireEvent.change(title(), { target: { value: "Keep me" } });
      await act(async () => d.calls[0].resolve(twoSlides()));
      expect(title().value).toBe("Keep me");
    });

    it("ignores a late success after the rfp changed and is not left busy for the new rfp", async () => {
      const d = deferred();
      const onRfp = vi.fn();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { rerender } = render(<SlideEditor api={api} rfp={twoSlides()} position={1} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "Late" } });
      await userEvent.click(saveBtn());
      rerender(<SlideEditor api={api} rfp={twoSlides({ rfp_id: "rfp-2" })} position={1} onRfp={onRfp} />);
      await act(async () => d.calls[0].resolve(twoSlides()));
      expect(onRfp).not.toHaveBeenCalled();
      fireEvent.change(title(), { target: { value: "On new" } });
      await userEvent.click(saveBtn());
      expect(d.updateSlide).toHaveBeenCalledTimes(2);
      expect(d.updateSlide).toHaveBeenLastCalledWith("rfp-2", 1, { title: "On new" });
    });

    it("drops a late error silently when it no longer belongs to the visible slide", async () => {
      const d = deferred();
      const rfp = twoSlides();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { rerender } = render(<SlideEditor api={api} rfp={rfp} position={1} onRfp={vi.fn()} />);
      fireEvent.change(title(), { target: { value: "Late" } });
      await userEvent.click(saveBtn());
      rerender(<SlideEditor api={api} rfp={rfp} position={2} onRfp={vi.fn()} />);
      await act(async () => d.calls[0].reject(new ApiError(500, "old boom")));
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("ignores a reply that belongs to a different rfp_id", async () => {
      const { onRfp } = setup({ updateSlide: vi.fn().mockResolvedValue(twoSlides({ rfp_id: "other" })) });
      fireEvent.change(title(), { target: { value: "x" } });
      await userEvent.click(saveBtn());
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(onRfp).not.toHaveBeenCalled();
    });

    it("ignores a late success after unmount", async () => {
      const d = deferred();
      const onRfp = vi.fn();
      const api = makeFakeApi({ updateSlide: d.updateSlide });
      const { unmount } = render(<SlideEditor api={api} rfp={twoSlides()} position={1} onRfp={onRfp} />);
      fireEvent.change(title(), { target: { value: "x" } });
      await userEvent.click(saveBtn());
      unmount();
      await act(async () => d.calls[0].resolve(twoSlides()));
      expect(onRfp).not.toHaveBeenCalled();
    });
  });

  describe("sloppy data", () => {
    it("shows a message when the position has no slide", () => {
      setup({}, twoSlides(), 9);
      expect(screen.getByText(/no slide selected/i)).toBeInTheDocument();
      expect(screen.queryByLabelText("Slide title")).toBeNull();
    });

    it("tolerates null or wrong-typed fields and a missing slides array", () => {
      const rfp = twoSlides();
      (rfp.slides as unknown[])[0] = { position: 1, title: null, body: 5, notes: null };
      const { unmount } = setup({}, rfp);
      expect(title().value).toBe("");
      expect(body().value).toBe("");
      unmount();
      setup({}, { ...twoSlides(), slides: undefined as unknown as Rfp["slides"] });
      expect(screen.getByText(/no slide selected/i)).toBeInTheDocument();
    });

    it("renders text as text", () => {
      const rfp = twoSlides();
      rfp.slides[0].title = "<img src=x onerror=alert(1)>";
      setup({}, rfp);
      expect(title().value).toBe("<img src=x onerror=alert(1)>");
      expect(document.querySelector("img")).toBeNull();
    });
  });

  describe("fix after failed review", () => {
    // Stateful parent: applies whatever onRfp receives, like the real app.
    function Host({ api, initial, position = 1, applied }: { api: Api; initial: Rfp; position?: number; applied?: (r: Rfp) => void }) {
      const [rfp, setRfp] = useState(initial);
      const [pos, setPos] = useState(position);
      return (
        <>
          <button onClick={() => setPos(2)}>go2</button>
          <button onClick={() => setPos(1)}>go1</button>
          <button onClick={() => setRfp((r) => ({ ...r, revision: (r.revision ?? 0) + 5, slides: r.slides.map((x) => (x.position === 1 ? { ...x, title: "Chat title" } : x)) }))}>chatreply</button>
          <SlideEditor api={api} rfp={rfp} position={pos} onRfp={(r) => { applied?.(r); setRfp(r); }} />
        </>
      );
    }
    const withTitle = (t: string, rev?: number) => {
      const r = twoSlides({ revision: rev });
      r.slides[0].title = t;
      return r;
    };

    describe("1. late reply must not wipe newer typing", () => {
      it("keeps text typed after save, switch away and back (P1)", async () => {
        const d = deferred();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides()} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        await userEvent.click(screen.getByText("go2"));
        await userEvent.click(screen.getByText("go1"));
        fireEvent.change(title(), { target: { value: "A-more" } });
        await act(async () => d.calls[0].resolve(withTitle("A", 1)));
        expect(title().value).toBe("A-more");
        expect(screen.getByText(/unsaved changes/i)).toBeInTheDocument();
        expect(saveBtn()).toBeEnabled();
      });

      it("still clears the buffer when nothing more was typed", async () => {
        const d = deferred();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides()} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        await act(async () => d.calls[0].resolve(withTitle("A", 1)));
        expect(title().value).toBe("A");
        expect(screen.queryByText(/unsaved changes/i)).toBeNull();
      });
    });

    describe("2. reply ordering", () => {
      it("acceptRfpReply rules", () => {
        const a = makeRfp({ revision: 3 });
        expect(acceptRfpReply(a, makeRfp({ revision: 3 }))).toBe(true);
        expect(acceptRfpReply(a, makeRfp({ revision: 4 }))).toBe(true);
        expect(acceptRfpReply(a, makeRfp({ revision: 2 }))).toBe(false);
        expect(acceptRfpReply(a, makeRfp({ rfp_id: "x", revision: 9 }))).toBe(false);
        expect(acceptRfpReply(makeRfp({ revision: undefined }), makeRfp({ revision: 1 }))).toBe(true);
        expect(acceptRfpReply(a, makeRfp({ revision: undefined }))).toBe(true);
        expect(acceptRfpReply(a, makeRfp({ revision: "7" as unknown as number }))).toBe(true);
      });

      it("save A, switch away and back, save B, replies B then A: parent ends on B (P2, no revisions)", async () => {
        const d = deferred();
        const applied = vi.fn();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides({ revision: undefined })} applied={applied} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        await userEvent.click(screen.getByText("go2"));
        await userEvent.click(screen.getByText("go1"));
        fireEvent.change(title(), { target: { value: "B" } });
        await userEvent.click(saveBtn());
        expect(d.calls).toHaveLength(2);
        await act(async () => d.calls[1].resolve(withTitle("B", undefined)));
        await act(async () => d.calls[0].resolve(withTitle("A", undefined)));
        expect(applied).toHaveBeenCalledTimes(1);
        expect(applied.mock.calls[0][0].slides[0].title).toBe("B");
        expect(screen.queryByRole("alert")).toBeNull();
        expect(title().value).toBe("B");
      });

      it("same scenario with revisions: older revision dropped even if its sequence is newer", async () => {
        const d = deferred();
        const applied = vi.fn();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides({ revision: 0 })} applied={applied} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        await userEvent.click(screen.getByText("go2"));
        await userEvent.click(screen.getByText("go1"));
        fireEvent.change(title(), { target: { value: "B" } });
        await userEvent.click(saveBtn());
        await act(async () => d.calls[1].resolve(withTitle("B", 2)));
        await act(async () => d.calls[0].resolve(withTitle("A", 1)));
        expect(applied).toHaveBeenCalledTimes(1);
        expect(applied.mock.calls[0][0].slides[0].title).toBe("B");
      });

      it("A then B in order: both applied", async () => {
        const d = deferred();
        const applied = vi.fn();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides()} applied={applied} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        await userEvent.click(screen.getByText("go2"));
        await userEvent.click(screen.getByText("go1"));
        fireEvent.change(title(), { target: { value: "B" } });
        await userEvent.click(saveBtn());
        await act(async () => d.calls[0].resolve(withTitle("A", 1)));
        await act(async () => d.calls[1].resolve(withTitle("B", 2)));
        expect(applied).toHaveBeenCalledTimes(2);
        expect(title().value).toBe("B");
      });

      it("a newer chat reply applied by the parent makes a late edit reply superseded (dropped, no error)", async () => {
        const d = deferred();
        const applied = vi.fn();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides({ revision: 0 })} applied={applied} />);
        fireEvent.change(title(), { target: { value: "Mine" } });
        await userEvent.click(saveBtn());
        await userEvent.click(screen.getByText("chatreply"));
        await act(async () => d.calls[0].resolve(withTitle("Mine", 1)));
        expect(applied).not.toHaveBeenCalled();
        expect(screen.queryByRole("alert")).toBeNull();
        expect(title().value).toBe("Chat title");
      });

      it("equal revisions are applied", async () => {
        const d = deferred();
        const applied = vi.fn();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides({ revision: 4 })} applied={applied} />);
        fireEvent.change(title(), { target: { value: "Mine" } });
        await userEvent.click(saveBtn());
        await act(async () => d.calls[0].resolve(withTitle("Mine", 4)));
        expect(applied).toHaveBeenCalledTimes(1);
      });
    });

    describe("3. whitespace-only title change", () => {
      it("does not call the API, says 'No changes to save' and clears the buffer", async () => {
        const { api } = setup();
        fireEvent.change(title(), { target: { value: "Intro  " } });
        await userEvent.click(saveBtn());
        expect(api.updateSlide).not.toHaveBeenCalled();
        expect(await screen.findByText("No changes to save")).toBeInTheDocument();
        expect(title().value).toBe("Intro");
        expect(screen.queryByText(/unsaved changes/i)).toBeNull();
      });
    });

    describe("4. read-only guard in submit", () => {
      it("status flipping to in_review while a buffer exists: Enter sends nothing", () => {
        const api = makeFakeApi({ updateSlide: vi.fn().mockResolvedValue(twoSlides()) });
        const { rerender } = render(<SlideEditor api={api} rfp={twoSlides()} position={1} onRfp={vi.fn()} />);
        fireEvent.change(title(), { target: { value: "Typed" } });
        rerender(<SlideEditor api={api} rfp={twoSlides({ status: "in_review" })} position={1} onRfp={vi.fn()} />);
        fireEvent.submit(title().closest("form")!);
        expect(api.updateSlide).not.toHaveBeenCalled();
      });
    });

    describe("5. accessibility", () => {
      it("announces Saving... and Saved in a polite live region", async () => {
        const d = deferred();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides()} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        const live = document.querySelector('[aria-live="polite"]') as HTMLElement;
        expect(live).not.toBeNull();
        expect(live).toHaveTextContent(/saving/i);
        await act(async () => d.calls[0].resolve(withTitle("A", 1)));
        expect(live).toHaveTextContent("Saved");
      });

      it("errors are in an alert (assertive live region)", async () => {
        setup({ updateSlide: vi.fn().mockRejectedValue(new ApiError(400, "nope")) });
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        expect(await screen.findByRole("alert")).toHaveTextContent("nope");
      });

      it("an unknown status is read-only with an explanation", () => {
        setup({}, twoSlides({ status: "weird" as unknown as Rfp["status"] }));
        expect(title()).toHaveAttribute("readonly");
        expect(screen.getByText(/cannot be edited/i)).toBeInTheDocument();
        expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
      });

      it("after a successful save focus moves to the title input (documented choice)", async () => {
        const d = deferred();
        render(<Host api={makeFakeApi({ updateSlide: d.updateSlide })} initial={twoSlides()} />);
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(saveBtn());
        await act(async () => d.calls[0].resolve(withTitle("A", 1)));
        expect(title()).toHaveFocus();
      });

      it("after Discard focus goes to the title input", async () => {
        setup();
        fireEvent.change(title(), { target: { value: "A" } });
        await userEvent.click(discardBtn());
        expect(title()).toHaveFocus();
      });
    });

    describe("6. buffer drift", () => {
      it("drops a buffer whose baseline changed under it and tells the user", () => {
        const api = makeFakeApi();
        const { rerender } = render(<SlideEditor api={api} rfp={twoSlides()} position={1} onRfp={vi.fn()} />);
        fireEvent.change(title(), { target: { value: "My typing" } });
        const changed = twoSlides();
        changed.slides[0].title = "Chat renamed";
        rerender(<SlideEditor api={api} rfp={changed} position={1} onRfp={vi.fn()} />);
        expect(title().value).toBe("Chat renamed");
        expect(
          screen.getByText("Your unsaved changes to slide 1 were discarded because the slide changed"),
        ).toBeInTheDocument();
        expect(screen.queryByText(/^You have unsaved changes/)).toBeNull();
      });

      it("a renumbered slide drops the buffer instead of applying it to a different slide", () => {
        const api = makeFakeApi();
        const { rerender } = render(<SlideEditor api={api} rfp={twoSlides()} position={2} onRfp={vi.fn()} />);
        fireEvent.change(title(), { target: { value: "Typed for Scope" } });
        const renum = twoSlides();
        renum.slides[0] = { position: 1, title: "New first", body: "x", notes: "" };
        renum.slides[1] = { position: 2, title: "Intro", body: "Body one", notes: "" };
        rerender(<SlideEditor api={api} rfp={renum} position={2} onRfp={vi.fn()} />);
        expect(title().value).toBe("Intro");
        expect(screen.getByText(/discarded because the slide changed/)).toBeInTheDocument();
      });

      it("unchanged baseline keeps the buffer", () => {
        const api = makeFakeApi();
        const { rerender } = render(<SlideEditor api={api} rfp={twoSlides()} position={1} onRfp={vi.fn()} />);
        fireEvent.change(title(), { target: { value: "Typing" } });
        rerender(<SlideEditor api={api} rfp={twoSlides({ title: "Other field changed", revision: 3 })} position={1} onRfp={vi.fn()} />);
        expect(title().value).toBe("Typing");
        expect(screen.queryByText(/discarded/)).toBeNull();
      });
    });
  });
});
