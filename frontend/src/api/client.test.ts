import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, buildUrl, configureClient, detailLines } from "./client";

function respond(status: number, body: unknown, headers: Record<string, string> = {}) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(status === 204 ? null : typeof body === "string" ? body : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json", ...headers },
    }),
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  configureClient({ getToken: () => null, onUnauthorized: () => {} });
});

describe("buildUrl", () => {
  it("adds the API prefix and leaves empty values out", () => {
    expect(buildUrl("/leads", { status: "ready", q: "", page: 2, programme: undefined, x: null })).toBe(
      "/api/v1/leads?status=ready&page=2",
    );
  });
  it("keeps health paths and already prefixed paths", () => {
    expect(buildUrl("/health")).toBe("/health");
    expect(buildUrl("/api/v1/leads")).toBe("/api/v1/leads");
  });
  it("sends booleans as true/false", () => {
    expect(buildUrl("/imports/leads", { dry_run: false })).toBe("/api/v1/imports/leads?dry_run=false");
  });
});

describe("api", () => {
  it("sends the token and JSON, and reads JSON", async () => {
    configureClient({ getToken: () => "abc" });
    const fetchMock = respond(200, { ok: true });
    await expect(api("/leads/process", { json: { lead_ids: null } })).resolves.toEqual({ ok: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/leads/process");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Record<string, string>).Authorization).toBe("Bearer abc");
    expect((init?.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(init?.body).toBe('{"lead_ids":null}');
  });

  it("returns undefined for 204", async () => {
    respond(204, null);
    await expect(api("/suppression/1", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("turns the standard error format into an ApiError with the request id", async () => {
    respond(409, { error: { code: "conflict", message: "Already there.", details: ["x"], request_id: "r1" } });
    const error = await api("/x").catch((err: unknown) => err);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: "conflict", message: "Already there.", requestId: "r1" });
  });

  it("uses a plain message and the header request id when the body is not JSON", async () => {
    respond(502, "<html>Bad gateway</html>", { "X-Request-ID": "h1" });
    const error = (await api("/x").catch((err: unknown) => err)) as ApiError;
    expect(error.code).toBe("http_502");
    expect(error.message).toContain("run_api.ps1");
    expect(error.requestId).toBe("h1");
  });

  it("reports an unreachable API as status 0", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    const error = (await api("/x").catch((err: unknown) => err)) as ApiError;
    expect(error.status).toBe(0);
    expect(error.code).toBe("network");
  });

  it("calls onUnauthorized on 401, except when asked not to", async () => {
    const onUnauthorized = vi.fn();
    configureClient({ onUnauthorized });
    respond(401, { error: { code: "not_authenticated", message: "Please log in." } });
    await api("/auth/me").catch(() => undefined);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
    await api("/auth/login", { json: {}, noAuthRedirect: true }).catch(() => undefined);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("sends a FormData body without a content type (the browser adds the boundary)", async () => {
    const fetchMock = respond(200, {});
    const form = new FormData();
    form.append("file", new Blob(["a,b"]), "x.csv");
    await api("/imports/leads", { method: "POST", form });
    const init = fetchMock.mock.calls[0][1];
    expect(init?.body).toBe(form);
    expect((init?.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
  });
});

describe("detailLines", () => {
  it("reads field problems and plain strings", () => {
    expect(
      detailLines([
        { field: "body.email", message: "Field required", type: "missing" },
        { field: "query.page", message: "too small", type: "x" },
        "map a phone or an email column",
      ]),
    ).toEqual(["email: Field required", "page: too small", "map a phone or an email column"]);
  });
  it("ignores details that are not a list", () => {
    expect(detailLines({ a: 1 })).toEqual([]);
    expect(detailLines(null)).toEqual([]);
  });
});
