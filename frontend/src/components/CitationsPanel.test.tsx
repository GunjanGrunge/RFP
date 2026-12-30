import { describe, expect, it, vi } from "vitest";
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CitationsPanel } from "./CitationsPanel";
import { makeFakeApi } from "../test/fakeApi";
import { ApiError } from "../api/types";
import type { CitationsResult } from "../api/types";

const NETWORK = "Could not reach the server. Check that the backend is running and try again.";

function makeResult(): CitationsResult {
  return {
    total_matches: 3,
    slides: [
      {
        position: 1,
        model_generated: false,
        edited: false,
        citations: [
          { rfp_id: "past-1", rfp_title: "Cloud RFP 2024", template_name: "Standard", excerpt: "We need SSO." },
          { rfp_id: "past-2", rfp_title: null, template_name: null, excerpt: "Data residency in EU." },
        ],
      },
      { position: 2, model_generated: true, edited: false, citations: [] },
      {
        position: 3,
        model_generated: false,
        edited: true,
        citations: [{ rfp_id: "past-3", rfp_title: "Old", template_name: null, excerpt: "x" }],
      },
    ],
  };
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup(result: CitationsResult | (() => Promise<CitationsResult>) = makeResult(), position: number | null = 1) {
  const getCitations = vi.fn(typeof result === "function" ? result : () => Promise.resolve(result));
  const api = makeFakeApi({ getCitations });
  const utils = render(<CitationsPanel api={api} rfpId="rfp-1" position={position} refreshKey={0} />);
  return { getCitations, api, ...utils };
}

describe("CitationsPanel", () => {
  it("shows a loading state then the heading, count and one card per citation", async () => {
    setup();
    expect(screen.getByRole("heading", { name: "Source citations" })).toBeInTheDocument();
    expect(screen.getByText(/loading/i)).toBeInTheDocument();
    expect(await screen.findByText("2 matches from past RFPs")).toBeInTheDocument();
    expect(screen.getByText("Cloud RFP 2024")).toBeInTheDocument();
    expect(screen.getByText("Standard")).toBeInTheDocument();
    expect(screen.getByText("We need SSO.")).toBeInTheDocument();
    expect(screen.getByText("Past RFP past-2")).toBeInTheDocument();
    expect(screen.getByText("3 matches across all slides")).toBeInTheDocument();
    expect(screen.getAllByText("3 matches across all slides")).toHaveLength(1);
  });

  it("fetches with the rfp id", async () => {
    const { getCitations } = setup();
    await screen.findByText("2 matches from past RFPs");
    expect(getCitations).toHaveBeenCalledWith("rfp-1");
  });

  it("shows the exact model-generated label", async () => {
    setup(makeResult(), 2);
    expect(await screen.findByText("Model-generated (no past RFP source)")).toBeInTheDocument();
  });

  it("does not show the model-generated label for sourced slides", async () => {
    setup();
    await screen.findByText("2 matches from past RFPs");
    expect(screen.queryByText("Model-generated (no past RFP source)")).toBeNull();
    expect(screen.queryByText(/Edited since drafting/)).toBeNull();
  });

  it("warns when the slide was edited", async () => {
    setup(makeResult(), 3);
    expect(
      await screen.findByText("Edited since drafting: these sources may no longer match the text"),
    ).toBeInTheDocument();
  });

  it("shows Select a slide when position is null", async () => {
    setup(makeResult(), null);
    expect(await screen.findByText("Select a slide")).toBeInTheDocument();
    expect(screen.getByText("3 matches across all slides")).toBeInTheDocument();
  });

  it("shows a neutral message when the position is unknown", async () => {
    setup(makeResult(), 99);
    expect(await screen.findByText("No citation data for this slide")).toBeInTheDocument();
  });

  it("position change does not refetch and picks the new slide", async () => {
    const { getCitations, api, rerender } = setup();
    await screen.findByText("2 matches from past RFPs");
    rerender(<CitationsPanel api={api} rfpId="rfp-1" position={3} refreshKey={0} />);
    expect(await screen.findByText("1 match from past RFPs")).toBeInTheDocument();
    expect(getCitations).toHaveBeenCalledTimes(1);
  });

  it("refreshKey change refetches", async () => {
    const { getCitations, api, rerender } = setup();
    await screen.findByText("2 matches from past RFPs");
    rerender(<CitationsPanel api={api} rfpId="rfp-1" position={1} refreshKey={1} />);
    await waitFor(() => expect(getCitations).toHaveBeenCalledTimes(2));
    await screen.findByText("2 matches from past RFPs");
  });

  it("rfpId change refetches", async () => {
    const { getCitations, api, rerender } = setup();
    await screen.findByText("2 matches from past RFPs");
    rerender(<CitationsPanel api={api} rfpId="rfp-2" position={1} refreshKey={0} />);
    await waitFor(() => expect(getCitations).toHaveBeenCalledWith("rfp-2"));
  });

  it("ignores a stale reply after the rfpId changed", async () => {
    const first = deferred<CitationsResult>();
    const second = deferred<CitationsResult>();
    const getCitations = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const api = makeFakeApi({ getCitations });
    const { rerender } = render(<CitationsPanel api={api} rfpId="a" position={1} refreshKey={0} />);
    rerender(<CitationsPanel api={api} rfpId="b" position={1} refreshKey={0} />);
    const fresh = makeResult();
    fresh.slides[0].citations = [{ rfp_id: "p-new", rfp_title: "Fresh", template_name: null, excerpt: "new" }];
    await act(async () => {
      second.resolve(fresh);
    });
    expect(await screen.findByText("Fresh")).toBeInTheDocument();
    const stale = makeResult();
    stale.slides[0].citations = [{ rfp_id: "p-old", rfp_title: "Stale", template_name: null, excerpt: "old" }];
    await act(async () => {
      first.resolve(stale);
    });
    expect(screen.queryByText("Stale")).toBeNull();
    expect(screen.getByText("Fresh")).toBeInTheDocument();
  });

  it("ignores a stale error after the rfpId changed", async () => {
    const first = deferred<CitationsResult>();
    const getCitations = vi
      .fn()
      .mockReturnValueOnce(first.promise)
      .mockReturnValueOnce(Promise.resolve(makeResult()));
    const api = makeFakeApi({ getCitations });
    const { rerender } = render(<CitationsPanel api={api} rfpId="a" position={1} refreshKey={0} />);
    rerender(<CitationsPanel api={api} rfpId="b" position={1} refreshKey={0} />);
    await screen.findByText("2 matches from past RFPs");
    await act(async () => {
      first.reject(new ApiError(500, "old failure"));
    });
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByText("2 matches from past RFPs")).toBeInTheDocument();
  });

  it("ignores a stale reply after refreshKey changed", async () => {
    const first = deferred<CitationsResult>();
    const second = deferred<CitationsResult>();
    const getCitations = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
    const api = makeFakeApi({ getCitations });
    const { rerender } = render(<CitationsPanel api={api} rfpId="a" position={1} refreshKey={0} />);
    rerender(<CitationsPanel api={api} rfpId="a" position={1} refreshKey={1} />);
    const fresh = makeResult();
    fresh.slides[0].citations = [{ rfp_id: "p", rfp_title: "Fresh", template_name: null, excerpt: "n" }];
    await act(async () => {
      second.resolve(fresh);
    });
    await screen.findByText("Fresh");
    await act(async () => {
      first.resolve(makeResult());
    });
    expect(screen.getByText("Fresh")).toBeInTheDocument();
    expect(screen.queryByText("Cloud RFP 2024")).toBeNull();
  });

  it.each([
    [0, "0 matches from past RFPs", "0 matches across all slides"],
    [1, "1 match from past RFPs", "1 match across all slides"],
    [2, "2 matches from past RFPs", "2 matches across all slides"],
    [1234, "1234 matches from past RFPs", "1234 matches across all slides"],
  ])("pluralises counts correctly for %i", async (n, slideText, totalText) => {
    const r: CitationsResult = {
      total_matches: n,
      slides: [
        {
          position: 1,
          model_generated: false,
          edited: false,
          citations: Array.from({ length: n }, (_, i) => ({
            rfp_id: `p${i}`,
            rfp_title: `T${i}`,
            template_name: null,
            excerpt: "e",
          })),
        },
      ],
    };
    const { container } = setup(r);
    expect(await screen.findByText(slideText)).toBeInTheDocument();
    expect(screen.getByText(totalText)).toBeInTheDocument();
    if (n === 1) expect(container.textContent).not.toContain("1 matches");
  });

  it("smoke test only: unmount before the reply does not throw (React gives no warning after unmount)", async () => {
    const d = deferred<CitationsResult>();
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const { unmount } = setup(() => d.promise);
    unmount();
    await act(async () => {
      d.resolve(makeResult());
    });
    expect(errSpy).not.toHaveBeenCalled();
    errSpy.mockRestore();
  });

  it("shows ApiError detail with Retry, and retry refetches", async () => {
    const getCitations = vi
      .fn()
      .mockRejectedValueOnce(new ApiError(404, "RFP not found"))
      .mockResolvedValueOnce(makeResult());
    const api = makeFakeApi({ getCitations });
    render(<CitationsPanel api={api} rfpId="rfp-1" position={1} refreshKey={0} />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("RFP not found");
    await userEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("2 matches from past RFPs")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(getCitations).toHaveBeenCalledTimes(2);
  });

  it("shows the generic message for a TypeError", async () => {
    setup(() => Promise.reject(new TypeError("Failed to fetch")));
    expect(await screen.findByRole("alert")).toHaveTextContent(NETWORK);
  });

  it("shows the generic message for a SyntaxError", async () => {
    setup(() => Promise.reject(new SyntaxError("bad json")));
    expect(await screen.findByRole("alert")).toHaveTextContent(NETWORK);
  });

  it("treats a malformed reply as an error, not a crash", async () => {
    setup(() => Promise.resolve(null as unknown as CitationsResult));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("empty slides list shows a neutral empty state", async () => {
    setup({ total_matches: 0, slides: [] }, 1);
    expect(await screen.findByText("No citation data for this slide")).toBeInTheDocument();
    expect(screen.getByText("0 matches across all slides")).toBeInTheDocument();
  });

  it("survives missing arrays, null titles and non-string excerpts", async () => {
    const sloppy = {
      slides: [
        { position: 1 },
        { position: 2, citations: [null, { rfp_id: "z" }, { excerpt: 5 }] },
      ],
    } as unknown as CitationsResult;
    const { rerender, api } = setup(sloppy, 1);
    expect(await screen.findByText("0 matches from past RFPs")).toBeInTheDocument();
    expect(screen.getByText("0 matches across all slides")).toBeInTheDocument();
    rerender(<CitationsPanel api={api} rfpId="rfp-1" position={2} refreshKey={0} />);
    expect(await screen.findByText("Past RFP z")).toBeInTheDocument();
  });

  it("renders HTML in excerpts and titles as text", async () => {
    const r = makeResult();
    r.slides[0].citations = [
      { rfp_id: "p", rfp_title: "<b>Bold</b>", template_name: null, excerpt: "<img src=x onerror=alert(1)>" },
    ];
    const { container } = setup(r);
    expect(await screen.findByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(screen.getByText("<b>Bold</b>")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect(container.querySelector("b")).toBeNull();
  });

  it("truncates a 5000-char excerpt with Show more / Show less", async () => {
    const r = makeResult();
    const long = "A".repeat(5000);
    r.slides[0].citations = [{ rfp_id: "p", rfp_title: "T", template_name: null, excerpt: long }];
    const { container } = setup(r);
    await screen.findByText("T");
    expect(container.textContent).not.toContain(long);
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    expect(container.textContent).toContain(long);
    await userEvent.click(screen.getByRole("button", { name: "Show less" }));
    expect(container.textContent).not.toContain(long);
  });

  it("short excerpts have no Show more button", async () => {
    setup();
    await screen.findByText("2 matches from past RFPs");
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  });

  it("caps a huge citation list and reveals the rest on request", async () => {
    const r = makeResult();
    r.slides[0].citations = Array.from({ length: 500 }, (_, i) => ({
      rfp_id: "same",
      rfp_title: "Dup",
      template_name: null,
      excerpt: `e${i}`,
    }));
    r.total_matches = 500;
    setup(r);
    expect(await screen.findByText("500 matches from past RFPs")).toBeInTheDocument();
    const list = screen.getByRole("list", { name: "Matches for this slide" });
    expect(within(list).getAllByRole("listitem").length).toBeLessThan(500);
    await userEvent.click(screen.getByRole("button", { name: /Show all 500/ }));
    expect(within(list).getAllByRole("listitem")).toHaveLength(500);
  });

  it("duplicate citations render without key warnings", async () => {
    const errSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    const r = makeResult();
    const c = { rfp_id: "dup", rfp_title: "Same", template_name: null, excerpt: "same" };
    r.slides[0].citations = [c, { ...c }];
    setup(r);
    await screen.findByText("2 matches from past RFPs");
    expect(screen.getAllByText("Same")).toHaveLength(2);
    expect(errSpy).not.toHaveBeenCalled();
    errSpy.mockRestore();
  });
});
