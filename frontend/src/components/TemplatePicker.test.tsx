import { describe, expect, it, vi } from "vitest";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { TemplatePicker } from "./TemplatePicker";
import { makeFakeApi } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { RequirementsSummary, TemplateChoices } from "../api/types";

const summary: RequirementsSummary = { title: "t", use_case: "u", scope: ["a"], constraints: [], evaluation: [] };

const choices: TemplateChoices = {
  existing: [
    { template_id: "t-b", version: 2, name: "Beta Template", score: 1.0949, rfp_ids: ["rfp-1", "rfp-2"] },
    { template_id: "t-a", version: 1, name: "Alpha Template", score: 0, rfp_ids: [] },
  ],
  ai_proposed: {
    template_id: "ai-1",
    version: 1,
    name: "Proposed Deck",
    source: "ai",
    status: "draft",
    structure: { sections: [{ title: "Overview", prompt: "p1" }, { title: "Risks", prompt: "p2" }] },
    layout_file_ref: null,
  },
  upload_prompt: "Upload your own template file here",
};

function setup(result: Promise<TemplateChoices> | (() => Promise<TemplateChoices>) = Promise.resolve(choices)) {
  const suggestTemplates = vi.fn(typeof result === "function" ? result : () => result);
  const api = makeFakeApi({ suggestTemplates });
  const onChoose = vi.fn();
  const utils = render(<TemplatePicker api={api} summary={summary} onChoose={onChoose} />);
  return { suggestTemplates, onChoose, api, ...utils };
}

describe("TemplatePicker", () => {
  it("shows loading then keeps ranking order with name, version, score and rfp ids", async () => {
    const { suggestTemplates } = setup();
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    const radios = await screen.findAllByRole("radio");
    expect(suggestTemplates).toHaveBeenCalledWith(summary);
    const labels = radios.map((r) => r.closest(".card")?.textContent ?? "");
    expect(labels[0]).toContain("Beta Template");
    expect(labels[0]).toContain("Version 2");
    expect(labels[0]).toContain("Relevance: 1.09");
    expect(labels[0]).toContain("higher means more similar past RFPs");
    expect(labels[0]).not.toContain("%");
    expect(labels[1]).toContain("Relevance: 0.00");
    expect(labels[1]).not.toContain("%");
    expect(labels[0]).toContain("Similar past RFPs: 2");
    expect(labels[0]).not.toContain("rfp-1");
    expect(labels[0]).not.toContain("rfp-2");
    expect(labels[1]).toContain("Alpha Template");
    expect(labels[1]).toContain("Similar past RFPs: 0");
    expect(radios).toHaveLength(4); // two existing + AI + disabled upload
  });

  it("preselects nothing and does not call onChoose until the button is clicked", async () => {
    const { onChoose } = setup();
    const radios = await screen.findAllByRole("radio");
    radios.forEach((r) => expect(r).not.toBeChecked());
    const use = screen.getByRole("button", { name: "Use this template" });
    expect(use).toBeDisabled();
    await userEvent.click(radios[0]);
    expect(onChoose).not.toHaveBeenCalled();
    expect(use).toBeEnabled();
  });

  it("chooses an existing template", async () => {
    const { onChoose } = setup();
    await userEvent.click(await screen.findByRole("radio", { name: /Alpha Template/ }));
    await userEvent.click(screen.getByRole("button", { name: "Use this template" }));
    expect(onChoose).toHaveBeenCalledTimes(1);
    expect(onChoose).toHaveBeenCalledWith({ kind: "existing", template_id: "t-a", version: 1, name: "Alpha Template" });
  });

  it("shows the AI card with badge and section titles and chooses it", async () => {
    const { onChoose } = setup();
    const ai = await screen.findByRole("radio", { name: /Proposed Deck/ });
    const card = ai.closest(".card") as HTMLElement;
    expect(within(card).getByText("AI-proposed, draft until a person approves it")).toBeInTheDocument();
    expect(card).toHaveTextContent("Overview");
    expect(card).toHaveTextContent("Risks");
    await userEvent.click(ai);
    await userEvent.click(screen.getByRole("button", { name: "Use this template" }));
    expect(onChoose).toHaveBeenCalledWith({ kind: "ai", template: choices.ai_proposed });
  });

  it("renders the upload option disabled with the server prompt and a note", async () => {
    setup();
    await screen.findAllByRole("radio");
    expect(screen.getByText("Upload your own template file here")).toBeInTheDocument();
    expect(screen.getByText("Uploading a template is not supported yet")).toBeInTheDocument();
    const upload = screen.getByRole("radio", { name: /Upload your own template file here/ });
    expect(upload).toBeDisabled();
  });

  it("says there are no existing templates but still offers AI", async () => {
    setup(Promise.resolve({ ...choices, existing: [] }));
    expect(await screen.findByText(/no existing templates/i)).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /Proposed Deck/ })).toBeInTheDocument();
  });

  it("shows ApiError detail in an alert and retries", async () => {
    const fn = vi
      .fn<() => Promise<TemplateChoices>>()
      .mockRejectedValueOnce(new ApiError(500, "Index offline"))
      .mockResolvedValueOnce(choices);
    const { suggestTemplates } = setup(fn);
    expect(await screen.findByRole("alert")).toHaveTextContent("Index offline");
    await userEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findByRole("radio", { name: /Beta Template/ })).toBeInTheDocument();
    expect(suggestTemplates).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    ["TypeError", new TypeError("Failed to fetch")],
    ["SyntaxError", new SyntaxError("Unexpected token < in JSON")],
  ])("shows a generic message for a plain %s with retry", async (_n, err) => {
    setup(() => Promise.reject(err));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not reach the server. Check that the backend is running and try again.");
    expect(screen.getByRole("button", { name: /retry/i })).toBeInTheDocument();
  });

  it("does not refetch on re-render with the same props", async () => {
    const { suggestTemplates, rerender, api, onChoose } = setup();
    await screen.findAllByRole("radio");
    rerender(<TemplatePicker api={api} summary={summary} onChoose={onChoose} />);
    expect(suggestTemplates).toHaveBeenCalledTimes(1);
  });

  it("ignores a stale result when the summary changes", async () => {
    let resolveFirst!: (c: TemplateChoices) => void;
    const first = new Promise<TemplateChoices>((r) => (resolveFirst = r));
    const second: TemplateChoices = { ...choices, existing: [{ ...choices.existing[1], name: "Fresh One" }] };
    const suggestTemplates = vi.fn().mockReturnValueOnce(first).mockResolvedValueOnce(second);
    const api = makeFakeApi({ suggestTemplates });
    const onChoose = vi.fn();
    const { rerender } = render(<TemplatePicker api={api} summary={summary} onChoose={onChoose} />);
    rerender(<TemplatePicker api={api} summary={{ ...summary, title: "new" }} onChoose={onChoose} />);
    expect(await screen.findByRole("radio", { name: /Fresh One/ })).toBeInTheDocument();
    resolveFirst(choices);
    await Promise.resolve();
    expect(screen.queryByRole("radio", { name: /Beta Template/ })).not.toBeInTheDocument();
  });
});
