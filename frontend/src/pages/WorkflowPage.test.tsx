import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { WorkflowPage } from "./WorkflowPage";
import { makeFakeApi, makeRfp } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { Api, ChatEditResult, NormalizedDoc, Rfp, RequirementsSummary, Template, TemplateChoices } from "../api/types";

const GENERIC = "Could not reach the server. Check that the backend is running and try again.";

const doc: NormalizedDoc = { filename: "rfp.pdf", kind: "pdf", sections: [{ title: "a", text: "x", source_ref: "p1" }] };
const summary: RequirementsSummary = { title: "Portal", use_case: "Citizen portal", scope: ["Login"], constraints: [], evaluation: [] };
const aiTemplate: Template = {
  template_id: "ai-1",
  version: 1,
  name: "Proposed Deck",
  source: "ai",
  status: "draft",
  structure: { sections: [{ title: "Intro", prompt: "p" }] },
  layout_file_ref: null,
};
const choices = (): TemplateChoices => ({
  existing: [{ template_id: "lib-1", version: 3, name: "Library Deck", score: 0.9, rfp_ids: ["old1"] }],
  ai_proposed: { ...aiTemplate },
  upload_prompt: "Upload your own",
});
const draft = (over: Partial<Rfp> = {}): Rfp =>
  makeRfp({
    rfp_id: "r1",
    title: "Portal",
    template_id: "ai-1",
    template_version: 1,
    revision: 1,
    slides: [{ position: 1, title: "Intro", body: "Hello", notes: "from old1", edited: false }],
    ...over,
  });

