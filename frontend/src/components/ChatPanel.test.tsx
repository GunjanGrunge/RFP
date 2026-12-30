import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ChatPanel } from "./ChatPanel";
import { makeFakeApi } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { ChatEditResult, RfpSlide } from "../api/types";

const slides: RfpSlide[] = [{ position: 1, title: "Scope", body: "b", notes: "n" }];
const result: ChatEditResult = { slides, reply: "Renamed slide 2.", suggestions: ["Add a slide about Risks", "Remove slide 3"] };

function setup(chat: (id: string, text: string) => Promise<ChatEditResult>, disabled = false) {
  const chatFn = vi.fn(chat);
  const onSlides = vi.fn();
  const api = makeFakeApi({ chat: chatFn });
  render(<ChatPanel api={api} rfpId="rfp-1" disabled={disabled} onSlides={onSlides} />);
  return { chatFn, onSlides };
}

const input = () => screen.getByLabelText("Ask for a change") as HTMLTextAreaElement | HTMLInputElement;

describe("ChatPanel", () => {
  it("shows hint examples", () => {
    setup(() => Promise.resolve(result));
    expect(screen.getByText(/rename slide 2 to Scope/i)).toBeInTheDocument();
    expect(screen.getByText(/add a slide about Security/i)).toBeInTheDocument();
    expect(screen.getByText(/remove slide 3/i)).toBeInTheDocument();
  });

  it("sends the instruction, lists both messages, calls onSlides and clears input", async () => {
    const { chatFn, onSlides } = setup(() => Promise.resolve(result));
    await userEvent.type(input(), "rename slide 2 to Scope");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    expect(chatFn).toHaveBeenCalledWith("rfp-1", "rename slide 2 to Scope");
    expect(await screen.findByText("Renamed slide 2.")).toBeInTheDocument();
    expect(screen.getByText("rename slide 2 to Scope", { selector: "li *, li" })).toBeInTheDocument();
    expect(onSlides).toHaveBeenCalledWith(slides);
    expect(input().value).toBe("");
  });

  it("puts the reply inside the aria-live region", async () => {
    setup(() => Promise.resolve(result));
    await userEvent.type(input(), "a");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    const reply = await screen.findByText("Renamed slide 2.");
    expect(reply.closest("[aria-live]")).not.toBeNull();
  });

  it("suggestions fill the input and do not send", async () => {
    const { chatFn } = setup(() => Promise.resolve(result));
    await userEvent.type(input(), "x");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    const sug = await screen.findByRole("button", { name: "Remove slide 3" });
    chatFn.mockClear();
    await userEvent.click(sug);
    expect(input().value).toBe("Remove slide 3");
    expect(chatFn).not.toHaveBeenCalled();
  });

  it("blank input does not send", async () => {
    const { chatFn } = setup(() => Promise.resolve(result));
    await userEvent.type(input(), "   ");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    expect(chatFn).not.toHaveBeenCalled();
  });

  it("busy state prevents double submit", async () => {
    let resolve!: (r: ChatEditResult) => void;
    const { chatFn } = setup(() => new Promise((r) => { resolve = r; }));
    await userEvent.type(input(), "do it");
    const btn = screen.getByRole("button", { name: /send|submit|ask/i });
    await userEvent.click(btn);
    expect(btn).toBeDisabled();
    await userEvent.click(btn);
    expect(chatFn).toHaveBeenCalledTimes(1);
    resolve(result);
    await screen.findByText("Renamed slide 2.");
    expect(btn).toBeEnabled();
  });

  it("shows ApiError detail in an alert and keeps the typed text", async () => {
    const { onSlides } = setup(() => Promise.reject(new ApiError(400, "RFP is final")));
    await userEvent.type(input(), "remove slide 3");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("RFP is final");
    expect(input().value).toBe("remove slide 3");
    expect(onSlides).not.toHaveBeenCalled();
  });

  it.each([
    ["network TypeError", new TypeError("Failed to fetch")],
    ["SyntaxError", new SyntaxError("Unexpected token")],
  ])("shows a generic message for %s and keeps text", async (_n, err) => {
    setup(() => Promise.reject(err));
    await userEvent.type(input(), "keep me");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not reach the server/i);
    expect(input().value).toBe("keep me");
  });

  it("clears a previous error on the next successful send", async () => {
    const chat = vi.fn().mockRejectedValueOnce(new ApiError(500, "boom")).mockResolvedValueOnce(result);
    setup(chat);
    await userEvent.type(input(), "a");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    await screen.findByRole("alert");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    await screen.findByText("Renamed slide 2.");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("when disabled, input and submit are disabled with an explanation", () => {
    setup(() => Promise.resolve(result), true);
    expect(input()).toBeDisabled();
    expect(screen.getByRole("button", { name: /send|submit|ask/i })).toBeDisabled();
    expect(screen.getByText(/final/i)).toBeInTheDocument();
  });

  it("renders reply text as text, not HTML", async () => {
    setup(() => Promise.resolve({ ...result, reply: '<img src=x onerror="alert(1)">' }));
    await userEvent.type(input(), "a");
    await userEvent.click(screen.getByRole("button", { name: /send|submit|ask/i }));
    expect(await screen.findByText('<img src=x onerror="alert(1)">')).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
  });

  it("disables suggestion buttons when disabled", async () => {
    const chatFn = vi.fn(() => Promise.resolve(result));
    const api = makeFakeApi({ chat: chatFn });
    const { rerender } = render(<ChatPanel api={api} rfpId="rfp-1" disabled={false} onSlides={vi.fn()} />);
    await userEvent.type(input(), "a");
    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    const sug = await screen.findByRole("button", { name: "Remove slide 3" });
    rerender(<ChatPanel api={api} rfpId="rfp-1" disabled={true} onSlides={vi.fn()} />);
    expect(sug).toBeDisabled();
  });

  it("a second form submit (Enter) while pending sends nothing and the textarea is disabled while busy", async () => {
    let resolve!: (r: ChatEditResult) => void;
    const { chatFn } = setup(() => new Promise((r) => { resolve = r; }));
    await userEvent.type(input(), "do it");
    await userEvent.click(screen.getByRole("button", { name: /send/i }));
    expect(input()).toBeDisabled();
    const form = input().closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(chatFn).toHaveBeenCalledTimes(1);
    resolve(result);
    await screen.findByText("Renamed slide 2.");
    expect(input()).toBeEnabled();
  });

  describe("stale and sloppy replies", () => {
    function deferred() {
      const calls: { id: string; resolve: (r: ChatEditResult) => void; reject: (e: unknown) => void }[] = [];
      const chat = vi.fn(
        (id: string) => new Promise<ChatEditResult>((resolve, reject) => { calls.push({ id, resolve, reject }); }),
      );
      return { calls, api: makeFakeApi({ chat }) };
    }
    const send = async (text: string) => {
      await userEvent.type(input(), text);
      await userEvent.click(screen.getByRole("button", { name: /send/i }));
    };

    it("ignores a late reply after rfpId changed and resets the panel", async () => {
      const { calls, api } = deferred();
      const onSlides = vi.fn();
      const { rerender } = render(<ChatPanel api={api} rfpId="A" disabled={false} onSlides={onSlides} />);
      await send("for A");
      rerender(<ChatPanel api={api} rfpId="B" disabled={false} onSlides={onSlides} />);
      await waitFor(() => expect(input()).toBeEnabled());
      expect(screen.getByRole("button", { name: /send/i })).toBeEnabled();
      expect(input().value).toBe("");
      await act(async () => { calls[0].resolve(result); });
      expect(onSlides).not.toHaveBeenCalled();
      expect(screen.queryByText("Renamed slide 2.")).toBeNull();
      expect(screen.queryByRole("button", { name: "Remove slide 3" })).toBeNull();
    });

    it("ignores a late error for an old rfpId", async () => {
      const { calls, api } = deferred();
      const { rerender } = render(<ChatPanel api={api} rfpId="A" disabled={false} onSlides={vi.fn()} />);
      await send("x");
      rerender(<ChatPanel api={api} rfpId="B" disabled={false} onSlides={vi.fn()} />);
      await act(async () => { calls[0].reject(new ApiError(500, "old boom")); });
      expect(screen.queryByRole("alert")).toBeNull();
    });

    it("a request for A does not leave the panel busy for B, and B's reply applies", async () => {
      const { calls, api } = deferred();
      const onSlides = vi.fn();
      const { rerender } = render(<ChatPanel api={api} rfpId="A" disabled={false} onSlides={onSlides} />);
      await send("one");
      rerender(<ChatPanel api={api} rfpId="B" disabled={false} onSlides={onSlides} />);
      await send("two");
      expect(calls).toHaveLength(2);
      await act(async () => { calls[0].resolve(result); });
      expect(input()).toBeDisabled();
      await act(async () => { calls[1].resolve({ ...result, reply: "B reply" }); });
      expect(await screen.findByText("B reply")).toBeInTheDocument();
      expect(onSlides).toHaveBeenCalledTimes(1);
      expect(input()).toBeEnabled();
    });

    it("does not call onSlides after unmount", async () => {
      const { calls, api } = deferred();
      const onSlides = vi.fn();
      const err = vi.spyOn(console, "error").mockImplementation(() => {});
      const { unmount } = render(<ChatPanel api={api} rfpId="A" disabled={false} onSlides={onSlides} />);
      await send("x");
      unmount();
      await act(async () => { calls[0].resolve(result); });
      expect(onSlides).not.toHaveBeenCalled();
      err.mockRestore();
    });

    it.each([
      ["missing slides", { reply: "r", suggestions: [] }],
      ["non-array slides", { reply: "r", slides: "nope", suggestions: [] }],
      ["null slides", { reply: "r", slides: null, suggestions: [] }],
    ])("treats %s as an unexpected reply and does not call onSlides", async (_n, bad) => {
      const onSlides = vi.fn();
      const api = makeFakeApi({ chat: () => Promise.resolve(bad as unknown as ChatEditResult) });
      render(<ChatPanel api={api} rfpId="A" disabled={false} onSlides={onSlides} />);
      await send("keep");
      expect(await screen.findByRole("alert")).toHaveTextContent("The server sent an unexpected reply");
      expect(onSlides).not.toHaveBeenCalled();
      expect(input().value).toBe("keep");
    });

    it("tolerates missing suggestions and reply", async () => {
      const onSlides = vi.fn();
      const bad = { slides } as unknown as ChatEditResult;
      const api = makeFakeApi({ chat: () => Promise.resolve(bad) });
      render(<ChatPanel api={api} rfpId="A" disabled={false} onSlides={onSlides} />);
      await send("go");
      await waitFor(() => expect(onSlides).toHaveBeenCalledWith(slides));
      expect(screen.getByRole("button", { name: /send/i })).toBeEnabled();
      expect(screen.queryByRole("alert")).toBeNull();
    });
  });
});
