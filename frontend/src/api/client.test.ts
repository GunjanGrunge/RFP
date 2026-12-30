import { afterEach, describe, expect, it, vi } from "vitest";
import { createApi } from "./client";
import { ApiError } from "./types";
import type { RequirementsSummary, NormalizedDoc, Template } from "./types";

function fakeFetch(status: number, body: unknown, raw = false) {
  return vi.fn(async (_url: RequestInfo | URL, _init?: RequestInit) => {
    return new Response(raw ? (body as string) : JSON.stringify(body), {
      status,
      headers: { "Content-Type": raw ? "text/html" : "application/json" },
    });
  });
}

function lastCall(f: ReturnType<typeof fakeFetch>) {
  const [url, init] = f.mock.calls[0];
  return { url: String(url), init: (init ?? {}) as RequestInit };
}

const summary: RequirementsSummary = { title: "t", use_case: "u", scope: ["a"], constraints: [], evaluation: [] };
const doc: NormalizedDoc = { filename: "x.pdf", kind: "pdf", sections: [] };

describe("createApi requests", () => {
  it("uploads multipart with field file", async () => {
    const f = fakeFetch(200, doc);
    const api = createApi(f as unknown as typeof fetch);
    const file = new File(["hi"], "x.pdf", { type: "application/pdf" });
    expect(await api.uploadRequirements(file)).toEqual(doc);
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/uploads");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.body as FormData).get("file")).toBeInstanceOf(File);
    expect(new Headers(init.headers).has("Content-Type")).toBe(false);
  });

  it("summarize posts the doc as JSON", async () => {
    const f = fakeFetch(200, summary);
    await createApi(f as unknown as typeof fetch).summarize(doc);
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/requirements/summarize");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual(doc);
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
  });

  it("suggestTemplates posts the summary", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).suggestTemplates(summary);
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/templates/suggest");
    expect(JSON.parse(init.body as string)).toEqual(summary);
  });

  it("createDraft posts the request", async () => {
    const f = fakeFetch(200, {});
    const req = { summary, template_id: "t1", version: 2, created_by: "Ann" };
    await createApi(f as unknown as typeof fetch).createDraft(req);
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/draft");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual(req);
  });

  it("getRfp uses GET and encodes the id", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).getRfp("a b");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/a%20b");
    expect(init.method ?? "GET").toBe("GET");
  });

  it("chat posts the instruction", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).chat("r1", "shorter");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/r1/chat");
    expect(JSON.parse(init.body as string)).toEqual({ instruction: "shorter" });
  });

  it("getTemplate uses GET with version", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).getTemplate("t1", 3);
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/templates/t1/3");
    expect(init.method ?? "GET").toBe("GET");
  });

  it("approveTemplate posts approved_by", async () => {
    const f = fakeFetch(200, {} as Template);
    await createApi(f as unknown as typeof fetch).approveTemplate("t1", 3, "Bo");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/templates/t1/3/approve");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ approved_by: "Bo" });
  });

  it("finalize posts finalized_by", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).finalize("r1", "Cy");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/r1/finalize");
    expect(JSON.parse(init.body as string)).toEqual({ finalized_by: "Cy" });
  });

  it("honours a custom base", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch, "/x").getRfp("r1");
    expect(lastCall(f).url).toBe("/x/rfps/r1");
  });

  it("exportUrl has the real shape and does not fetch", () => {
    const f = fakeFetch(200, {});
    const api = createApi(f as unknown as typeof fetch);
    expect(api.exportUrl("r1", "pdf")).toBe("/api/rfps/r1/export?format=pdf");
    expect(api.exportUrl("a b", "pptx")).toBe("/api/rfps/a%20b/export?format=pptx");
    expect(f).not.toHaveBeenCalled();
  });
});

