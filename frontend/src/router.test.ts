import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { formatRoute, parseRoute, useRoute } from "./router";
import type { Route } from "./router";

describe("parseRoute / formatRoute", () => {
  const cases: [string, Route][] = [
    ["#/", { name: "dashboard" }],
    ["#/rfps", { name: "rfps" }],
    ["#/templates", { name: "templates" }],
    ["#/approvals", { name: "approvals" }],
    ["#/new", { name: "new" }],
    ["#/rfp/abc-123", { name: "rfp", rfpId: "abc-123" }],
  ];
  it.each(cases)("parses %s", (hash, route) => {
    expect(parseRoute(hash)).toEqual(route);
    expect(formatRoute(route)).toBe(hash);
  });

  it.each(["", "#", "#/", "/", "#/nope", "#/rfp", "#/rfp/", "#/rfps/extra", "#/rfp/a/b", "#/rfp/%E0%A4%A", "#/new/x", "garbage"])(
    "falls back to dashboard for %j",
    (hash) => {
      expect(parseRoute(hash)).toEqual({ name: "dashboard" });
    },
  );

  it("tolerates a missing leading #", () => {
    expect(parseRoute("/rfps")).toEqual({ name: "rfps" });
  });

  it.each(["a/b", "a?b", "a#b", "a%b", "a%2Fb", "ünï-日本 語", "a b", "😀", "../x", "a\\b"])(
    "round-trips id %j",
    (id) => {
      const hash = formatRoute({ name: "rfp", rfpId: id });
      expect(hash.slice(6)).not.toMatch(/[/?#]/);
      expect(parseRoute(hash)).toEqual({ name: "rfp", rfpId: id });
    },
  );

  it("ignores a query or trailing slash safely", () => {
    expect(parseRoute("#/rfps/")).toEqual({ name: "rfps" });
    expect(parseRoute("#/rfps?x=1")).toEqual({ name: "rfps" });
  });
});

describe("useRoute", () => {
  afterEach(() => {
    window.location.hash = "";
  });

  it("reads the current hash and follows hashchange", () => {
    window.location.hash = "#/templates";
    const { result } = renderHook(() => useRoute());
    expect(result.current).toEqual({ name: "templates" });
    act(() => {
      window.location.hash = "#/rfp/x%2Fy";
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(result.current).toEqual({ name: "rfp", rfpId: "x/y" });
  });

  it("removes the same hashchange listener it added on unmount", () => {
    const add = vi.spyOn(window, "addEventListener");
    const remove = vi.spyOn(window, "removeEventListener");
    const { unmount } = renderHook(() => useRoute());
    const added = add.mock.calls.find((c) => c[0] === "hashchange")![1];
    unmount();
    expect(remove).toHaveBeenCalledWith("hashchange", added);
    add.mockRestore();
    remove.mockRestore();
  });

  it("stops listening after unmount", () => {
    window.location.hash = "#/";
    const { result, unmount } = renderHook(() => useRoute());
    unmount();
    window.location.hash = "#/rfps";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    expect(result.current).toEqual({ name: "dashboard" });
  });
});
