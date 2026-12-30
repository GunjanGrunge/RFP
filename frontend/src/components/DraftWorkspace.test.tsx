import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DraftWorkspace } from "./DraftWorkspace";
import { makeFakeApi, makeRfp } from "../test/fakeApi";
import type { ChatEditResult, Rfp, RfpSlide } from "../api/types";

const slides = (): RfpSlide[] => [
  { position: 1, title: "Intro", body: "Body one", notes: "" },
  { position: 2, title: "Scope", body: "Body two", notes: "" },
  { position: 3, title: "Risks", body: "Body three", notes: "" },
];
const rfpWith = (o: Partial<Rfp> = {}) => makeRfp({ slides: slides(), ...o });

const chatInput = () => screen.getByLabelText("Ask for a change") as HTMLTextAreaElement;
const titleInput = () => screen.getByLabelText("Slide title") as HTMLInputElement;

describe("DraftWorkspace", () => {
  it("shows the heading, a draft card with slide count and template, strip, editor and chat", () => {
    render(<DraftWorkspace api={makeFakeApi()} rfp={rfpWith()} onRfp={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Draft & Refine Slides" })).toBeInTheDocument();
    expect(screen.getByText(/3 slides/)).toBeInTheDocument();
    expect(screen.getByText(/tpl-1/)).toBeInTheDocument();
    expect(screen.getByText(/v1/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Scope/ })).toBeInTheDocument();
    expect(titleInput().value).toBe("Intro");
    expect(chatInput()).toBeEnabled();
  });

  it("shows the template name with its version when templateName is given", () => {
    render(<DraftWorkspace api={makeFakeApi()} rfp={rfpWith()} onRfp={vi.fn()} templateName="Standard RFP" />);
    expect(screen.getByText(/Template Standard RFP v1/)).toBeInTheDocument();
    expect(screen.queryByText(/tpl-1/)).toBeNull();
  });

  it("a save finishing after the user selected another slide updates the deck once via onRfp", async () => {
    let resolve!: (r: Rfp) => void;
    const updateSlide = vi.fn(() => new Promise<Rfp>((r) => { resolve = r; }));
    const onRfp = vi.fn();
    render(<DraftWorkspace api={makeFakeApi({ updateSlide })} rfp={rfpWith()} onRfp={onRfp} />);
    fireEvent.change(titleInput(), { target: { value: "Saved" } });
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await userEvent.click(screen.getByRole("button", { name: /Scope/ }));
    const reply = rfpWith();
    reply.slides[0].title = "Saved";
    await act(async () => resolve(reply));
    expect(onRfp).toHaveBeenCalledTimes(1);
    expect(onRfp).toHaveBeenCalledWith(reply);
    expect(titleInput().value).toBe("Scope");
  });

  it("omits template text when the rfp has none and uses singular for one slide", () => {
    render(
      <DraftWorkspace
        api={makeFakeApi()}
        rfp={makeRfp({ template_id: null, template_version: null })}
        onRfp={vi.fn()}
      />,
    );
    expect(screen.getByText(/1 slide(?!s)/)).toBeInTheDocument();
    expect(screen.queryByText(/tpl-1/)).toBeNull();
  });

  it("selecting a thumbnail shows that slide and tells the parent", async () => {
    const onSelectPosition = vi.fn();
    render(<DraftWorkspace api={makeFakeApi()} rfp={rfpWith()} onRfp={vi.fn()} onSelectPosition={onSelectPosition} />);
    await waitFor(() => expect(onSelectPosition).toHaveBeenLastCalledWith(1));
    await userEvent.click(screen.getByRole("button", { name: /Risks/ }));
    expect(titleInput().value).toBe("Risks");
    expect(onSelectPosition).toHaveBeenLastCalledWith(3);
  });

  it("keeps the selection valid when the selected slide disappears", async () => {
    const onSelectPosition = vi.fn();
    const api = makeFakeApi();
    const { rerender } = render(<DraftWorkspace api={api} rfp={rfpWith()} onRfp={vi.fn()} onSelectPosition={onSelectPosition} />);
    await userEvent.click(screen.getByRole("button", { name: /Risks/ }));
    rerender(<DraftWorkspace api={api} rfp={rfpWith({ slides: slides().slice(0, 2) })} onRfp={vi.fn()} onSelectPosition={onSelectPosition} />);
    expect(titleInput().value).toBe("Intro");
    await waitFor(() => expect(onSelectPosition).toHaveBeenLastCalledWith(1));
  });

  it("renders without crashing when there are no slides", () => {
    render(<DraftWorkspace api={makeFakeApi()} rfp={rfpWith({ slides: [] })} onRfp={vi.fn()} />);
    expect(screen.getByText(/0 slides/)).toBeInTheDocument();
    expect(screen.getByText(/no slides yet/i)).toBeInTheDocument();
  });

  it("survives sloppy slides", () => {
    const rfp = rfpWith({ slides: [null, { position: 2, title: null, body: 1 }, "x"] as unknown as RfpSlide[] });
    render(<DraftWorkspace api={makeFakeApi()} rfp={rfp} onRfp={vi.fn()} />);
    expect(screen.getByRole("heading", { name: "Draft & Refine Slides" })).toBeInTheDocument();
  });

  describe("chips", () => {
    it("fill the chat input and never send", async () => {
      const chat = vi.fn();
      render(<DraftWorkspace api={makeFakeApi({ chat })} rfp={rfpWith()} onRfp={vi.fn()} />);
      await userEvent.click(screen.getByRole("button", { name: /Add a slide about/ }));
      expect(chatInput().value).toBe("Add a slide about ");
      await userEvent.click(screen.getByRole("button", { name: /Rename slide 1/ }));
      expect(chatInput().value).toMatch(/^Rename slide 1 to/);
      expect(chat).not.toHaveBeenCalled();
    });

    it("rename chip follows the selected slide", async () => {
      render(<DraftWorkspace api={makeFakeApi()} rfp={rfpWith()} onRfp={vi.fn()} />);
      await userEvent.click(screen.getByRole("button", { name: /Risks/ }));
      await userEvent.click(screen.getByRole("button", { name: /Rename slide 3/ }));
      expect(chatInput().value).toMatch(/^Rename slide 3 to/);
    });

    it("the filled text can be sent by the user and is what chat receives", async () => {
      const result: ChatEditResult = { slides: slides(), reply: "ok", suggestions: [] };
      const chat = vi.fn().mockResolvedValue(result);
      render(<DraftWorkspace api={makeFakeApi({ chat })} rfp={rfpWith()} onRfp={vi.fn()} />);
      await userEvent.click(screen.getByRole("button", { name: /Add a slide about/ }));
      await userEvent.type(chatInput(), "Security");
      await userEvent.click(screen.getByRole("button", { name: "Send" }));
      expect(chat).toHaveBeenCalledWith("rfp-1", "Add a slide about Security");
    });
  });

  describe("chat reply", () => {
    it("updates the rfp slides via onRfp keeping the rest of the rfp", async () => {
      const newSlides: RfpSlide[] = [{ position: 1, title: "Renamed", body: "b", notes: "" }];
      const chat = vi.fn().mockResolvedValue({ slides: newSlides, reply: "done", suggestions: [] });
      const onRfp = vi.fn();
      const rfp = rfpWith();
      render(<DraftWorkspace api={makeFakeApi({ chat })} rfp={rfp} onRfp={onRfp} />);
      await userEvent.type(chatInput(), "rename");
      await userEvent.click(screen.getByRole("button", { name: "Send" }));
      await waitFor(() => expect(onRfp).toHaveBeenCalledTimes(1));
      expect(onRfp.mock.calls[0][0]).toEqual({ ...rfp, slides: newSlides });
    });

    it("uses the latest rfp, not the one captured when the request started", async () => {
      let resolve!: (r: ChatEditResult) => void;
      const chat = vi.fn(() => new Promise<ChatEditResult>((r) => { resolve = r; }));
      const onRfp = vi.fn();
      const api = makeFakeApi({ chat });
      const { rerender } = render(<DraftWorkspace api={api} rfp={rfpWith()} onRfp={onRfp} />);
      await userEvent.type(chatInput(), "x");
      await userEvent.click(screen.getByRole("button", { name: "Send" }));
      rerender(<DraftWorkspace api={api} rfp={rfpWith({ title: "Retitled" })} onRfp={onRfp} />);
      await act(async () => resolve({ slides: slides(), reply: "r", suggestions: [] }));
      expect(onRfp.mock.calls[0][0].title).toBe("Retitled");
    });

    it("ignores a late reply after the rfp changed (keyed by rfp_id)", async () => {
      let resolve!: (r: ChatEditResult) => void;
      const chat = vi.fn(() => new Promise<ChatEditResult>((r) => { resolve = r; }));
      const onRfp = vi.fn();
      const api = makeFakeApi({ chat });
      const { rerender } = render(<DraftWorkspace api={api} rfp={rfpWith()} onRfp={onRfp} />);
      await userEvent.type(chatInput(), "x");
      await userEvent.click(screen.getByRole("button", { name: "Send" }));
      rerender(<DraftWorkspace api={api} rfp={rfpWith({ rfp_id: "rfp-2" })} onRfp={onRfp} />);
      await act(async () => resolve({ slides: slides(), reply: "stale", suggestions: [] }));
      expect(onRfp).not.toHaveBeenCalled();
      expect(screen.queryByText("stale")).toBeNull();
      expect(chatInput()).toBeEnabled();
    });
  });

  describe("non-draft statuses", () => {
    it.each(["in_review", "final"] as const)("%s: renders a readable slide without edit actions", async (status) => {
      const chat = vi.fn();
      render(<DraftWorkspace api={makeFakeApi({ chat })} rfp={rfpWith({ status })} onRfp={vi.fn()} />);
      expect(screen.queryByLabelText("Ask for a change")).toBeNull();
      expect(screen.queryByRole("button", { name: /Add a slide about/ })).toBeNull();
      expect(screen.queryByRole("button", { name: /Rename slide 1/ })).toBeNull();
      expect(screen.getByRole("article")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
      expect(chat).not.toHaveBeenCalled();
    });
  });

  it("saving an edit in the workspace calls api.updateSlide only after the click", async () => {
    const updateSlide = vi.fn().mockResolvedValue(rfpWith());
    const onRfp = vi.fn();
    render(<DraftWorkspace api={makeFakeApi({ updateSlide })} rfp={rfpWith()} onRfp={onRfp} />);
    fireEvent.change(titleInput(), { target: { value: "Changed" } });
    expect(updateSlide).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    expect(updateSlide).toHaveBeenCalledWith("rfp-1", 1, { title: "Changed" });
    await waitFor(() => expect(onRfp).toHaveBeenCalled());
  });

  it("calls no API on render or on selecting slides", async () => {
    const api = makeFakeApi();
    render(<DraftWorkspace api={api} rfp={rfpWith()} onRfp={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Scope/ }));
    for (const name of ["chat", "updateSlide", "finalize", "getRfp"] as const) {
      expect(api[name]).not.toHaveBeenCalled();
    }
  });
});