beforeEach(() => {
  window.history.replaceState(null, "", "#");
});
afterEach(() => {
  window.history.replaceState(null, "", "#");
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

function makeApi(over: Partial<Api> = {}) {
  let created = 0;
  return makeFakeApi({
    uploadRequirements: vi.fn(async () => doc),
    summarize: vi.fn(async () => ({ ...summary })),
    suggestTemplates: vi.fn(async () => choices()),
    createDraft: vi.fn(async () => draft({ rfp_id: `r${++created}` })),
    getRfp: vi.fn(async (id: string) => draft({ rfp_id: id })),
    chat: vi.fn(
      async (): Promise<ChatEditResult> => ({
        slides: [{ position: 1, title: "Renamed", body: "Hello", notes: "from old1" }],
        reply: "Done",
        suggestions: [],
      }),
    ),
    getTemplate: vi.fn(async () => ({ ...aiTemplate })),
    approveTemplate: vi.fn(async () => ({ ...aiTemplate, status: "approved" as const })),
    finalize: vi.fn(async (id: string) => draft({ rfp_id: id, status: "final", revision: 9 })),
    submitForReview: vi.fn(async (id: string, by: string) => draft({ rfp_id: id, status: "in_review", submitted_by: by, revision: 5 })),
    returnToDraft: vi.fn(async (id: string) => draft({ rfp_id: id, status: "draft", revision: 6 })),
    updateSlide: vi.fn(async (id: string) =>
      draft({ rfp_id: id, revision: 4, slides: [{ position: 1, title: "Edited title", body: "Hello", notes: "from old1", edited: true }] }),
    ),
    getCitations: vi.fn(async () => ({ total_matches: 0, slides: [] })),
    ...over,
  });
}

function setup(over: Partial<Api> = {}, rfpId?: string) {
  const api = makeApi(over);
  const user = userEvent.setup({ applyAccept: false });
  const utils = render(<WorkflowPage api={api} rfpId={rfpId} />);
  return { api, user, ...utils };
}

type U = ReturnType<typeof userEvent.setup>;
async function toTemplates(user: U) {
  await user.upload(screen.getByLabelText(/requirements document/i), new File(["x"], "rfp.pdf"));
  await user.click(await screen.findByRole("button", { name: "Use this summary" }));
  await user.click(await screen.findByRole("button", { name: /Continue to select a template/i }));
}
async function chooseAi(user: U) {
  await user.click(await screen.findByLabelText(/Proposed Deck/));
  await user.click(screen.getByRole("button", { name: "Use this template" }));
}
async function startDraft(user: U, name = "Ann") {
  await user.type(await screen.findByLabelText("Your name (draft author)"), name);
  await user.click(screen.getByRole("button", { name: "Start draft" }));
}
async function toWorkspace(user: U) {
  await toTemplates(user);
  await chooseAi(user);
  await startDraft(user);
  await screen.findByRole("heading", { name: /Draft & Refine Slides/ });
}

const steps = () => within(screen.getByRole("navigation", { name: /RFP steps/i }));
const currentStep = () => steps().getByText(/\(current step\)/).closest("li")!;
const header = () => within(screen.getByRole("banner"));

describe("WorkflowPage (new RFP)", () => {
  it("submits only the author's edited approach after reviewing a suggestion", async () => {
    const { user, api } = setup({ suggestApproach: vi.fn(async () => ({
      steps: ["Start with discovery"], source: "model-generated", related_rfp_ids: [],
    })) });
    await user.upload(screen.getByLabelText(/requirements document/i), new File(["x"], "rfp.pdf"));
    await user.click(await screen.findByRole("button", { name: "Use this summary" }));
    await user.click(await screen.findByRole("button", { name: "Suggest an approach" }));
    const editor = screen.getByLabelText("Your approach (optional)");
    expect(editor).toHaveValue("");
    await user.click(await screen.findByRole("button", { name: "Use suggested approach" }));
    expect(editor).toHaveValue("Start with discovery");
    await user.clear(editor);
    await user.type(editor, "Pilot first");
    await user.click(screen.getByRole("button", { name: /Continue to select a template/i }));
    await chooseAi(user);
    await startDraft(user);
    expect(api.createDraft).toHaveBeenCalledWith(expect.objectContaining({ approach: "Pilot first" }));
  });
  it("starts at step 1, shows no draft actions and calls nothing", () => {
    const { api } = setup();
    expect(currentStep()).toHaveTextContent("Upload requirements");
    expect(steps().getAllByRole("listitem")).toHaveLength(5);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(/new rfp/i);
    expect(header().queryByText("All changes saved")).not.toBeInTheDocument();
    expect(header().queryByRole("button", { name: /send for review/i })).not.toBeInTheDocument();
    expect(header().queryByRole("button", { name: /final approval/i })).not.toBeInTheDocument();
    for (const name of ["uploadRequirements", "summarize", "suggestTemplates", "createDraft", "getRfp", "chat", "finalize", "submitForReview"] as const) {
      expect(api[name]).not.toHaveBeenCalled();
    }
    expect(document.title).toMatch(/Upload requirements/);
  });

  it("goes upload -> review summary -> template without sending anything unasked", async () => {
    const { api, user } = setup();
    await user.upload(screen.getByLabelText(/requirements document/i), new File(["x"], "rfp.pdf"));
    await user.click(await screen.findByRole("button", { name: "Use this summary" }));
    expect(currentStep()).toHaveTextContent("Review summary");
    expect(screen.getByText("Citizen portal")).toBeInTheDocument();
    expect(api.suggestTemplates).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: /Continue to select a template/i }));
    expect(currentStep()).toHaveTextContent("Select template");
    await screen.findByText("Library Deck");
    expect(screen.getByLabelText(/Proposed Deck/)).not.toBeChecked();
    expect(screen.getByLabelText(/Library Deck/)).not.toBeChecked();
    expect(api.createDraft).not.toHaveBeenCalled();
    await chooseAi(user);
    await screen.findByRole("button", { name: "Start draft" });
    expect(api.createDraft).not.toHaveBeenCalled();
    expect(api.suggestTemplates).toHaveBeenCalledTimes(1);
  });

  it("requires a name with the shared blank rule before starting the draft", async () => {
    const { api, user } = setup();
    await toTemplates(user);
    await chooseAi(user);
    const input = await screen.findByLabelText("Your name (draft author)");
    for (const blank of ["   ", "​​", "ㅤ", "⠀", "ﾠ"]) {
      fireEvent.change(input, { target: { value: blank } });
      await user.click(screen.getByRole("button", { name: "Start draft" }));
      expect(screen.getByRole("alert")).toHaveTextContent(/name/i);
    }
    expect(api.createDraft).not.toHaveBeenCalled();
  });

  it("creates exactly one draft on a double form submit", async () => {
    const d = deferred<Rfp>();
    const { api, user } = setup({ createDraft: vi.fn(() => d.promise) });
    await toTemplates(user);
    await chooseAi(user);
    await user.type(await screen.findByLabelText("Your name (draft author)"), "  Ann ");
    const form = screen.getByRole("button", { name: "Start draft" }).closest("form")!;
    fireEvent.submit(form);
    fireEvent.submit(form);
    fireEvent.submit(form);
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    expect(api.createDraft).toHaveBeenCalledWith(expect.objectContaining({ created_by: "Ann", template_id: "ai-1", ai_proposal: expect.objectContaining({ template_id: "ai-1" }) }));
    await act(async () => {
      d.resolve(draft());
    });
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
    expect(api.createDraft).toHaveBeenCalledTimes(1);
  });

  it("shows server and network errors, keeps the typed name and allows a retry", async () => {
    const createDraft = vi
      .fn<Api["createDraft"]>()
      .mockRejectedValueOnce(new ApiError(400, "created_by must not be blank"))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce(draft());
    const { user } = setup({ createDraft });
    await toTemplates(user);
    await chooseAi(user);
    await startDraft(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("created_by must not be blank");
    expect(screen.getByLabelText("Your name (draft author)")).toHaveValue("Ann");
    await user.click(screen.getByRole("button", { name: "Start draft" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(GENERIC));
    await user.click(screen.getByRole("button", { name: "Start draft" }));
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
  });

  it("treats a draft reply without slides as an error", async () => {
    const bad = { ...draft(), slides: undefined } as unknown as Rfp;
    const { user } = setup({ createDraft: vi.fn(async () => bad) });
    await toTemplates(user);
    await chooseAi(user);
    await startDraft(user);
    expect(await screen.findByRole("alert")).toHaveTextContent(/unexpected|slides/i);
  });

  it("opens step 4 with the workspace, citations, review bar and saved-status text only now", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    expect(currentStep()).toHaveTextContent("Draft & refine");
    expect(header().queryByText("All changes saved")).toBeNull();
    expect(header().queryByRole("button", { name: /^save/i })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Source citations" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Review" })).toBeInTheDocument();
    await waitFor(() => expect(api.getCitations).toHaveBeenCalledWith("r1"));
    expect(header().getByText("Draft")).toBeInTheDocument();
    expect(api.submitForReview).not.toHaveBeenCalled();
    expect(api.finalize).not.toHaveBeenCalled();
  });

  it("refreshes the RFP from the server after a chat reply and refetches citations", async () => {
    const getRfp = vi.fn(async (id: string) =>
      draft({ rfp_id: id, revision: 3, slides: [{ position: 1, title: "Renamed by server", body: "Hello", notes: "from old1" }] }),
    );
    const { api, user } = setup({ getRfp });
    await toWorkspace(user);
    const before = vi.mocked(api.getCitations).mock.calls.length;
    await user.type(screen.getByLabelText("Ask for a change"), "rename slide 1");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(api.chat).toHaveBeenCalledWith("r1", "rename slide 1");
    await waitFor(() => expect(getRfp).toHaveBeenCalledWith("r1"));
    expect(await screen.findByDisplayValue("Renamed by server")).toBeInTheDocument();
    await waitFor(() => expect(vi.mocked(api.getCitations).mock.calls.length).toBeGreaterThan(before));
  });

  it("does not let an older refresh reply overwrite a newer state", async () => {
    const getRfp = vi.fn(async (id: string) =>
      draft({ rfp_id: id, revision: 0, slides: [{ position: 1, title: "OLD from refresh", body: "Hello", notes: "" }] }),
    );
    const { user } = setup({ getRfp });
    await toWorkspace(user);
    await user.type(screen.getByLabelText("Ask for a change"), "rename slide 1");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(getRfp).toHaveBeenCalled());
    await screen.findByText("Done");
    expect(screen.queryByDisplayValue("OLD from refresh")).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("Renamed")).toBeInTheDocument();
  });

  it("applies only the latest of two overlapping refreshes even if the older reply arrives last", async () => {
    const d1 = deferred<Rfp>();
    const d2 = deferred<Rfp>();
    const getRfp = vi.fn<Api["getRfp"]>().mockReturnValueOnce(d1.promise).mockReturnValueOnce(d2.promise);
    const { user } = setup({ getRfp });
    await toWorkspace(user);
    for (const msg of ["first change", "second change"]) {
      await user.type(screen.getByLabelText("Ask for a change"), msg);
      await user.click(screen.getByRole("button", { name: "Send" }));
      await waitFor(() => expect(screen.getByRole("button", { name: "Send" })).toBeEnabled());
    }
    await waitFor(() => expect(getRfp).toHaveBeenCalledTimes(2));
    const slide = (title: string) => [{ position: 1, title, body: "Hello", notes: "" }];
    await act(async () => {
      d2.resolve(draft({ revision: 3, slides: slide("Second wins") }));
    });
    expect(await screen.findByDisplayValue("Second wins")).toBeInTheDocument();
    await act(async () => {
      d1.resolve(draft({ revision: 3, slides: slide("First loses") }));
    });
    expect(screen.queryByDisplayValue("First loses")).not.toBeInTheDocument();
    expect(screen.getByDisplayValue("Second wins")).toBeInTheDocument();
  });

  it("drops a refresh reply that arrives after unmount without errors", async () => {
    const d = deferred<Rfp>();
    const getRfp = vi.fn(() => d.promise);
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { user, unmount } = setup({ getRfp });
    await toWorkspace(user);
    await user.type(screen.getByLabelText("Ask for a change"), "rename slide 1");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(getRfp).toHaveBeenCalled());
    unmount();
    await act(async () => {
      d.resolve(draft({ revision: 50 }));
    });
    expect(spy).not.toHaveBeenCalled();
    spy.mockRestore();
  });

  it("shows the server detail and a Reload this RFP button when the refresh says the RFP changed", async () => {
    const getRfp = vi
      .fn<Api["getRfp"]>()
      .mockRejectedValueOnce(new ApiError(409, "This RFP changed, reload it."))
      .mockResolvedValueOnce(draft({ revision: 8, slides: [{ position: 1, title: "Fresh", body: "b", notes: "" }] }));
    const { user } = setup({ getRfp });
    await toWorkspace(user);
    await user.type(screen.getByLabelText("Ask for a change"), "rename slide 1");
    await user.click(screen.getByRole("button", { name: "Send" }));
    const alert = await screen.findByText("This RFP changed, reload it.");
    expect(alert.closest("[role=alert]")).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "Reload this RFP" }));
    expect(getRfp).toHaveBeenCalledTimes(2);
    expect(await screen.findByDisplayValue("Fresh")).toBeInTheDocument();
    expect(screen.queryByText("This RFP changed, reload it.")).not.toBeInTheDocument();
  });

  it("saves a direct slide edit through updateSlide and applies the reply", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    const title = screen.getByLabelText("Slide title");
    await user.clear(title);
    await user.type(title, "Edited title");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateSlide).toHaveBeenCalledWith("r1", 1, expect.objectContaining({ title: "Edited title" })));
    await waitFor(() => expect(screen.getByLabelText("Slide title")).toHaveValue("Edited title"));
    await waitFor(() => expect(vi.mocked(api.getCitations).mock.calls.length).toBeGreaterThan(1));
  });

  it("sends for review from the header button with its own name, then returns to draft with another", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    await user.click(header().getByRole("button", { name: "Send for review" }));
    expect(api.submitForReview).not.toHaveBeenCalled();
    const nameField = screen.getByLabelText("Your name (sending for review)");
    expect(nameField).toHaveFocus();
    await user.type(nameField, "Ann");
    await user.click(within(screen.getByRole("region", { name: "Review" })).getByRole("button", { name: "Send for review" }));
    expect(api.submitForReview).toHaveBeenCalledWith("r1", "Ann");
    await waitFor(() => expect(header().getByText("In review")).toBeInTheDocument());
    expect(screen.getByLabelText("Your name (returning to draft)")).toHaveValue("");
    await user.type(screen.getByLabelText("Your name (returning to draft)"), "Bea");
    await user.click(within(screen.getByRole("region", { name: "Review" })).getByRole("button", { name: "Return to draft" }));
    expect(api.returnToDraft).toHaveBeenCalledWith("r1", "Bea");
    await waitFor(() => expect(header().getByText("Draft")).toBeInTheDocument());
  });

  it("Final approval only navigates to step 5 and never finalizes; finalize needs its own typed name and click", async () => {
    const { api, user } = setup({ getTemplate: vi.fn(async () => ({ ...aiTemplate, status: "approved" as const })) });
    await toWorkspace(user);
    await user.click(header().getByRole("button", { name: "Final approval" }));
    expect(currentStep()).toHaveTextContent("Approve & export");
    expect(api.finalize).not.toHaveBeenCalled();
    expect(api.approveTemplate).not.toHaveBeenCalled();
    await screen.findByText(/Version 1, status: approved/);
    const finalizeBtn = screen.getByRole("button", { name: "Finalize RFP" });
    expect(finalizeBtn).toBeDisabled();
    await user.type(screen.getByLabelText("Your name"), "Boss");
    await user.click(finalizeBtn);
    expect(api.finalize).toHaveBeenCalledWith("r1", "Boss");
    await waitFor(() => expect(header().getByText("Approved")).toBeInTheDocument());
    // final: the draft is read-only and chat disabled
    await user.click(screen.getByRole("button", { name: "Response deck" }));
    expect(screen.queryByLabelText("Ask for a change")).toBeNull();
  });

  it("ignores a finalize reply that is older than the state already shown", async () => {
    const { user } = setup({
      getTemplate: vi.fn(async () => ({ ...aiTemplate, status: "approved" as const })),
      finalize: vi.fn(async (id: string) => draft({ rfp_id: id, status: "final", revision: 0 })),
    });
    await toWorkspace(user);
    await user.click(header().getByRole("button", { name: "Final approval" }));
    await screen.findByText(/Version 1, status: approved/);
    await user.type(screen.getByLabelText("Your name"), "Boss");
    await user.click(screen.getByRole("button", { name: "Finalize RFP" }));
    await act(async () => {});
    expect(header().queryByText("Approved")).not.toBeInTheDocument();
    expect(header().getByText("Draft")).toBeInTheDocument();
  });

  it("offers export links from api.exportUrl with the LibreOffice note in a menu", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    const menu = header().getByRole("button", { name: /export/i });
    expect(menu).toHaveAttribute("aria-expanded", "false");
    await user.click(menu);
    expect(menu).toHaveAttribute("aria-expanded", "true");
    for (const fmt of ["pptx", "docx", "pdf", "png"] as const) {
      expect(api.exportUrl).toHaveBeenCalledWith("r1", fmt);
      expect(header().getByRole("link", { name: new RegExp(`export ${fmt}`, "i") })).toHaveAttribute(
        "href",
        `/api/rfps/r1/export?format=${fmt}`,
      );
    }
    expect(header().getByText(/LibreOffice/)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(menu).toHaveAttribute("aria-expanded", "false");
    expect(header().queryByRole("link", { name: /export pptx/i })).not.toBeInTheDocument();
  });

  it("moves focus to the step heading and updates the document title when the step changes", async () => {
    const { user } = setup();
    await toTemplates(user);
    expect(screen.getByRole("heading", { name: /Select template/, level: 2 })).toHaveFocus();
    expect(document.title).toMatch(/Select template/);
    await chooseAi(user);
    await startDraft(user);
    await screen.findByRole("heading", { name: /Draft & Refine Slides/ });
    expect(document.title).toMatch(/Draft & refine/);
    expect(document.title).toMatch(/Portal/);
    await user.click(steps().getByRole("button", { name: /Select template/ }));
    expect(screen.getByRole("heading", { name: /Select template/, level: 2 })).toHaveFocus();
  });

  it("keeps the draft when going back; a different template needs confirmation and makes a NEW draft", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    await user.click(steps().getByRole("button", { name: /Select template/ }));
    await user.click(screen.getByLabelText(/Library Deck/));
    await user.click(screen.getByRole("button", { name: "Use this template" }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toHaveTextContent(/new draft/i);
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await user.click(within(dialog).getByRole("button", { name: /keep/i }));
    await user.click(steps().getByRole("button", { name: /Draft & refine/ }));
    expect(screen.getByDisplayValue("Intro")).toBeInTheDocument();
    await user.click(steps().getByRole("button", { name: /Select template/ }));
    await user.click(screen.getByRole("button", { name: "Use this template" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: /new draft/i }));
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await startDraft(user, "Bea");
    await waitFor(() => expect(api.createDraft).toHaveBeenCalledTimes(2));
    expect(api.createDraft).toHaveBeenLastCalledWith({ summary, template_id: "lib-1", version: 3, created_by: "Bea" });
    await waitFor(() => expect(api.getCitations).toHaveBeenCalledWith("r2"));
  });

  it("does not store the name anywhere", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const { user } = setup();
    await toTemplates(user);
    await chooseAi(user);
    await startDraft(user, "Secret Sam");
    await screen.findByRole("heading", { name: /Draft & Refine Slides/ });
    expect(setItem).not.toHaveBeenCalled();
    expect(document.cookie).not.toContain("Secret");
    setItem.mockRestore();
  });

  it("shows a readable alert with Start over when a step crashes", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { user } = setup({ suggestTemplates: vi.fn(async () => ({}) as unknown as TemplateChoices) });
    await user.upload(screen.getByLabelText(/requirements document/i), new File(["x"], "rfp.pdf"));
    await user.click(await screen.findByRole("button", { name: "Use this summary" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong showing this step");
    await user.click(screen.getByRole("button", { name: "Start over" }));
    expect(screen.getByLabelText(/requirements document/i)).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
    spy.mockRestore();
  });

  it("survives sloppy slides in the draft reply without crashing", async () => {
    const sloppy = { ...draft(), slides: [null, { position: 2 }] } as unknown as Rfp;
    const { user } = setup({ createDraft: vi.fn(async () => sloppy) });
    await toTemplates(user);
    await chooseAi(user);
    await startDraft(user);
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
  });
});

