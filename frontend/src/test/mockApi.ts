// A fake API for tests: maps "METHOD /path" (":name" = any segment) to a response.
import { vi } from "vitest";

export interface MockResult {
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
}

export interface MockCall {
  method: string;
  path: string;
  url: URL;
  body: unknown; // parsed JSON, the FormData, or undefined
  headers: Record<string, string>;
}

export type Handler = (call: MockCall) => MockResult | Promise<MockResult>;

function matches(pattern: string, path: string): boolean {
  const a = pattern.split("/");
  const b = path.split("/");
  return a.length === b.length && a.every((part, index) => part.startsWith(":") || part === b[index]);
}

/** Replaces fetch. Unknown routes answer 404 in the API's error format. Returns the calls made. */
export function mockApi(routes: Record<string, Handler | MockResult>): MockCall[] {
  const calls: MockCall[] = [];
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    let body: unknown = init?.body;
    if (typeof body === "string") body = JSON.parse(body);
    const headers = (init?.headers ?? {}) as Record<string, string>;
    const call: MockCall = { method, path: url.pathname, url, body, headers };
    calls.push(call);
    const key = Object.keys(routes).find((route) => {
      const [routeMethod, routePath] = route.split(" ");
      return routeMethod === method && matches(routePath, url.pathname);
    });
    if (!key) {
      return new Response(JSON.stringify({ error: { code: "not_found", message: `No mock for ${method} ${url.pathname}` } }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    }
    const route = routes[key];
    const result = typeof route === "function" ? await route(call) : route;
    const status = result.status ?? 200;
    return new Response(status === 204 ? null : JSON.stringify(result.body ?? null), {
      status,
      headers: { "Content-Type": "application/json", ...(result.headers ?? {}) },
    });
  });
  return calls;
}

export function apiError(status: number, code: string, message: string, details?: unknown): MockResult {
  return { status, body: { error: { code, message, details, request_id: "req-123" } } };
}
