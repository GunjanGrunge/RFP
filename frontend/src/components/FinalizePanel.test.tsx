import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FinalizePanel, isBlankName as panelIsBlankName } from "./FinalizePanel";
import { isBlankName } from "../lib/names";
import { makeFakeApi } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { Api, Rfp, Template } from "../api/types";

const GENERIC = "Could not reach the server. Check that the backend is running and try again.";

const rfp: Rfp = {
  rfp_id: "r1",
  title: "Deck",
  use_case: "u",
  status: "draft",
  created_by: "Ann",
  template_id: "t1",
  template_version: 2,
  slides: [],
  final_file_ref: null,
};

const aiDraft: Template = {
  template_id: "t1",
  version: 2,
  name: "Proposed Deck",
  source: "ai",
  status: "draft",
  structure: { sections: [] },
  layout_file_ref: null,
};
const approved: Template = { ...aiDraft, status: "approved" };

function setup(over: Partial<Api> = {}, r: Rfp = rfp) {
  const getTemplate = vi.fn(async () => aiDraft);
  const approveTemplate = vi.fn(async () => approved);
  const finalize = vi.fn(async () => ({ ...r, status: "final" as const }));
  const api = makeFakeApi({ getTemplate, approveTemplate, finalize, ...over });
  const onRfp = vi.fn();
  const utils = render(<FinalizePanel api={api} rfp={r} onRfp={onRfp} />);
  return { api, getTemplate, approveTemplate, finalize, onRfp, ...utils };
}

const finalizeBtn = () => screen.getByRole("button", { name: "Finalize RFP" });