describe("WorkflowPage (deep link)", () => {
  it("shows a loading state, then opens a draft at step 4", async () => {
    const d = deferred<Rfp>();
    const { api } = setup({ getRfp: vi.fn(() => d.promise) }, "r7");
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    expect(api.getRfp).toHaveBeenCalledWith("r7");
    await act(async () => {
      d.resolve(draft({ rfp_id: "r7", title: "Seven" }));
    });
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Seven");
    expect(currentStep()).toHaveTextContent("Draft & refine");
    expect(header().queryByText("All changes saved")).toBeNull();
    expect(steps().queryByRole("button", { name: /Upload requirements/ })).not.toBeInTheDocument();
    expect(api.createDraft).not.toHaveBeenCalled();
  });

  it.each([["in_review"], ["final"]] as const)("opens an RFP that is %s at step 5", async (status) => {
    setup({ getRfp: vi.fn(async (id: string) => draft({ rfp_id: id, status })) }, "r7");
    await screen.findByRole("heading", { name: status === "final" ? "Approval record" : "Finalize" });
    if (status === "final") expect(screen.getByRole("button", { name: "Approval & downloads" })).toHaveAttribute("aria-current", "page");
    else expect(currentStep()).toHaveTextContent("Approve & export");
  });

  it("shows a not-found state for 404", async () => {
    setup({ getRfp: vi.fn().mockRejectedValue(new ApiError(404, "RFP not found")) }, "nope");
    expect(await screen.findByRole("alert")).toHaveTextContent(/not found/i);
    expect(screen.getByRole("link", { name: /back to the rfp list/i })).toHaveAttribute("href", "#/rfps");
  });

  it("shows server or network errors with a Retry that refetches", async () => {
    const getRfp = vi
      .fn<Api["getRfp"]>()
      .mockRejectedValueOnce(new ApiError(500, "boom"))
      .mockRejectedValueOnce(new TypeError("x"))
      .mockResolvedValueOnce(draft({ rfp_id: "r7" }));
    const { user } = setup({ getRfp }, "r7");
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(GENERIC));
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
  });

  it("treats a reply for another rfp_id or without slides as an error", async () => {
    setup({ getRfp: vi.fn(async () => draft({ rfp_id: "someone-else" })) }, "r7");
    expect(await screen.findByRole("alert")).toHaveTextContent(/unexpected/i);
  });

  it("resets all per-RFP state when the rfpId changes and ignores the old RFP's late reply", async () => {
    const first = deferred<Rfp>();
    const getRfp = vi.fn((id: string) => (id === "a" ? first.promise : Promise.resolve(draft({ rfp_id: id, title: "Bravo" }))));
    const api = makeApi({ getRfp });
    const { rerender } = render(<WorkflowPage api={api} rfpId="a" />);
    rerender(<WorkflowPage api={api} rfpId="b" />);
    expect(await screen.findByRole("heading", { level: 1, name: "Bravo" })).toBeInTheDocument();
    await act(async () => {
      first.resolve(draft({ rfp_id: "a", title: "Alpha" }));
    });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Bravo");
    expect(screen.queryByText("Alpha")).not.toBeInTheDocument();
  });

  it("clears typed names and unsaved state when switching to another RFP", async () => {
    const api = makeApi();
    const user = userEvent.setup({ applyAccept: false });
    const { rerender } = render(<WorkflowPage api={api} rfpId="a" />);
    await screen.findByLabelText("Your name (sending for review)");
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    rerender(<WorkflowPage api={api} rfpId="b" />);
    await screen.findByRole("heading", { name: /Draft & Refine Slides/ });
    await waitFor(() => expect(screen.getByLabelText("Your name (sending for review)")).toHaveValue(""));
    expect(api.getRfp).toHaveBeenCalledWith("b");
  });

  it("does not re-fetch on a rerender with the same rfpId", async () => {
    const api = makeApi();
    const { rerender } = render(<WorkflowPage api={api} rfpId="a" />);
    await screen.findByRole("heading", { name: /Draft & Refine Slides/ });
    rerender(<WorkflowPage api={api} rfpId="a" />);
    rerender(<WorkflowPage api={api} rfpId="a" />);
    expect(api.getRfp).toHaveBeenCalledTimes(1);
  });

  it("lets keyboard users move between completed steps with Tab and Enter", async () => {
    const { user } = setup();
    await toWorkspace(user);
    const back = steps().getByRole("button", { name: /Select template/ });
    back.focus();
    await user.keyboard("{Enter}");
    expect(currentStep()).toHaveTextContent("Select template");
  });
});