describe("createApi encoding of every path segment", () => {
  const evil = "a/b?c#d%e f";
  const enc = encodeURIComponent(evil);

  it("chat encodes the id", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).chat(evil, "x");
    expect(lastCall(f).url).toBe(`/api/rfps/${enc}/chat`);
  });
  it("getTemplate encodes the id", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).getTemplate(evil, 2);
    expect(lastCall(f).url).toBe(`/api/templates/${enc}/2`);
  });
  it("approveTemplate encodes the id", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).approveTemplate(evil, 2, "Bo");
    expect(lastCall(f).url).toBe(`/api/templates/${enc}/2/approve`);
  });
  it("finalize encodes the id", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).finalize(evil, "Cy");
    expect(lastCall(f).url).toBe(`/api/rfps/${enc}/finalize`);
  });
  it("submitForReview, returnToDraft, getCitations, updateSlide encode the id", async () => {
    const f = fakeFetch(200, {});
    const api = createApi(f as unknown as typeof fetch);
    await api.submitForReview(evil, "Ann");
    await api.returnToDraft(evil, "Ann");
    await api.getCitations(evil);
    await api.updateSlide(evil, 3, { title: "T" });
    expect(f.mock.calls.map((c) => String(c[0]))).toEqual([
      `/api/rfps/${enc}/submit-for-review`,
      `/api/rfps/${enc}/return-to-draft`,
      `/api/rfps/${enc}/citations`,
      `/api/rfps/${enc}/slides/3`,
    ]);
  });
});

describe("createApi new methods", () => {
  it("listRfps with no options hits /rfps with no query", async () => {
    const f = fakeFetch(200, []);
    expect(await createApi(f as unknown as typeof fetch).listRfps()).toEqual([]);
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps");
    expect(init.method ?? "GET").toBe("GET");
  });
  it("listRfps builds and encodes the query", async () => {
    const f = fakeFetch(200, []);
    const api = createApi(f as unknown as typeof fetch);
    await api.listRfps({ status: "in_review", order: "recent" });
    await api.listRfps({ status: "draft" });
    await api.listRfps({ order: "id" });
    await api.listRfps({});
    expect(f.mock.calls.map((c) => String(c[0]))).toEqual([
      "/api/rfps?status=in_review&order=recent",
      "/api/rfps?status=draft",
      "/api/rfps?order=id",
      "/api/rfps",
    ]);
  });
  it("listTemplates uses GET /templates", async () => {
    const f = fakeFetch(200, []);
    await createApi(f as unknown as typeof fetch).listTemplates();
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/templates");
    expect(init.method ?? "GET").toBe("GET");
  });
  it("submitForReview posts submitted_by", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).submitForReview("r1", "Ann");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/r1/submit-for-review");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ submitted_by: "Ann" });
  });
  it("returnToDraft posts returned_by", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).returnToDraft("r1", "Ann");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/r1/return-to-draft");
    expect(init.method).toBe("POST");
    expect(JSON.parse(init.body as string)).toEqual({ returned_by: "Ann" });
  });
  it("updateSlide PATCHes only the given fields as JSON", async () => {
    const f = fakeFetch(200, {});
    await createApi(f as unknown as typeof fetch).updateSlide("r1", 2, { body: "new" });
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/r1/slides/2");
    expect(init.method).toBe("PATCH");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(JSON.parse(init.body as string)).toEqual({ body: "new" });
  });
  it("getCitations uses GET", async () => {
    const f = fakeFetch(200, { total_matches: 0, slides: [] });
    const r = await createApi(f as unknown as typeof fetch).getCitations("r1");
    const { url, init } = lastCall(f);
    expect(url).toBe("/api/rfps/r1/citations");
    expect(init.method ?? "GET").toBe("GET");
    expect(r).toEqual({ total_matches: 0, slides: [] });
  });
});

describe("default api uses a wrapped global fetch", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });
  it("calls the global fetch looked up at call time, with the right url", async () => {
    const stub = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", stub);
    const { api } = await import("./client");
    await api.getRfp("r 1");
    expect(stub).toHaveBeenCalledTimes(1);
    expect(String((stub.mock.calls[0] as unknown[])[0])).toBe("/api/rfps/r%201");
  });
  it("does not call fetch with a wrong this (bare fetch reference would throw Illegal invocation)", async () => {
    const seen: unknown[] = [];
    vi.stubGlobal("fetch", function (this: unknown) {
      seen.push(this);
      return Promise.resolve(new Response("{}", { status: 200 }));
    });
    const { api } = await import("./client");
    await api.getRfp("r1");
    expect(seen).toHaveLength(1);
    expect(seen[0] === undefined || seen[0] === globalThis).toBe(true);
  });
  it("picks up a fetch replaced after import (not captured at module load)", async () => {
    const { api } = await import("./client");
    const stub = vi.fn(async () => new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", stub);
    await api.listTemplates();
    expect(stub).toHaveBeenCalledTimes(1);
  });
});

