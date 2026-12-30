import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/types";
import type { Template } from "../api/types";
import { makeFakeApi } from "../test/fakeApi";
import { TemplateLibrary } from "./TemplateLibrary";

const GENERIC = "Could not reach the server. Check that the backend is running and try again.";
const AI_TEXT = "AI-proposed, draft until a person approves it";

function makeTemplate(overrides: Partial<Template> = {}): Template {
  return {
    template_id: "t-1",
    version: 1,
    name: "Enterprise RFP",
    source: "library",
    status: "approved",
    structure: { sections: [{ title: "Intro", prompt: "p" }, { title: "Approach", prompt: "q" }] },
    layout_file_ref: null,
    ...overrides,
  };
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((res) => {
    resolve = res;
  });
  return { promise, resolve };
}

describe("TemplateLibrary", () => {
  it("shows loading then cards with name, version and section count", async () => {
    const d = deferred<Template[]>();
    const api = makeFakeApi({ listTemplates: vi.fn(() => d.promise) });
    render(<TemplateLibrary api={api} />);
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    d.resolve([makeTemplate({ version: 3 })]);
    const item = (await screen.findByRole("listitem")) as HTMLElement;
    expect(within(item).getByRole("heading", { name: "Enterprise RFP" })).toBeInTheDocument();
    expect(within(item).getByText(/version 3/i)).toBeInTheDocument();
    expect(within(item).getByText("2 sections")).toBeInTheDocument();
    expect(within(item).getByText("Approved")).toBeInTheDocument();
  });

  it("uses the singular for one section", async () => {
    const api = makeFakeApi({
      listTemplates: vi.fn().mockResolvedValue([makeTemplate({ structure: { sections: [{ title: "A", prompt: "" }] } })]),
    });
    render(<TemplateLibrary api={api} />);
    expect(await screen.findByText("1 section")).toBeInTheDocument();
  });

  it("shows the exact AI badge only for an AI draft", async () => {
    const api = makeFakeApi({
      listTemplates: vi.fn().mockResolvedValue([
        makeTemplate({ template_id: "a", name: "AI draft", source: "ai", status: "draft" }),
        makeTemplate({ template_id: "b", name: "AI approved", source: "ai", status: "approved", approved_by: "Sam", approved_at: "2026-12-20T10:00:00Z" }),
        makeTemplate({ template_id: "c", name: "Uploaded draft", source: "upload", status: "draft" }),
      ]),
    });
    render(<TemplateLibrary api={api} />);
    await screen.findAllByRole("listitem");
    expect(screen.getAllByText(AI_TEXT)).toHaveLength(1);
    const items = screen.getAllByRole("listitem");
    expect(within(items[0]).getByText(AI_TEXT)).toHaveClass("badge-ai");
    expect(within(items[1]).queryByText(AI_TEXT)).toBeNull();
    expect(within(items[2]).queryByText(AI_TEXT)).toBeNull();
    expect(within(items[2]).getByText("Uploaded")).toBeInTheDocument();
    expect(within(items[2]).getByText("Draft")).toBeInTheDocument();
  });

  it("shows approved_by and approved_at when present, not otherwise", async () => {
    const api = makeFakeApi({
      listTemplates: vi.fn().mockResolvedValue([
        makeTemplate({ template_id: "a", name: "With", approved_by: "Sam Lee", approved_at: "2026-12-20T10:00:00Z" }),
        makeTemplate({ template_id: "b", name: "Without", approved_by: null, approved_at: null }),
      ]),
    });
    render(<TemplateLibrary api={api} />);
    const items = await screen.findAllByRole("listitem");
    expect(within(items[0]).getByText(/Approved by Sam Lee/)).toBeInTheDocument();
    const time = within(items[0]).getByText("20 Dec 2026");
    expect(time).toHaveAttribute("datetime", "2026-12-20T10:00:00Z");
    expect(within(items[1]).queryByText(/Approved by/)).toBeNull();
  });

  it("shows an empty state", async () => {
    const api = makeFakeApi({ listTemplates: vi.fn().mockResolvedValue([]) });
    render(<TemplateLibrary api={api} />);
    expect(await screen.findByText(/no templates/i)).toBeInTheDocument();
  });

  it("shows ApiError.detail and Retry reloads", async () => {
    const listTemplates = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(503, "Library offline"))
      .mockResolvedValueOnce([makeTemplate({ name: "Loaded later" })]);
    render(<TemplateLibrary api={makeFakeApi({ listTemplates })} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Library offline");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Loaded later")).toBeInTheDocument();
  });

  it.each([new TypeError("Failed to fetch"), new SyntaxError("bad json")])("generic message for %s", async (err) => {
    render(<TemplateLibrary api={makeFakeApi({ listTemplates: vi.fn().mockRejectedValue(err) })} />);
    expect(await screen.findByRole("alert")).toHaveTextContent(GENERIC);
  });

  it("survives missing structure, null names and unparseable dates", async () => {
    const odd = { template_id: "o", version: 1, name: null, source: "weird", status: null, structure: null, approved_by: "Bo", approved_at: "yesterday" } as unknown as Template;
    const api = makeFakeApi({ listTemplates: vi.fn().mockResolvedValue([odd, null]) });
    render(<TemplateLibrary api={api} />);
    expect(await screen.findByText("(unnamed template)")).toBeInTheDocument();
    expect(screen.getByText("0 sections")).toBeInTheDocument();
    expect(screen.getByText("yesterday")).toBeInTheDocument();
  });

  it("renders text as text", async () => {
    const api = makeFakeApi({ listTemplates: vi.fn().mockResolvedValue([makeTemplate({ name: "<b>bold</b>" })]) });
    const { container } = render(<TemplateLibrary api={api} />);
    expect(await screen.findByText("<b>bold</b>")).toBeInTheDocument();
    expect(container.querySelector("b")).toBeNull();
  });

  it("is read-only: no approve control", async () => {
    const api = makeFakeApi({ listTemplates: vi.fn().mockResolvedValue([makeTemplate({ status: "draft" })]) });
    render(<TemplateLibrary api={api} />);
    await screen.findByRole("listitem");
    expect(screen.queryByRole("button", { name: /approve/i })).toBeNull();
  });

  it("ignores a stale reply after the api prop changes", async () => {
    const first = deferred<Template[]>();
    const second = deferred<Template[]>();
    const a = makeFakeApi({ listTemplates: vi.fn(() => first.promise) });
    const b = makeFakeApi({ listTemplates: vi.fn(() => second.promise) });
    const { rerender } = render(<TemplateLibrary api={a} />);
    rerender(<TemplateLibrary api={b} />);
    second.resolve([makeTemplate({ name: "Current" })]);
    expect(await screen.findByText("Current")).toBeInTheDocument();
    first.resolve([makeTemplate({ name: "Stale" })]);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("Stale")).toBeNull();
    expect(screen.getByText("Current")).toBeInTheDocument();
  });
});
