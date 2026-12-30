import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ReviewBar } from "./ReviewBar";
import { makeFakeApi, makeRfp } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { Api, Rfp } from "../api/types";

const GENERIC = "Could not reach the server. Check that the backend is running and try again.";

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup(over: Partial<Api> = {}, rfp: Rfp = makeRfp()) {
  const api = makeFakeApi({
    submitForReview: vi.fn(async (id: string, by: string) =>
      makeRfp({ rfp_id: id, status: "in_review", submitted_by: by, revision: 1 }),
    ),
    returnToDraft: vi.fn(async (id: string) => makeRfp({ rfp_id: id, status: "draft", revision: 2 })),
    ...over,
  });
  const onRfp = vi.fn();
  const user = userEvent.setup({ applyAccept: false });
  const utils = render(<ReviewBar api={api} rfp={rfp} onRfp={onRfp} />);
  return { api, onRfp, user, ...utils };
}

describe("ReviewBar", () => {
  it("shows only the send-for-review form for a draft and calls nothing until a click", () => {
    const { api } = setup();
    expect(screen.getByLabelText("Your name (sending for review)")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send for review" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Return to draft" })).not.toBeInTheDocument();
    expect(api.submitForReview).not.toHaveBeenCalled();
    expect(api.returnToDraft).not.toHaveBeenCalled();
  });

  it("sends the trimmed name and reports the confirmed reply", async () => {
    const { api, onRfp, user } = setup();
    await user.type(screen.getByLabelText("Your name (sending for review)"), "  Ann  ");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    expect(api.submitForReview).toHaveBeenCalledWith("rfp-1", "Ann");
    await waitFor(() => expect(onRfp).toHaveBeenCalledTimes(1));
    expect(onRfp.mock.calls[0][0].status).toBe("in_review");
    expect(await screen.findByRole("status")).toHaveTextContent(/sent for review/i);
  });

  it.each([["U+3164", "ㅤ"], ["U+2800", "⠀"], ["U+115F", "ᅟ"], ["U+1160", "ᅠ"], ["U+FFA0", "ﾠ"], ["spaces", "   "], ["ZWSP", "​​"]])(
    "rejects a blank name made of %s",
    async (_label, ch) => {
      const { api, user } = setup();
      await user.type(screen.getByLabelText("Your name (sending for review)"), ch);
      await user.click(screen.getByRole("button", { name: "Send for review" }));
      expect(screen.getByRole("alert")).toHaveTextContent(/name/i);
      expect(api.submitForReview).not.toHaveBeenCalled();
    },
  );

  it("sends exactly once on a double submit", async () => {
    const d = deferred<Rfp>();
    const { api, user } = setup({ submitForReview: vi.fn(() => d.promise) });
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    const form = screen.getByRole("button", { name: "Send for review" }).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(api.submitForReview).toHaveBeenCalledTimes(1);
    await act(async () => {
      d.resolve(makeRfp({ status: "in_review" }));
    });
  });

  it("treats a reply for another rfp_id or a wrong status as an error, not success", async () => {
    const wrongId = vi.fn(async () => makeRfp({ rfp_id: "other", status: "in_review" }));
    const first = setup({ submitForReview: wrongId });
    await first.user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await first.user.click(screen.getByRole("button", { name: "Send for review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/did not confirm/i);
    expect(first.onRfp).not.toHaveBeenCalled();
    expect(screen.queryByText(/sent for review\./i)).not.toBeInTheDocument();
    first.unmount();

    const wrongStatus = vi.fn(async () => makeRfp({ status: "draft" }));
    const second = setup({ submitForReview: wrongStatus });
    await second.user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await second.user.click(screen.getByRole("button", { name: "Send for review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/did not confirm/i);
    expect(second.onRfp).not.toHaveBeenCalled();
  });

  it("ignores a late reply after the RFP on screen changed", async () => {
    const d = deferred<Rfp>();
    const { onRfp, user, rerender, api } = setup({ submitForReview: vi.fn(() => d.promise) });
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    rerender(<ReviewBar api={api} rfp={makeRfp({ rfp_id: "rfp-2" })} onRfp={onRfp} />);
    expect(screen.getByLabelText("Your name (sending for review)")).toHaveValue("");
    await act(async () => {
      d.resolve(makeRfp({ status: "in_review" }));
    });
    expect(onRfp).not.toHaveBeenCalled();
    expect(screen.queryByText(/sent for review\./i)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send for review" })).toBeEnabled();
  });

  it("shows the server detail, the generic message for network errors, and keeps the typed name", async () => {
    const submitForReview = vi
      .fn<Api["submitForReview"]>()
      .mockRejectedValueOnce(new ApiError(400, "name must not be blank"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockRejectedValueOnce(new SyntaxError("bad json"));
    const { user } = setup({ submitForReview });
    const input = screen.getByLabelText("Your name (sending for review)");
    await user.type(input, "Ann");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("name must not be blank");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(GENERIC));
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(GENERIC));
    expect(input).toHaveValue("Ann");
  });

  it("offers Return to draft with its own name field for an RFP in review", async () => {
    const inReview = makeRfp({ status: "in_review" });
    const { api, onRfp, user } = setup({}, inReview);
    expect(screen.queryByLabelText("Your name (sending for review)")).not.toBeInTheDocument();
    const input = screen.getByLabelText("Your name (returning to draft)");
    expect(input).toHaveValue("");
    await user.click(screen.getByRole("button", { name: "Return to draft" }));
    expect(api.returnToDraft).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/name/i);
    await user.type(input, " Bea ");
    await user.click(screen.getByRole("button", { name: "Return to draft" }));
    expect(api.returnToDraft).toHaveBeenCalledWith("rfp-1", "Bea");
    await waitFor(() => expect(onRfp).toHaveBeenCalledTimes(1));
    expect(onRfp.mock.calls[0][0].status).toBe("draft");
  });

  it("never reuses a typed name between the two fields", async () => {
    const draftRfp = makeRfp();
    const { api, user, rerender, onRfp } = setup({}, draftRfp);
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    rerender(<ReviewBar api={api} rfp={makeRfp({ status: "in_review", revision: 1 })} onRfp={onRfp} />);
    expect(screen.getByLabelText("Your name (returning to draft)")).toHaveValue("");
    await user.type(screen.getByLabelText("Your name (returning to draft)"), "Bea");
    rerender(<ReviewBar api={api} rfp={makeRfp({ status: "draft", revision: 2 })} onRfp={onRfp} />);
    expect(screen.getByLabelText("Your name (sending for review)")).toHaveValue("");
  });

  it("treats a non-confirming return reply as an error", async () => {
    const returnToDraft = vi.fn(async () => makeRfp({ status: "in_review" }));
    const { onRfp, user } = setup({ returnToDraft }, makeRfp({ status: "in_review" }));
    await user.type(screen.getByLabelText("Your name (returning to draft)"), "Bea");
    await user.click(screen.getByRole("button", { name: "Return to draft" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/did not confirm/i);
    expect(onRfp).not.toHaveBeenCalled();
  });

  it("offers no actions once the RFP is final", () => {
    setup({}, makeRfp({ status: "final" }));
    expect(screen.queryByRole("button", { name: /send for review|return to draft/i })).not.toBeInTheDocument();
    expect(screen.getByText(/final/i)).toBeInTheDocument();
  });

  it("shows the server detail with a Reload button on a stale-copy error and refetches", async () => {
    const submitForReview = vi.fn().mockRejectedValue(new ApiError(409, "This RFP changed, reload it."));
    const getRfp = vi.fn(async () => makeRfp({ revision: 7 }));
    const { onRfp, user } = setup({ submitForReview, getRfp });
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This RFP changed, reload it.");
    expect(getRfp).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Reload this RFP" }));
    expect(getRfp).toHaveBeenCalledWith("rfp-1");
    await waitFor(() => expect(onRfp).toHaveBeenCalledTimes(1));
    expect(onRfp.mock.calls[0][0].revision).toBe(7);
    await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
  });

  it("also offers Reload for a 400 whose message says the RFP changed", async () => {
    const returnToDraft = vi.fn().mockRejectedValue(new ApiError(400, "this RFP changed, reload"));
    setup({ returnToDraft }, makeRfp({ status: "in_review" }));
    await userEvent.setup({ applyAccept: false }).type(screen.getByLabelText("Your name (returning to draft)"), "Bea");
    fireEvent.submit(screen.getByRole("button", { name: "Return to draft" }).closest("form")!);
    expect(await screen.findByRole("button", { name: "Reload this RFP" })).toBeInTheDocument();
  });

  it("does not offer Reload for an ordinary error and ignores a reload reply for another RFP", async () => {
    const submitForReview = vi.fn().mockRejectedValue(new ApiError(400, "name must not be blank"));
    const { user } = setup({ submitForReview });
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    await screen.findByRole("alert");
    expect(screen.queryByRole("button", { name: "Reload this RFP" })).not.toBeInTheDocument();
  });

  it("drops a reload reply that belongs to another rfp_id", async () => {
    const submitForReview = vi.fn().mockRejectedValue(new ApiError(409, "changed"));
    const getRfp = vi.fn(async () => makeRfp({ rfp_id: "other" }));
    const { onRfp, user } = setup({ submitForReview, getRfp });
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    await user.click(await screen.findByRole("button", { name: "Reload this RFP" }));
    await waitFor(() => expect(getRfp).toHaveBeenCalled());
    expect(onRfp).not.toHaveBeenCalled();
    expect(await screen.findByRole("alert")).toHaveTextContent(/did not confirm|unexpected/i);
  });

  it("treats HTTP 409 as a stale copy whatever the wording, and a non-409 with unrelated wording as ordinary", async () => {
    const submitForReview = vi.fn().mockRejectedValue(new ApiError(409, "Conflict: version mismatch"));
    const getRfp = vi.fn(async () => makeRfp({ revision: 4 }));
    const { onRfp, user } = setup({ submitForReview, getRfp });
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.click(screen.getByRole("button", { name: "Send for review" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Conflict: version mismatch");
    await user.click(screen.getByRole("button", { name: "Reload this RFP" }));
    await waitFor(() => expect(onRfp).toHaveBeenCalledWith(expect.objectContaining({ revision: 4 })));
    expect(getRfp).toHaveBeenCalledWith("rfp-1");
  });
});

