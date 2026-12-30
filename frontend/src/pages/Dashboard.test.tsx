import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/types";
import type { RfpSummary, Template } from "../api/types";
import { makeFakeApi, makeSummary } from "../test/fakeApi";
import { Dashboard } from "./Dashboard";

const GENERIC = "Could not reach the server. Check that the backend is running and try again.";

function tpl(n: number, overrides: Partial<Template> = {}): Template {
  return {
    template_id: `t-${n}`,
    version: 1,
    name: `Template ${n}`,
    source: "library",
    status: "approved",
    structure: { sections: [] },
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

function okApi(rfps: RfpSummary[] = [], templates: Template[] = []) {
  return makeFakeApi({
    listRfps: vi.fn().mockResolvedValue(rfps),
    listTemplates: vi.fn().mockResolvedValue(templates),
  });
}

describe("Dashboard", () => {
  it("shows the welcome heading", async () => {
    render(<Dashboard api={okApi()} onNavigate={() => {}} />);
    expect(screen.getByRole("heading", { name: /welcome to RFP Assistant/i })).toBeInTheDocument();
    await screen.findByText(/no RFPs yet/i);
  });

  it.each([["Upload Requirements", "new"], ["Review Summary", "new"], ["Select Template", "templates"], ["Draft & Refine", "rfps"], ["Final Approval & Export", "approvals"]])(
    "card %s opens %s",
    async (name, destination) => {
      const onNavigate = vi.fn();
      render(<Dashboard api={okApi()} onNavigate={onNavigate} />);
      await userEvent.click(screen.getByRole("button", { name: new RegExp(name.replace("&", "&"), "i") }));
      expect(onNavigate).toHaveBeenCalledWith({ name: destination });
      await screen.findByText(/no RFPs yet/i);
    },
  );

  it("lists only the top 5 recent RFPs in the order returned, asking for recent", async () => {
    const rfps = Array.from({ length: 7 }, (_, i) => makeSummary({ rfp_id: `r${i}`, title: `RFP number ${i}` }));
    const api = okApi(rfps);
    render(<Dashboard api={api} onNavigate={() => {}} />);
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(6);
    expect(within(rows[1]).getByText("RFP number 0")).toBeInTheDocument();
    expect(within(rows[5]).getByText("RFP number 4")).toBeInTheDocument();
    expect(screen.queryByText("RFP number 5")).toBeNull();
    expect(api.listRfps).toHaveBeenCalledWith({ order: "recent" });
  });

  it("shows status badge and a human date with the ISO in a time element", async () => {
    render(<Dashboard api={okApi([makeSummary({ status: "final", updated_at: "2026-01-24T08:00:00Z" })])} onNavigate={() => {}} />);
    expect(await screen.findByText("Approved")).toBeInTheDocument();
    const time = screen.getByText("24 Jan 2026");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", "2026-01-24T08:00:00Z");
    expect(time).toHaveAttribute("title", "2026-01-24T08:00:00Z");
  });

  it("falls back to the raw date string when unparseable", async () => {
    render(<Dashboard api={okApi([makeSummary({ updated_at: "not a date" })])} onNavigate={() => {}} />);
    expect(await screen.findByText("not a date")).toBeInTheDocument();
  });

  it("opens an RFP and navigates to rfps / templates", async () => {
    const onNavigate = vi.fn();
    render(<Dashboard api={okApi([makeSummary({ rfp_id: "x/1", title: "Open me" })], [tpl(1)])} onNavigate={onNavigate} />);
    await userEvent.click(await screen.findByRole("button", { name: "Open me" }));
    expect(onNavigate).toHaveBeenLastCalledWith({ name: "rfp", rfpId: "x/1" });
    await userEvent.click(screen.getByRole("button", { name: /view all/i }));
    expect(onNavigate).toHaveBeenLastCalledWith({ name: "rfps" });
    await userEvent.click(screen.getByRole("button", { name: /view library/i }));
    expect(onNavigate).toHaveBeenLastCalledWith({ name: "templates" });
  });

  it("shows up to 3 templates with source and status badges", async () => {
    const templates = [
      tpl(1),
      tpl(2, { source: "ai", status: "draft" }),
      tpl(3, { source: "upload", status: "draft" }),
      tpl(4),
    ];
    render(<Dashboard api={okApi([], templates)} onNavigate={() => {}} />);
    expect(await screen.findByText("Template 3")).toBeInTheDocument();
    expect(screen.queryByText("Template 4")).toBeNull();
    expect(screen.getByText("AI-proposed, draft until a person approves it")).toBeInTheDocument();
    expect(screen.getByText("Uploaded")).toBeInTheDocument();
  });

  it("shows loading states for both sections", async () => {
    const d = deferred<RfpSummary[]>();
    const e = deferred<Template[]>();
    const api = makeFakeApi({ listRfps: vi.fn(() => d.promise), listTemplates: vi.fn(() => e.promise) });
    render(<Dashboard api={api} onNavigate={() => {}} />);
    expect(screen.getAllByRole("status").length).toBeGreaterThanOrEqual(2);
    d.resolve([]);
    e.resolve([]);
    await screen.findByText(/no RFPs yet/i);
    await screen.findByText(/no templates yet/i);
  });

  it("shows empty states", async () => {
    render(<Dashboard api={okApi()} onNavigate={() => {}} />);
    expect(await screen.findByText(/no RFPs yet/i)).toBeInTheDocument();
    expect(await screen.findByText(/no templates yet/i)).toBeInTheDocument();
  });

  it("errors in one section do not hide the other, and Retry works", async () => {
    const listRfps = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(500, "RFP store broke"))
      .mockResolvedValueOnce([makeSummary({ title: "Recovered" })]);
    const api = makeFakeApi({ listRfps, listTemplates: vi.fn().mockResolvedValue([tpl(1)]) });
    render(<Dashboard api={api} onNavigate={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("RFP store broke");
    expect(await screen.findByText("Template 1")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Recovered")).toBeInTheDocument();
  });

  it.each([new TypeError("Failed to fetch"), new SyntaxError("bad")])("generic message for %s", async (err) => {
    const api = makeFakeApi({ listRfps: vi.fn().mockRejectedValue(err), listTemplates: vi.fn().mockRejectedValue(err) });
    render(<Dashboard api={api} onNavigate={() => {}} />);
    const alerts = await screen.findAllByRole("alert");
    expect(alerts).toHaveLength(2);
    for (const a of alerts) expect(a).toHaveTextContent(GENERIC);
  });

  it("does not crash on null fields", async () => {
    const odd = { rfp_id: "o", title: null, status: null, updated_at: null } as unknown as RfpSummary;
    const oddT = { template_id: "t", name: null, source: null, status: null } as unknown as Template;
    render(<Dashboard api={okApi([odd, null as never], [oddT, null as never])} onNavigate={() => {}} />);
    expect(await screen.findByText("(untitled)")).toBeInTheDocument();
    expect(await screen.findByText("(unnamed template)")).toBeInTheDocument();
  });

  it("renders text as text", async () => {
    const { container } = render(<Dashboard api={okApi([makeSummary({ title: "<i>hi</i>" })])} onNavigate={() => {}} />);
    expect(await screen.findByText("<i>hi</i>")).toBeInTheDocument();
    expect(container.querySelector("i")).toBeNull();
  });

  it("ignores stale RFP and template replies after the api changes", async () => {
    const r1 = deferred<RfpSummary[]>();
    const t1 = deferred<Template[]>();
    const a = makeFakeApi({ listRfps: vi.fn(() => r1.promise), listTemplates: vi.fn(() => t1.promise) });
    const b = okApi([makeSummary({ title: "Current RFP" })], [tpl(9, { name: "Current tpl" })]);
    const { rerender } = render(<Dashboard api={a} onNavigate={() => {}} />);
    rerender(<Dashboard api={b} onNavigate={() => {}} />);
    expect(await screen.findByText("Current RFP")).toBeInTheDocument();
    expect(await screen.findByText("Current tpl")).toBeInTheDocument();
    r1.resolve([makeSummary({ title: "Stale RFP" })]);
    t1.resolve([tpl(8, { name: "Stale tpl" })]);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("Stale RFP")).toBeNull();
    expect(screen.queryByText("Stale tpl")).toBeNull();
  });
});