describe("FinalizePanel", () => {
  it("loads the template on mount and labels an AI draft", async () => {
    const { getTemplate } = setup();
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    expect(await screen.findByText("Proposed Deck")).toBeInTheDocument();
    expect(getTemplate).toHaveBeenCalledWith("t1", 2);
    expect(screen.getByText("AI-proposed, draft until a person approves it")).toBeInTheDocument();
    expect(screen.getByText(/This response is a draft/i)).toHaveTextContent(/draft/i);
  });

  it("blocks finalize with a reason until the template is approved, and makes no call unprompted", async () => {
    const { finalize, approveTemplate } = setup();
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Bo");
    expect(finalizeBtn()).toBeDisabled();
    expect(screen.getByText(/template must be approved/i)).toBeInTheDocument();
    expect(finalize).not.toHaveBeenCalled();
    expect(approveTemplate).not.toHaveBeenCalled();
  });

  it("approve needs a name, then calls approveTemplate and unlocks finalize", async () => {
    const { approveTemplate } = setup();
    await screen.findByText("Proposed Deck");
    const approveBtn = screen.getByRole("button", { name: "Approve this template" });
    expect(approveBtn).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "  Cy ");
    await userEvent.click(approveBtn);
    expect(approveTemplate).toHaveBeenCalledWith("t1", 2, "Cy");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Approve this template" })).not.toBeInTheDocument());
    // finalize still needs its own name, approver name not reused
    expect(screen.getByLabelText("Your name")).toHaveValue("");
    expect(finalizeBtn()).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Your name"), "Di");
    expect(finalizeBtn()).toBeEnabled();
  });

  it("an ambiguous approve response is not shown as approved", async () => {
    setup({ approveTemplate: vi.fn(async () => aiDraft) });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "Cy");
    await userEvent.click(screen.getByRole("button", { name: "Approve this template" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not confirm/i);
    expect(screen.getByRole("button", { name: "Approve this template" })).toBeInTheDocument();
  });

  it("finalizes an approved template with a typed name and reports the result", async () => {
    const { finalize, onRfp } = setup({ getTemplate: vi.fn(async () => ({ ...aiDraft, source: "library" as const, status: "approved" as const })) });
    await screen.findByText("Proposed Deck");
    expect(screen.queryByRole("button", { name: "Approve this template" })).not.toBeInTheDocument();
    expect(screen.getByText(/Finalize after reviewing/i)).toHaveTextContent(/locks the slides/i);
    expect(finalizeBtn()).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Your name"), "   ");
    expect(finalizeBtn()).toBeDisabled();
    await userEvent.clear(screen.getByLabelText("Your name"));
    await userEvent.type(screen.getByLabelText("Your name"), " Eve ");
    await userEvent.click(finalizeBtn());
    expect(finalize).toHaveBeenCalledWith("r1", "Eve");
    await waitFor(() => expect(onRfp).toHaveBeenCalledWith(expect.objectContaining({ status: "final" })));
  });

  it("a double click sends one finalize request", async () => {
    let resolve!: (r: Rfp) => void;
    const finalize = vi.fn(() => new Promise<Rfp>((res) => (resolve = res)));
    setup({ getTemplate: vi.fn(async () => approved), finalize });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    const btn = finalizeBtn();
    await userEvent.dblClick(btn);
    expect(finalize).toHaveBeenCalledTimes(1);
    expect(btn).toBeDisabled();
    resolve({ ...rfp, status: "final" });
  });

  it("a double click sends one approve request", async () => {
    const approveTemplate = vi.fn(() => new Promise<Template>(() => {}));
    setup({ approveTemplate });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "Cy");
    await userEvent.dblClick(screen.getByRole("button", { name: "Approve this template" }));
    expect(approveTemplate).toHaveBeenCalledTimes(1);
  });

  it("an already-final RFP shows its approval record and exports without asking for a name", async () => {
    const { finalize, approveTemplate } = setup(
      { getTemplate: vi.fn(async () => aiDraft) },
      { ...rfp, status: "final" },
    );
    await screen.findByText(/Proposed Deck/);
    expect(screen.getByRole("heading", { name: "Approval record" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Finalize RFP" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve this template" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /PPTX/ })).toBeInTheDocument();
    expect(finalize).not.toHaveBeenCalled();
    expect(approveTemplate).not.toHaveBeenCalled();
  });

  it("shows plain download links built from exportUrl, with a LibreOffice note", async () => {
    const { api } = setup();
    await screen.findByText("Proposed Deck");
    for (const f of ["pptx", "docx", "pdf", "png"]) {
      const link = screen.getByRole("link", { name: new RegExp(f, "i") });
      expect(link).toHaveAttribute("href", `/api/rfps/r1/export?format=${f}`);
      expect(link).toHaveAttribute("download");
    }
    expect(api.exportUrl).toHaveBeenCalled();
    expect(screen.getByText(/PDF and PNG require LibreOffice/i)).toBeInTheDocument();
  });

  it("shows ApiError detail when finalize fails, and not success", async () => {
    const { onRfp } = setup({
      getTemplate: vi.fn(async () => approved),
      finalize: vi.fn(async () => {
        throw new ApiError(400, "Template is not approved");
      }),
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    expect(await screen.findByRole("alert")).toHaveTextContent("Template is not approved");
    expect(onRfp).not.toHaveBeenCalled();
    expect(finalizeBtn()).toBeEnabled();
  });

  it.each([
    ["network TypeError", () => new TypeError("Failed to fetch")],
    ["non-JSON SyntaxError", () => new SyntaxError("Unexpected token <")],
  ])("shows a generic message on %s during finalize", async (_n, make) => {
    const { onRfp } = setup({
      getTemplate: vi.fn(async () => approved),
      finalize: vi.fn(async () => {
        throw make();
      }),
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    expect(await screen.findByRole("alert")).toHaveTextContent(GENERIC);
    expect(onRfp).not.toHaveBeenCalled();
  });

  it("a finalize response that is not final is not treated as success", async () => {
    const { onRfp } = setup({
      getTemplate: vi.fn(async () => approved),
      finalize: vi.fn(async () => ({ ...rfp, status: "draft" as const })),
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    expect(await screen.findByRole("alert")).toHaveTextContent(/not confirm/i);
    expect(onRfp).not.toHaveBeenCalled();
  });

  it("shows approve errors (ApiError and generic)", async () => {
    const approveTemplate = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(404, "Unknown template"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));
    setup({ approveTemplate });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "Cy");
    await userEvent.click(screen.getByRole("button", { name: "Approve this template" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Unknown template");
    await userEvent.click(screen.getByRole("button", { name: "Approve this template" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(GENERIC));
  });

  it.each([
    ["ApiError", new ApiError(404, "Template not found"), "Template not found"],
    ["TypeError", new TypeError("Failed to fetch"), GENERIC],
    ["SyntaxError", new SyntaxError("bad json"), GENERIC],
  ])("getTemplate %s shows an error, blocks finalize and offers retry", async (_n, err, text) => {
    const getTemplate = vi.fn().mockRejectedValueOnce(err).mockResolvedValueOnce(approved);
    setup({ getTemplate });
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(finalizeBtn()).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Proposed Deck")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("an RFP without a template cannot be finalized", async () => {
    const { getTemplate } = setup({}, { ...rfp, template_id: null, template_version: null });
    expect(getTemplate).not.toHaveBeenCalled();
    expect(screen.getByText(/no template/i)).toBeInTheDocument();
    expect(finalizeBtn()).toBeDisabled();
  });
});

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}
const form = (label: string) => screen.getByLabelText(label).closest("form") as HTMLFormElement;
const rfp2: Rfp = { ...rfp, rfp_id: "r2", title: "Other" };
const library: Template = { ...aiDraft, source: "library", status: "approved", name: "Lib Deck" };

describe("FinalizePanel invisible names", () => {
  const blanks: [string, string][] = [
    ["zero width space", "\u200B\u200B"],
    ["BOM", "\uFEFF"],
    ["right-to-left override", "\u202E"],
    ["NUL", "\u0000"],
    ["NBSP", "\u00A0\u00A0"],
    ["tab only", "\t\t"],
    ["mixed invisible and spaces", " \u200B \u00A0\uFEFF\t\u202E "],
  ];

  it.each(blanks)("finalize treats %s as blank", async (_n, value) => {
    const { finalize } = setup({ getTemplate: vi.fn(async () => approved) });
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value } });
    expect(finalizeBtn()).toBeDisabled();
    fireEvent.submit(form("Your name"));
    expect(finalize).not.toHaveBeenCalled();
  });

  it.each(blanks)("approve treats %s as blank", async (_n, value) => {
    const { approveTemplate } = setup();
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name (approver)"), { target: { value } });
    expect(screen.getByRole("button", { name: "Approve this template" })).toBeDisabled();
    fireEvent.submit(form("Your name (approver)"));
    expect(approveTemplate).not.toHaveBeenCalled();
  });

  it("allows a real name with an internal zero-width character and sends it trimmed", async () => {
    const { finalize } = setup({ getTemplate: vi.fn(async () => approved) });
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: " A\u200Bda " } });
    expect(finalizeBtn()).toBeEnabled();
    await userEvent.click(finalizeBtn());
    expect(finalize).toHaveBeenCalledWith("r1", "A\u200Bda");
  });
});

describe("FinalizePanel in-flight guard bypassing the button", () => {
  it("two synchronous submits send one finalize request", async () => {
    const d = deferred<Rfp>();
    const finalize = vi.fn(() => d.promise);
    setup({ getTemplate: vi.fn(async () => approved), finalize });
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Eve" } });
    act(() => {
      fireEvent.submit(form("Your name"));
      fireEvent.submit(form("Your name"));
    });
    expect(finalize).toHaveBeenCalledTimes(1);
    await act(async () => d.resolve({ ...rfp, status: "final" }));
  });

  it("two synchronous submits send one approve request", async () => {
    const d = deferred<Template>();
    const approveTemplate = vi.fn(() => d.promise);
    setup({ approveTemplate });
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name (approver)"), { target: { value: "Cy" } });
    act(() => {
      fireEvent.submit(form("Your name (approver)"));
      fireEvent.submit(form("Your name (approver)"));
    });
    expect(approveTemplate).toHaveBeenCalledTimes(1);
    await act(async () => d.resolve(approved));
  });

  it("Enter in the name field finalizes once", async () => {
    const { finalize } = setup({ getTemplate: vi.fn(async () => approved) });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve{Enter}");
    expect(finalize).toHaveBeenCalledTimes(1);
    expect(finalize).toHaveBeenCalledWith("r1", "Eve");
  });
});

describe("FinalizePanel badge rules", () => {
  it("shows no AI badge for an approved library template", async () => {
    setup({ getTemplate: vi.fn(async () => library) });
    await screen.findByText("Lib Deck");
    expect(screen.queryByText(/AI-proposed/)).not.toBeInTheDocument();
  });
  it("shows no AI badge for a library draft", async () => {
    setup({ getTemplate: vi.fn(async () => ({ ...library, status: "draft" as const })) });
    await screen.findByText("Lib Deck");
    expect(screen.queryByText(/AI-proposed/)).not.toBeInTheDocument();
  });
  it("shows no AI badge for an approved ai template", async () => {
    setup({ getTemplate: vi.fn(async () => approved) });
    await screen.findByText("Proposed Deck");
    expect(screen.queryByText(/AI-proposed/)).not.toBeInTheDocument();
  });
  it("shows the badge for an ai draft", async () => {
    setup();
    await screen.findByText("Proposed Deck");
    expect(screen.getByText(/AI-proposed, draft until a person approves it/)).toBeInTheDocument();
  });
});

describe("FinalizePanel responses for another RFP or template", () => {
  it("ignores a finalize reply carrying a different rfp_id", async () => {
    const { onRfp } = setup({
      getTemplate: vi.fn(async () => approved),
      finalize: vi.fn(async () => ({ ...rfp, rfp_id: "other", status: "final" as const })),
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    expect(await screen.findByRole("alert")).toHaveTextContent(/not confirm/i);
    expect(onRfp).not.toHaveBeenCalled();
  });

  it("ignores a finalize reply that arrives after the rfp prop changed, and resets state", async () => {
    const d = deferred<Rfp>();
    const onRfp = vi.fn();
    const api = makeFakeApi({ getTemplate: vi.fn(async () => approved), finalize: vi.fn(() => d.promise) });
    const { rerender } = render(<FinalizePanel api={api} rfp={rfp} onRfp={onRfp} />);
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    rerender(<FinalizePanel api={api} rfp={rfp2} onRfp={onRfp} />);
    expect(screen.getByLabelText("Your name")).toHaveValue("");
    await act(async () => d.resolve({ ...rfp, status: "final" }));
    expect(onRfp).not.toHaveBeenCalled();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Zed" } });
    expect(finalizeBtn()).toBeEnabled();
  });

  it("ignores an approve reply for a different template", async () => {
    setup({ approveTemplate: vi.fn(async () => ({ ...approved, template_id: "zzz" })) });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "Cy");
    await userEvent.click(screen.getByRole("button", { name: "Approve this template" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not confirm/i);
    expect(screen.getByRole("button", { name: "Approve this template" })).toBeInTheDocument();
  });

  it("ignores an approve reply for a different version", async () => {
    setup({ approveTemplate: vi.fn(async () => ({ ...approved, version: 9 })) });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "Cy");
    await userEvent.click(screen.getByRole("button", { name: "Approve this template" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/not confirm/i);
  });

  it("ignores an approve reply that arrives after the rfp changed", async () => {
    const d = deferred<Template>();
    const api = makeFakeApi({ getTemplate: vi.fn(async () => aiDraft), approveTemplate: vi.fn(() => d.promise) });
    const { rerender } = render(<FinalizePanel api={api} rfp={rfp} onRfp={vi.fn()} />);
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name (approver)"), "Cy");
    await userEvent.click(screen.getByRole("button", { name: "Approve this template" }));
    rerender(<FinalizePanel api={api} rfp={rfp2} onRfp={vi.fn()} />);
    await act(async () => d.resolve(approved));
    expect(await screen.findByRole("button", { name: "Approve this template" })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Your name (approver)")).toHaveValue("");
  });

  it("drops a getTemplate result for a previous rfp", async () => {
    const d = deferred<Template>();
    const getTemplate = vi
      .fn()
      .mockImplementationOnce(() => d.promise)
      .mockImplementation(async () => ({ ...approved, name: "Second Deck" }));
    const api = makeFakeApi({ getTemplate });
    const { rerender } = render(<FinalizePanel api={api} rfp={rfp} onRfp={vi.fn()} />);
    rerender(<FinalizePanel api={api} rfp={rfp2} onRfp={vi.fn()} />);
    await screen.findByText("Second Deck");
    await act(async () => d.resolve({ ...aiDraft, name: "First Deck" }));
    expect(screen.queryByText("First Deck")).not.toBeInTheDocument();
    expect(screen.getByText("Second Deck")).toBeInTheDocument();
  });

  it("clears a previous error when the rfp changes", async () => {
    const api = makeFakeApi({
      getTemplate: vi.fn(async () => approved),
      finalize: vi.fn(async () => {
        throw new ApiError(400, "Nope");
      }),
    });
    const { rerender } = render(<FinalizePanel api={api} rfp={rfp} onRfp={vi.fn()} />);
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    await screen.findByRole("alert");
    rerender(<FinalizePanel api={api} rfp={rfp2} onRfp={vi.fn()} />);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("FinalizePanel hostile data", () => {
  it("renders HTML in names as text and survives very long names", async () => {
    const long = "L".repeat(5000);
    setup({ getTemplate: vi.fn(async () => ({ ...aiDraft, name: `<b>X</b><img src=x onerror=alert(1)>${long}` })) });
    const el = await screen.findByText(/<b>X<\/b>/);
    expect(el.textContent).toContain("<img src=x onerror=alert(1)>");
    expect(document.querySelector("b")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
  });

  it("does not crash when the template is missing fields", async () => {
    setup({ getTemplate: vi.fn(async () => ({ template_id: "t1", version: 2 }) as unknown as Template) });
    await waitFor(() => expect(screen.queryByText(/loading/i)).not.toBeInTheDocument());
    expect(finalizeBtn()).toBeDisabled();
  });

  it("does not crash when the rfp has missing fields and a null template", () => {
    const bare = { rfp_id: "r9", template_id: null } as unknown as Rfp;
    setup({}, bare);
    expect(finalizeBtn()).toBeDisabled();
  });
});

describe("FinalizePanel shared name rule and review status", () => {
  const approvedLib = { ...aiDraft, source: "library" as const, status: "approved" as const };

  it("re-exports the one shared isBlankName", () => {
    expect(panelIsBlankName).toBe(isBlankName);
  });

  it.each([
    ["U+3164", "\u3164"],
    ["U+2800", "\u2800"],
    ["U+115F", "\u115F"],
    ["U+1160", "\u1160"],
    ["U+FFA0", "\uFFA0"],
    ["U+034F", "\u034F"],
  ])("keeps finalize disabled for a name made only of %s", async (_label, ch) => {
    const { finalize } = setup({ getTemplate: vi.fn(async () => approvedLib) });
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: ch + ch } });
    expect(finalizeBtn()).toBeDisabled();
    fireEvent.submit(finalizeBtn().closest("form")!);
    expect(finalize).not.toHaveBeenCalled();
  });

  it.each([["U+3164", "\u3164"], ["U+FFA0", "\uFFA0"], ["U+2800", "\u2800"]])(
    "keeps approve disabled for an approver name made only of %s",
    async (_label, ch) => {
      const { approveTemplate } = setup();
      await screen.findByText("Proposed Deck");
      fireEvent.change(screen.getByLabelText("Your name (approver)"), { target: { value: ch } });
      expect(screen.getByRole("button", { name: "Approve this template" })).toBeDisabled();
      fireEvent.submit(screen.getByRole("button", { name: "Approve this template" }).closest("form")!);
      expect(approveTemplate).not.toHaveBeenCalled();
    },
  );

  it("accepts a real name with an internal zero-width character", async () => {
    setup({ getTemplate: vi.fn(async () => approvedLib) });
    await screen.findByText("Proposed Deck");
    fireEvent.change(screen.getByLabelText("Your name"), { target: { value: "Ja\u200Bne" } });
    expect(finalizeBtn()).toBeEnabled();
  });

  it("allows finalizing an RFP that is in review", async () => {
    const inReview: Rfp = { ...rfp, status: "in_review" };
    const { finalize, onRfp } = setup(
      {
        getTemplate: vi.fn(async () => approvedLib),
        finalize: vi.fn(async () => ({ ...inReview, status: "final" as const })),
      },
      inReview,
    );
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    expect(finalizeBtn()).toBeEnabled();
    expect(finalize).not.toHaveBeenCalled();
    await userEvent.click(finalizeBtn());
    await waitFor(() => expect(onRfp).toHaveBeenCalledWith(expect.objectContaining({ status: "final" })));
  });

  it("shows the server detail and a Reload this RFP button for a stale-copy error, refetching via getRfp", async () => {
    const getRfp = vi.fn(async () => ({ ...rfp, revision: 9 }));
    const { onRfp } = setup({
      getTemplate: vi.fn(async () => approvedLib),
      finalize: vi.fn().mockRejectedValue(new ApiError(409, "This RFP changed, reload it.")),
      getRfp,
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    expect(await screen.findByRole("alert")).toHaveTextContent("This RFP changed, reload it.");
    expect(getRfp).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Reload this RFP" }));
    expect(getRfp).toHaveBeenCalledWith("r1");
    await waitFor(() => expect(onRfp).toHaveBeenCalledWith(expect.objectContaining({ revision: 9 })));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("does not offer Reload for an ordinary error", async () => {
    setup({
      getTemplate: vi.fn(async () => approvedLib),
      finalize: vi.fn().mockRejectedValue(new ApiError(400, "name must not be blank")),
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    await screen.findByRole("alert");
    expect(screen.queryByRole("button", { name: "Reload this RFP" })).not.toBeInTheDocument();
  });

  it("treats HTTP 409 as a stale copy whatever the wording", async () => {
    const getRfp = vi.fn(async () => ({ ...rfp, revision: 3 }));
    const { onRfp } = setup({
      getTemplate: vi.fn(async () => approvedLib),
      finalize: vi.fn().mockRejectedValue(new ApiError(409, "Conflict: version mismatch")),
      getRfp,
    });
    await screen.findByText("Proposed Deck");
    await userEvent.type(screen.getByLabelText("Your name"), "Eve");
    await userEvent.click(finalizeBtn());
    expect(await screen.findByRole("alert")).toHaveTextContent("Conflict: version mismatch");
    await userEvent.click(screen.getByRole("button", { name: "Reload this RFP" }));
    await waitFor(() => expect(onRfp).toHaveBeenCalledWith(expect.objectContaining({ revision: 3 })));
  });
});