const panes = () => Array.from(document.querySelectorAll<HTMLElement>("[data-pane]"));
const visiblePanes = () => panes().filter((p) => getComputedStyle(p).display !== "none").map((p) => p.dataset.pane);
const clickStep = (user: U, name: RegExp) => user.click(steps().getByRole("button", { name }));

describe("WorkflowPage review fixes", () => {
  it("hides every inactive pane with an inline display:none (class display rules beat [hidden]) and shows only the current step", async () => {
    const { user } = setup();
    await toWorkspace(user);
    expect(visiblePanes()).toEqual(["draft"]);
    for (const p of panes()) {
      if (p.dataset.pane !== "draft") {
        expect(p.style.display).toBe("none"); // inline: jsdom would hide [hidden] by itself, a real browser would not
        expect(p).toHaveStyle({ display: "none" });
        expect(p).toHaveAttribute("hidden");
        expect(p).toHaveAttribute("aria-hidden", "true");
      }
    }
    await clickStep(user, /Upload requirements/);
    expect(visiblePanes()).toEqual(["upload"]);
    await clickStep(user, /Review summary/);
    expect(visiblePanes()).toEqual([]);
    await clickStep(user, /Select template/);
    expect(visiblePanes()).toEqual(["template"]);
    await clickStep(user, /Draft & refine/);
    expect(visiblePanes()).toEqual(["draft"]);
    await clickStep(user, /Approve & export/);
    expect(visiblePanes()).toEqual([]);
  });

  async function editSummaryAndPickSameTemplate(user: U, title: string | null) {
    await clickStep(user, /Upload requirements/);
    if (title !== null) fireEvent.change(screen.getByLabelText("Title"), { target: { value: title } });
    await user.click(screen.getByRole("button", { name: "Use this summary" }));
    await user.click(await screen.findByRole("button", { name: /Continue to select a template/i }));
    await chooseAi(user);
  }

  it("asks before reusing a draft when the summary changed and the SAME template is picked; Keep leaves everything as it was", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    await editSummaryAndPickSameTemplate(user, "Portal v2");
    expect(screen.getByText(/Your summary changed since this draft was created/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Your name (draft author)")).not.toBeInTheDocument();
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Keep the existing draft" }));
    expect(screen.queryByText(/Your summary changed/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Your name (draft author)")).not.toBeInTheDocument();
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await clickStep(user, /Draft & refine/);
    expect(screen.getByDisplayValue("Intro")).toBeInTheDocument();
  });

  it("Create a new draft from the new summary goes through the named Start draft form and only a click creates it", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    await editSummaryAndPickSameTemplate(user, "Portal v2");
    await user.click(screen.getByRole("button", { name: "Create a new draft from the new summary" }));
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await startDraft(user, "Bea");
    await waitFor(() => expect(api.createDraft).toHaveBeenCalledTimes(2));
    expect(api.createDraft).toHaveBeenLastCalledWith(
      expect.objectContaining({ created_by: "Bea", template_id: "ai-1", summary: expect.objectContaining({ title: "Portal v2" }) }),
    );
  });

  it("an unchanged summary still reuses the draft without asking", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    await editSummaryAndPickSameTemplate(user, null);
    expect(screen.queryByText(/Your summary changed/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Your name (draft author)")).not.toBeInTheDocument();
    expect(api.createDraft).toHaveBeenCalledTimes(1);
  });

  it("blocks a second createDraft when another template is picked while the first request is pending", async () => {
    const d = deferred<Rfp>();
    const { api, user } = setup({ createDraft: vi.fn(() => d.promise) });
    await toTemplates(user);
    await chooseAi(user);
    await startDraft(user);
    expect(await screen.findByText(/Creating your draft/)).toBeInTheDocument();
    await user.click(screen.getByLabelText(/Library Deck/));
    await user.click(screen.getByRole("button", { name: "Use this template" }));
    expect(screen.getByText(/being created/i)).toBeInTheDocument();
    const start = screen.getAllByRole("button", { name: "Start draft" });
    expect(start).toHaveLength(1);
    for (const b of start) fireEvent.submit(b.closest("form")!);
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await act(async () => {
      d.resolve(draft());
    });
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    expect(api.createDraft).toHaveBeenCalledWith(expect.objectContaining({ template_id: "ai-1" }));
  });

  it("creates one draft on a double click and when a completed step is clicked mid-request", async () => {
    const d = deferred<Rfp>();
    const { api, user } = setup({ createDraft: vi.fn(() => d.promise) });
    await toTemplates(user);
    await chooseAi(user);
    await user.type(await screen.findByLabelText("Your name (draft author)"), "Ann");
    await user.dblClick(screen.getByRole("button", { name: "Start draft" }));
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await clickStep(user, /Review summary/);
    await clickStep(user, /Select template/);
    expect(screen.getByText(/Creating your draft/)).toBeInTheDocument();
    for (const f of document.querySelectorAll("form")) if (f.querySelector("#draft-name")) fireEvent.submit(f);
    expect(api.createDraft).toHaveBeenCalledTimes(1);
    await act(async () => {
      d.resolve(draft());
    });
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
    expect(currentStep()).toHaveTextContent("Draft & refine");
    expect(api.createDraft).toHaveBeenCalledTimes(1);
  });

  it("puts the new RFP in the URL without remounting or losing state", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    expect(window.location.hash).toBe("#/rfp/r1");
    expect(api.getRfp).not.toHaveBeenCalled();
    // the summary (state that only exists in memory) is still there: no remount happened
    await clickStep(user, /Review summary/);
    expect(screen.getByText("Citizen portal")).toBeInTheDocument();
    expect(api.suggestTemplates).toHaveBeenCalledTimes(1);
  });

  it("does not touch the URL when the create reply arrives after unmount", async () => {
    const d = deferred<Rfp>();
    const { api, user, unmount } = setup({ createDraft: vi.fn(() => d.promise) });
    await toTemplates(user);
    await chooseAi(user);
    await startDraft(user);
    await waitFor(() => expect(api.createDraft).toHaveBeenCalled());
    unmount();
    await act(async () => {
      d.resolve(draft());
    });
    expect(window.location.hash).not.toBe("#/rfp/r1");
  });

  it("shows the older-reply notice with Reload when a finalize reply is older than what is shown", async () => {
    const getRfp = vi.fn(async (id: string) => draft({ rfp_id: id, revision: 2 }));
    const { user } = setup({
      getRfp,
      getTemplate: vi.fn(async () => ({ ...aiTemplate, status: "approved" as const })),
      finalize: vi.fn(async (id: string) => draft({ rfp_id: id, status: "final", revision: 0 })),
    });
    await toWorkspace(user);
    await user.click(header().getByRole("button", { name: "Final approval" }));
    await screen.findByText(/Version 1, status: approved/);
    await user.type(screen.getByLabelText("Your name"), "Boss");
    await user.click(screen.getByRole("button", { name: "Finalize RFP" }));
    const notice = await screen.findByText(/older than what is shown/i);
    expect(within(notice.closest("[role=alert]") as HTMLElement).getByRole("button", { name: "Reload this RFP" })).toBeInTheDocument();
  });

  it("shows Reload for a 409 refresh error whatever its wording", async () => {
    const getRfp = vi
      .fn<Api["getRfp"]>()
      .mockRejectedValueOnce(new ApiError(409, "Conflict: version mismatch"))
      .mockResolvedValueOnce(draft({ revision: 8 }));
    const { user } = setup({ getRfp });
    await toWorkspace(user);
    await user.type(screen.getByLabelText("Ask for a change"), "x");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("Conflict: version mismatch");
    await user.click(screen.getByRole("button", { name: "Reload this RFP" }));
    await waitFor(() => expect(screen.queryByText("Conflict: version mismatch")).not.toBeInTheDocument());
    expect(getRfp).toHaveBeenCalledTimes(2);
  });

  it("a second draft with another rfp_id inside the same page resets the per-RFP components", async () => {
    const { api, user } = setup();
    await toWorkspace(user);
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.type(screen.getByLabelText("Ask for a change"), "half typed");
    await clickStep(user, /Select template/);
    await user.click(screen.getByLabelText(/Library Deck/));
    await user.click(screen.getByRole("button", { name: "Use this template" }));
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: /new draft/i }));
    await startDraft(user, "Bea");
    await waitFor(() => expect(api.createDraft).toHaveBeenCalledTimes(2));
    await screen.findByRole("heading", { name: /Draft & Refine Slides/ });
    expect(screen.getByLabelText("Your name (sending for review)")).toHaveValue("");
    expect(screen.getByLabelText("Ask for a change")).toHaveValue("");
    await waitFor(() => expect(api.getCitations).toHaveBeenCalledWith("r2"));
    expect(window.location.hash).toBe("#/rfp/r2");
    await user.click(header().getByRole("button", { name: "Final approval" }));
    await user.type(await screen.findByLabelText("Your name"), "Zed");
    await clickStep(user, /Select template/);
    await user.click(screen.getByLabelText(/Library Deck/));
    expect(window.location.hash).toBe("#/rfp/r2");
  });
});
