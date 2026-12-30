import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App, ErrorBoundary } from "./App";
import { makeFakeApi, makeRfp, makeSummary } from "./test/fakeApi";
import type { Api, Template } from "./api/types";

const tpl = (): Template => ({
  template_id: "t1",
  version: 1,
  name: "Library Deck",
  source: "library",
  status: "approved",
  structure: { sections: [{ title: "Intro", prompt: "p" }] },
  layout_file_ref: null,
});

function makeApi(over: Partial<Api> = {}) {
  return makeFakeApi({
    listRfps: vi.fn(async () => [makeSummary({ rfp_id: "a1", title: "Alpha RFP" })]),
    listTemplates: vi.fn(async () => [tpl()]),
    getRfp: vi.fn(async (id: string) => makeRfp({ rfp_id: id, title: `RFP ${id}` })),
    getCitations: vi.fn(async () => ({ total_matches: 0, slides: [] })),
    ...over,
  });
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

beforeEach(() => {
  window.history.replaceState(null, "", "#");
});
afterEach(() => {
  window.history.replaceState(null, "", "#");
});

describe("App routes", () => {
  it("shows the dashboard with the navigation rail on #/ and sets the document title", async () => {
    const api = makeApi();
    render(<App api={api} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Dashboard");
    expect(document.title).toBe("Dashboard - RFP Assistant");
    const nav = within(screen.getByRole("navigation", { name: /main navigation/i }));
    expect(nav.getByRole("link", { name: "Dashboard" })).toHaveAttribute("aria-current", "page");
    expect(nav.getByRole("link", { name: "RFPs" })).toHaveAttribute("href", "#/rfps");
    expect(nav.getByRole("link", { name: "Templates" })).toHaveAttribute("href", "#/templates");
    expect(nav.getByRole("link", { name: "Approvals" })).toHaveAttribute("href", "#/approvals");
    expect(await screen.findByText("Alpha RFP")).toBeInTheDocument();
    expect(document.querySelector("header")).not.toBeNull();
    expect(document.querySelector("main")).not.toBeNull();
  });

  it("an unknown hash falls back to the dashboard", async () => {
    window.location.hash = "#/nonsense/path";
    render(<App api={makeApi()} />);
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Dashboard");
    await screen.findByText("Alpha RFP");
  });

  it("lists RFPs on #/rfps, approvals (in review) on #/approvals and templates on #/templates", async () => {
    const api = makeApi();
    render(<App api={api} />);
    go("#/rfps");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("RFPs");
    expect(document.title).toBe("RFPs - RFP Assistant");
    await waitFor(() => expect(api.listRfps).toHaveBeenCalledWith({ status: undefined, order: "recent" }));
    go("#/approvals");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Approvals");
    await waitFor(() => expect(api.listRfps).toHaveBeenCalledWith({ status: "in_review", order: "recent" }));
    go("#/templates");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Templates");
    expect(document.title).toBe("Templates - RFP Assistant");
    expect(await screen.findByText("Library Deck")).toBeInTheDocument();
  });

  it("moves focus to the page heading when the route changes, but not on first render", async () => {
    render(<App api={makeApi()} />);
    expect(screen.getByRole("heading", { level: 1 })).not.toHaveFocus();
    go("#/templates");
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    await screen.findByText("Library Deck");
  });

  it("does not refetch when the same hash fires again (new route object, same route)", async () => {
    const api = makeApi();
    render(<App api={api} />);
    await waitFor(() => expect(api.listRfps).toHaveBeenCalledTimes(1)); // the dashboard's own load
    go("#/rfps");
    await waitFor(() => expect(api.listRfps).toHaveBeenCalledTimes(2));
    go("#/rfps");
    go("#/rfps");
    await act(async () => {});
    expect(api.listRfps).toHaveBeenCalledTimes(2);
  });

  it("opens the new-RFP workflow from the dashboard cards and from #/new", async () => {
    const user = userEvent.setup({ applyAccept: false });
    render(<App api={makeApi()} />);
    await user.click(screen.getAllByRole("button", { name: /Upload Requirements/ })[0]);
    await waitFor(() => expect(window.location.hash).toBe("#/new"));
    expect(await screen.findByLabelText(/requirements document/i)).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: /RFP steps/i })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: /main navigation/i })).toBeInTheDocument();
  });

  it("deep link #/rfp/<id> loads that RFP and switching to another id resets the page", async () => {
    window.location.hash = "#/rfp/a%20b";
    const api = makeApi();
    render(<App api={api} />);
    expect(await screen.findByRole("heading", { level: 1, name: "RFP a b" })).toBeInTheDocument();
    expect(api.getRfp).toHaveBeenCalledWith("a b");
    expect(document.title).toMatch(/RFP a b/);
    go("#/rfp/zed");
    expect(await screen.findByRole("heading", { level: 1, name: "RFP zed" })).toBeInTheDocument();
    expect(api.getRfp).toHaveBeenCalledWith("zed");
  });

  it("deep link at the URL a new draft puts in the hash loads the RFP at step 4", async () => {
    window.location.hash = "#/rfp/r1";
    const api = makeApi();
    render(<App api={api} />);
    expect(await screen.findByRole("heading", { name: /Draft & Refine Slides/ })).toBeInTheDocument();
    expect(api.getRfp).toHaveBeenCalledWith("r1");
    expect(screen.getByText(/\(current step\)/).closest("li")).toHaveTextContent("Draft & refine");
  });

  it("nothing from RFP A (getRfp, chat refresh, review) reaches RFP B after switching the hash", async () => {
    const refreshA = { resolve: (_: unknown) => {} };
    let aCalls = 0;
    const getRfp = vi.fn((id: string) => {
      if (id === "b") return Promise.resolve(makeRfp({ rfp_id: "b", title: "Bravo", revision: 1 }));
      aCalls++;
      if (aCalls === 1) return Promise.resolve(makeRfp({ rfp_id: "a", title: "Alpha", revision: 1 }));
      return new Promise<ReturnType<typeof makeRfp>>((res) => (refreshA.resolve = res as (v: unknown) => void));
    });
    const submit = { resolve: (_: unknown) => {} };
    const api = makeApi({
      getRfp,
      chat: vi.fn(async () => ({ slides: [{ position: 1, title: "T", body: "b", notes: "" }], reply: "ok", suggestions: [] })),
      submitForReview: vi.fn(() => new Promise<ReturnType<typeof makeRfp>>((res) => (submit.resolve = res as (v: unknown) => void))),
    });
    const user = userEvent.setup({ applyAccept: false });
    window.location.hash = "#/rfp/a";
    render(<App api={api} />);
    await screen.findByRole("heading", { level: 1, name: "Alpha" });
    await user.type(screen.getByLabelText("Ask for a change"), "go");
    await user.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(aCalls).toBe(2));
    await user.type(screen.getByLabelText("Your name (sending for review)"), "Ann");
    await user.click(within(screen.getByRole("region", { name: "Review" })).getByRole("button", { name: "Send for review" }));
    await waitFor(() => expect(api.submitForReview).toHaveBeenCalled());
    go("#/rfp/b");
    await screen.findByRole("heading", { level: 1, name: "Bravo" });
    await act(async () => {
      refreshA.resolve(makeRfp({ rfp_id: "a", title: "Alpha stale", revision: 99 }));
      submit.resolve(makeRfp({ rfp_id: "a", title: "Alpha stale", status: "in_review", revision: 100 }));
    });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Bravo");
    expect(screen.queryByText("Alpha stale")).not.toBeInTheDocument();
    expect(screen.queryByText("In review")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("opens an RFP from the dashboard list through the hash route", async () => {
    const user = userEvent.setup({ applyAccept: false });
    const api = makeApi();
    render(<App api={api} />);
    await user.click(await screen.findByRole("button", { name: "Alpha RFP" }));
    await waitFor(() => expect(window.location.hash).toBe("#/rfp/a1"));
    expect(await screen.findByRole("heading", { level: 1, name: "RFP a1" })).toBeInTheDocument();
  });

  it("shows a readable alert with Start over when a list page crashes, and Start over recovers", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const api = makeApi({ listTemplates: vi.fn(async () => [tpl()]) });
    // a template whose structure getter throws crashes the library render
    const bad = tpl();
    Object.defineProperty(bad, "name", {
      get() {
        throw new Error("kaboom");
      },
    });
    (api.listTemplates as ReturnType<typeof vi.fn>).mockResolvedValueOnce([bad]);
    const user = userEvent.setup({ applyAccept: false });
    window.location.hash = "#/templates";
    render(<App api={api} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong showing this step");
    await user.click(screen.getByRole("button", { name: "Start over" }));
    await waitFor(() => expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Dashboard"));
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
    spy.mockRestore();
  });

  it("clears a crash when navigating to another page", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const bad = tpl();
    Object.defineProperty(bad, "name", {
      get() {
        throw new Error("kaboom");
      },
    });
    const api = makeApi({ listTemplates: vi.fn(async () => [bad]) });
    window.location.hash = "#/templates";
    render(<App api={api} />);
    await screen.findByRole("alert");
    go("#/rfps");
    expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("RFPs");
    await screen.findByText("Alpha RFP");
    spy.mockRestore();
  });

  it("uses no browser storage", async () => {
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    render(<App api={makeApi()} />);
    await screen.findByText("Alpha RFP");
    expect(setItem).not.toHaveBeenCalled();
    setItem.mockRestore();
  });
});

describe("ErrorBoundary", () => {
  it("renders the alert for a throwing child and calls onReset from Start over", () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    const Boom = () => {
      throw new Error("kaboom");
    };
    const onReset = vi.fn();
    render(
      <ErrorBoundary onReset={onReset}>
        <Boom />
      </ErrorBoundary>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong showing this step");
    fireEvent.click(screen.getByRole("button", { name: "Start over" }));
    expect(onReset).toHaveBeenCalled();
    spy.mockRestore();
  });
});