describe("transport failures are surfaced raw (documented behaviour)", () => {
  it("a rejected fetch propagates a plain TypeError, not an ApiError", async () => {
    const f = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const e = await createApi(f as unknown as typeof fetch)
      .getRfp("r1")
      .then(
        () => null,
        (x: unknown) => x,
      );
    expect(e).toBeInstanceOf(TypeError);
    expect(e).not.toBeInstanceOf(ApiError);
  });
  it("a 2xx non-JSON body propagates a SyntaxError, not an ApiError", async () => {
    const f = fakeFetch(200, "<html>proxy</html>", true);
    const e = await createApi(f as unknown as typeof fetch)
      .getRfp("r1")
      .then(
        () => null,
        (x: unknown) => x,
      );
    expect(e).toBeInstanceOf(SyntaxError);
    expect(e).not.toBeInstanceOf(ApiError);
  });
});

describe("createApi errors", () => {
  async function fail(status: number, body: unknown, raw = false) {
    const api = createApi(fakeFetch(status, body, raw) as unknown as typeof fetch);
    return api.getRfp("r1").then(
      () => {
        throw new Error("should have thrown");
      },
      (e: unknown) => e,
    );
  }

  it.each([400, 404, 503])("maps %i with a string detail", async (status) => {
    const e = await fail(status, { detail: "bad thing" });
    expect(e).toBeInstanceOf(ApiError);
    expect((e as ApiError).status).toBe(status);
    expect((e as ApiError).detail).toBe("bad thing");
    expect((e as ApiError).message).toBe("bad thing");
  });

  it("joins a 422 detail list", async () => {
    const e = (await fail(422, {
      detail: [
        { loc: ["body", "created_by"], msg: "field required", type: "missing" },
        { loc: ["body", "version"], msg: "not an int", type: "type_error" },
      ],
    })) as ApiError;
    expect(e.status).toBe(422);
    expect(e.detail).toBe("body.created_by: field required; body.version: not an int");
  });

  it("uses a generic message for non-JSON bodies", async () => {
    const e = (await fail(500, "<html>boom</html>", true)) as ApiError;
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(500);
    expect(e.detail).toBe("Request failed (500)");
  });
});

describe("makeFakeApi", () => {
  it("rejects unmocked methods, keeps overrides and the real exportUrl shape", async () => {
    const { makeFakeApi } = await import("../test/fakeApi");
    const fake = makeFakeApi({ getRfp: vi.fn(async () => ({}) as never) });
    await expect(fake.chat("r", "x")).rejects.toThrow("not mocked: chat");
    await expect(fake.getRfp("r")).resolves.toEqual({});
    expect(fake.exportUrl("r1", "png")).toBe("/api/rfps/r1/export?format=png");
  });

  it("rejects every new method as unmocked and offers fixtures with defaults", async () => {
    const { makeFakeApi, makeRfp, makeSummary } = await import("../test/fakeApi");
    const fake = makeFakeApi();
    await expect(fake.listRfps()).rejects.toThrow("not mocked: listRfps");
    await expect(fake.listTemplates()).rejects.toThrow("not mocked: listTemplates");
    await expect(fake.submitForReview("r", "a")).rejects.toThrow("not mocked: submitForReview");
    await expect(fake.returnToDraft("r", "a")).rejects.toThrow("not mocked: returnToDraft");
    await expect(fake.updateSlide("r", 1, {})).rejects.toThrow("not mocked: updateSlide");
    await expect(fake.getCitations("r")).rejects.toThrow("not mocked: getCitations");
    const a = makeRfp();
    const b = makeRfp({ status: "in_review", title: "Z" });
    expect(a.status).toBe("draft");
    expect(a.submitted_by).toBeNull();
    expect(a.slides[0].edited).toBe(false);
    expect(b.title).toBe("Z");
    a.slides.push({ position: 9, title: "", body: "", notes: "" });
    expect(makeRfp().slides).toHaveLength(1);
    expect(a.revision).toBe(0);
    expect(makeRfp({ revision: 7 }).revision).toBe(7);
    expect(makeSummary().template_name).toBeNull();
    expect(makeSummary({ status: "final" }).status).toBe("final");
  });
});
