import { describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RequirementsPanel } from "./RequirementsPanel";
import { makeFakeApi } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { NormalizedDoc, RequirementsSummary } from "../api/types";

const doc: NormalizedDoc = {
  filename: "rfp.pdf",
  kind: "pdf",
  sections: [
    { title: "a", text: "x", source_ref: "p1" },
    { title: "b", text: "y", source_ref: "p2" },
  ],
};
const summary: RequirementsSummary = {
  title: "Portal",
  use_case: "Citizen portal",
  scope: ["Login", "Payments"],
  constraints: ["Budget 1M"],
  evaluation: ["Price"],
};
const pdf = () => new File(["x"], "rfp.pdf", { type: "application/pdf" });

function setup(over: Parameters<typeof makeFakeApi>[0] = {}) {
  const api = makeFakeApi({
    uploadRequirements: vi.fn(async () => doc),
    summarize: vi.fn(async () => summary),
    ...over,
  });
  const onConfirm = vi.fn();
  const utils = render(<RequirementsPanel api={api} onConfirm={onConfirm} />);
  return { api, onConfirm, user: userEvent.setup({ applyAccept: false }), ...utils };
}
const pick = (user: ReturnType<typeof userEvent.setup>, f = pdf()) =>
  user.upload(screen.getByLabelText(/requirements document/i), f);

describe("RequirementsPanel", () => {
  it("states accepted and unsupported types", () => {
    setup();
    const input = screen.getByLabelText(/requirements document/i);
    expect(input).toHaveAttribute("accept", ".pptx,.docx,.pdf");
    expect(screen.getByText(/save older \.ppt or \.doc files/i)).toBeInTheDocument();
  });

  it("uploads, summarizes, edits and confirms trimmed values", async () => {
    const { api, onConfirm, user } = setup();
    await pick(user);
    expect(await screen.findByLabelText("Title")).toHaveValue("Portal");
    expect(api.summarize).toHaveBeenCalledWith(doc);
    expect(screen.getByText(/rfp\.pdf/)).toBeInTheDocument();
    expect(screen.getByText(/2 sections/)).toBeInTheDocument();
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/scope/i)).toHaveValue("Login\nPayments");

    await user.clear(screen.getByLabelText("Title"));
    await user.type(screen.getByLabelText("Title"), "  New title  ");
    await user.clear(screen.getByLabelText(/scope/i));
    await user.type(screen.getByLabelText(/scope/i), " A \n\n  \nB{enter}");
    await user.click(screen.getByRole("button", { name: "Use this summary" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
    expect(onConfirm).toHaveBeenCalledWith({
      title: "New title",
      use_case: "Citizen portal",
      scope: ["A", "B"],
      constraints: ["Budget 1M"],
      evaluation: ["Price"],
    });
  });

  it("blocks confirm when the title is blank", async () => {
    const { onConfirm, user } = setup();
    await pick(user);
    await user.clear(await screen.findByLabelText("Title"));
    await user.click(screen.getByRole("button", { name: "Use this summary" }));
    expect(onConfirm).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent(/title is required/i);
  });

  it.each([
    [400, "Unsupported file type"],
    [413, "File too large"],
    [422, "Could not parse the document"],
  ])("shows ApiError detail for upload %i", async (status, detail) => {
    const { user, onConfirm } = setup({
      uploadRequirements: vi.fn(async () => {
        throw new ApiError(status, detail);
      }),
    });
    await pick(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it("shows ApiError detail when summarize fails", async () => {
    const { user } = setup({
      summarize: vi.fn(async () => {
        throw new ApiError(500, "Summarizer down");
      }),
    });
    await pick(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("Summarizer down");
  });

  it("shows a generic message for a network TypeError", async () => {
    const { user } = setup({
      uploadRequirements: vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    });
    await pick(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not reach the server/i);
  });

  it("shows a generic message for a non-JSON SyntaxError", async () => {
    const { user } = setup({
      summarize: vi.fn(async () => {
        throw new SyntaxError("Unexpected token <");
      }),
    });
    await pick(user);
    const alert = await screen.findByRole("alert");
    expect(alert.textContent?.trim()).not.toBe("");
    expect(alert).toHaveTextContent(/could not reach the server/i);
  });

  it("recovers after an error by choosing another file", async () => {
    const upload = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(400, "Bad type"))
      .mockResolvedValueOnce(doc);
    const { user } = setup({ uploadRequirements: upload });
    await pick(user, new File(["x"], "a.ppt"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Bad type");
    await pick(user);
    expect(await screen.findByLabelText("Title")).toHaveValue("Portal");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("resets with Choose another file", async () => {
    const { user } = setup();
    await pick(user);
    await screen.findByLabelText("Title");
    await user.click(screen.getByRole("button", { name: /choose another file/i }));
    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/requirements document/i)).toBeInTheDocument();
  });

  it("shows progress while working", async () => {
    let release!: (d: NormalizedDoc) => void;
    const { user } = setup({
      uploadRequirements: vi.fn(() => new Promise<NormalizedDoc>((r) => (release = r))),
    });
    await pick(user);
    expect(screen.getByRole("status")).toHaveTextContent(/uploading/i);
    await act(async () => release(doc));
    await screen.findByLabelText("Title");
  });

  it("ignores late results after unmount", async () => {
    let release!: (d: NormalizedDoc) => void;
    const summarize = vi.fn(async () => summary);
    const err = vi.spyOn(console, "error").mockImplementation(() => {});
    const { user, unmount } = setup({
      uploadRequirements: vi.fn(() => new Promise<NormalizedDoc>((r) => (release = r))),
      summarize,
    });
    await pick(user);
    unmount();
    await act(async () => release(doc));
    expect(summarize).not.toHaveBeenCalled();
    expect(err).not.toHaveBeenCalled();
    err.mockRestore();
  });

  it("ignores a stale result when a newer file was chosen", async () => {
    const resolvers: Array<(d: NormalizedDoc) => void> = [];
    const second: NormalizedDoc = { ...doc, filename: "second.pdf" };
    const { user } = setup({
      uploadRequirements: vi.fn(() => new Promise<NormalizedDoc>((r) => resolvers.push(r))),
    });
    await pick(user, new File(["1"], "first.pdf"));
    await pick(user, new File(["2"], "second.pdf"));
    await act(async () => resolvers[1](second));
    await screen.findByLabelText("Title");
    await act(async () => resolvers[0]({ ...doc, filename: "first.pdf" }));
    await waitFor(() => expect(screen.getByText(/second\.pdf/)).toBeInTheDocument());
    expect(screen.queryByText(/first\.pdf/)).not.toBeInTheDocument();
  });
});
