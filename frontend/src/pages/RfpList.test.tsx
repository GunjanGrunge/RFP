import { render, screen, within, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/types";
import type { RfpSummary } from "../api/types";
import { makeFakeApi, makeSummary } from "../test/fakeApi";
import { RfpList } from "./RfpList";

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

describe("RfpList", () => {
  it("shows a loading state, then a table in the order returned", async () => {
    const d = deferred<RfpSummary[]>();
    const api = makeFakeApi({ listRfps: vi.fn(() => d.promise) });
    render(<RfpList api={api} title="All RFPs" onOpen={() => {}} />);
    expect(screen.getByRole("status")).toHaveTextContent(/loading/i);
    d.resolve([
      makeSummary({ rfp_id: "b", title: "Zeta bid" }),
      makeSummary({ rfp_id: "a", title: "Alpha bid" }),
    ]);
    const table = await screen.findByRole("table");
    const rows = within(table).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(within(rows[1]).getByText("Zeta bid")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Alpha bid")).toBeInTheDocument();
    expect(api.listRfps).toHaveBeenCalledWith({ status: undefined, order: "recent" });
  });

  it("has accessible columns, template name and slide count", async () => {
    const api = makeFakeApi({
      listRfps: vi.fn().mockResolvedValue([
        makeSummary({ title: "T", created_by: "Ann", status: "in_review", slide_count: 7, template_name: "Standard" }),
      ]),
    });
    render(<RfpList api={api} title="All RFPs" onOpen={() => {}} />);
    await screen.findByRole("table");
    for (const name of ["RFP", "Status", "Created by", "Updated", "Template", "Slides"]) {
      expect(screen.getByRole("columnheader", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("table", { name: "All RFPs" })).toBeInTheDocument();
    expect(within(screen.getByRole("table")).getByText("In review")).toHaveClass("status-in_review");
    expect(screen.getByText("Ann")).toBeInTheDocument();
    expect(screen.getByText("Standard")).toBeInTheDocument();
    expect(screen.getByText("7")).toBeInTheDocument();
  });

  it("formats the date for humans and keeps the raw ISO in a time element", async () => {
    const api = makeFakeApi({
      listRfps: vi.fn().mockResolvedValue([makeSummary({ updated_at: "2026-12-21T09:30:00Z" })]),
    });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    const time = await screen.findByText("21 Dec 2026");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", "2026-12-21T09:30:00Z");
    expect(time).toHaveAttribute("title", "2026-12-21T09:30:00Z");
  });

  it("falls back to the raw string when the date does not parse", async () => {
    const api = makeFakeApi({
      listRfps: vi.fn().mockResolvedValue([makeSummary({ updated_at: "sometime soon" })]),
    });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    expect(await screen.findByText("sometime soon")).toBeInTheDocument();
  });

  it("opens an RFP through onOpen with its id", async () => {
    const onOpen = vi.fn();
    const api = makeFakeApi({ listRfps: vi.fn().mockResolvedValue([makeSummary({ rfp_id: "id-9", title: "Nine" })]) });
    render(<RfpList api={api} title="x" onOpen={onOpen} />);
    await userEvent.click(await screen.findByRole("button", { name: "Nine" }));
    expect(onOpen).toHaveBeenCalledWith("id-9");
  });

  it("shows an empty state", async () => {
    const api = makeFakeApi({ listRfps: vi.fn().mockResolvedValue([]) });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    expect(await screen.findByText(/no RFPs/i)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
  });

  it("shows ApiError.detail with Retry that reloads", async () => {
    const listRfps = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(500, "Database is down"))
      .mockResolvedValueOnce([makeSummary({ title: "Back again" })]);
    const api = makeFakeApi({ listRfps });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Database is down");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Back again")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it.each([new TypeError("Failed to fetch"), new SyntaxError("Unexpected token")])(
    "shows the generic message for %s",
    async (err) => {
      const api = makeFakeApi({ listRfps: vi.fn().mockRejectedValue(err) });
      render(<RfpList api={api} title="x" onOpen={() => {}} />);
      expect(await screen.findByRole("alert")).toHaveTextContent(GENERIC);
    },
  );

  it("does not crash on null or missing fields and non-array replies", async () => {
    const odd = { rfp_id: "o1", title: null, status: null, created_by: null, updated_at: null, slide_count: null, template_name: null } as unknown as RfpSummary;
    const api = makeFakeApi({ listRfps: vi.fn().mockResolvedValue([odd, null, { rfp_id: "o2" }]) });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.getAllByText("(untitled)").length).toBeGreaterThanOrEqual(2);
  });

  it("treats a non-array reply as empty", async () => {
    const api = makeFakeApi({ listRfps: vi.fn().mockResolvedValue({ nope: 1 } as never) });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    expect(await screen.findByText(/no RFPs/i)).toBeInTheDocument();
  });

  it("renders server text as text, not HTML", async () => {
    const api = makeFakeApi({
      listRfps: vi.fn().mockResolvedValue([makeSummary({ title: "<img src=x onerror=alert(1)>" })]),
    });
    const { container } = render(<RfpList api={api} title="x" onOpen={() => {}} />);
    expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  });

  it("lets long titles wrap safely", async () => {
    const long = "W".repeat(300);
    const api = makeFakeApi({ listRfps: vi.fn().mockResolvedValue([makeSummary({ title: long })]) });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    const btn = await screen.findByRole("button", { name: long });
    expect(btn.style.overflowWrap).toBe("anywhere");
  });

  it("has status filter chips when no status is fixed and requests that status", async () => {
    const listRfps = vi.fn().mockResolvedValue([]);
    const api = makeFakeApi({ listRfps });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    await screen.findByText(/no RFPs/i);
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "In review" }));
    await waitFor(() => expect(listRfps).toHaveBeenLastCalledWith({ status: "in_review", order: "recent" }));
    expect(screen.getByRole("button", { name: "In review" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "false");
  });

  it("has no filter chips when a status is fixed", async () => {
    const listRfps = vi.fn().mockResolvedValue([]);
    const api = makeFakeApi({ listRfps });
    render(<RfpList api={api} title="Approvals" status="in_review" onOpen={() => {}} />);
    await screen.findByText(/no responses are waiting for review/i);
    expect(screen.queryByRole("button", { name: "All" })).toBeNull();
    expect(listRfps).toHaveBeenCalledWith({ status: "in_review", order: "recent" });
  });

  it("ignores a stale reply after the status prop changes", async () => {
    const first = deferred<RfpSummary[]>();
    const second = deferred<RfpSummary[]>();
    const listRfps = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const api = makeFakeApi({ listRfps });
    const { rerender } = render(<RfpList api={api} title="x" status="draft" onOpen={() => {}} />);
    rerender(<RfpList api={api} title="x" status="final" onOpen={() => {}} />);
    second.resolve([makeSummary({ rfp_id: "f", title: "Final one", status: "final" })]);
    expect(await screen.findByText("Final one")).toBeInTheDocument();
    first.resolve([makeSummary({ rfp_id: "d", title: "Stale draft" })]);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("Stale draft")).toBeNull();
    expect(screen.getByText("Final one")).toBeInTheDocument();
  });

  it("ignores a stale error after the filter chip changes", async () => {
    const first = deferred<RfpSummary[]>();
    const listRfps = vi
      .fn()
      .mockReturnValueOnce(Promise.resolve([]))
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce([makeSummary({ title: "Approved one", status: "final" })]);
    const api = makeFakeApi({ listRfps });
    render(<RfpList api={api} title="x" onOpen={() => {}} />);
    await screen.findByText(/no RFPs/i);
    await userEvent.click(screen.getByRole("button", { name: "Draft" }));
    await userEvent.click(screen.getByRole("button", { name: "Approved" }));
    expect(await screen.findByText("Approved one")).toBeInTheDocument();
    first.reject(new ApiError(500, "Stale failure"));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("Approved one")).toBeInTheDocument();
  });
});
