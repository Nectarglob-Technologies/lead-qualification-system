// One place that talks to the API. Every screen goes through `api()`, so errors, the login
// token and an expired session are handled the same way everywhere.
import type { ErrorBody } from "./types";

export const API_PREFIX = "/api/v1";
const REQUEST_ID_HEADER = "X-Request-ID";

export type QueryValue = string | number | boolean | null | undefined;

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  query?: Record<string, QueryValue>;
  json?: unknown;
  form?: FormData;
  signal?: AbortSignal;
  /** Do not treat a 401 as "session expired" (the login form itself). */
  noAuthRedirect?: boolean;
}

/** An error answer from the API, in its standard format, or a network problem (status 0). */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;
  readonly requestId: string | null;

  constructor(status: number, body: ErrorBody, requestId: string | null = null) {
    super(body.message);
    this.name = "ApiError";
    this.status = status;
    this.code = body.code;
    this.details = body.details ?? null;
    this.requestId = body.request_id ?? requestId;
  }
}

interface ClientHooks {
  getToken: () => string | null;
  onUnauthorized: () => void;
}

let hooks: ClientHooks = { getToken: () => null, onUnauthorized: () => {} };

/** Called once by the login provider: where the token comes from, what to do on 401. */
export function configureClient(next: Partial<ClientHooks>): void {
  hooks = { ...hooks, ...next };
}

/** `/leads` -> `/api/v1/leads`; health paths are outside /api/v1. Empty query values are left out. */
export function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  const base = path.startsWith("/health") || path.startsWith(API_PREFIX) ? path : API_PREFIX + path;
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === null || value === undefined || value === "") continue;
    params.append(key, String(value));
  }
  const text = params.toString();
  return text ? `${base}?${text}` : base;
}

const STATUS_MESSAGES: Record<number, string> = {
  400: "The request was not accepted.",
  401: "Please log in.",
  403: "You do not have permission for this.",
  404: "Not found.",
  409: "This conflicts with existing data.",
  413: "The file is too large.",
  422: "Some input is not valid.",
  429: "Too many attempts. Please wait a moment and try again.",
  502: "The API is not reachable (bad gateway). Is scripts\\run_api.ps1 running?",
  503: "A service the API needs is unavailable.",
  504: "The API took too long to answer.",
};

function fallbackError(status: number): ErrorBody {
  return {
    code: `http_${status}`,
    message: STATUS_MESSAGES[status] ?? `Unexpected answer from the API (HTTP ${status}).`,
  };
}

async function readError(response: Response): Promise<ApiError> {
  const requestId = response.headers.get(REQUEST_ID_HEADER);
  let body: ErrorBody = fallbackError(response.status);
  try {
    const data: unknown = await response.json();
    const error = (data as { error?: ErrorBody } | null)?.error;
    if (error && typeof error.message === "string" && typeof error.code === "string") {
      body = error;
    }
  } catch {
    // not JSON (e.g. a proxy error page): keep the plain message
  }
  return new ApiError(response.status, body, requestId);
}

export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  const token = hooks.getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (options.form) {
    body = options.form; // the browser sets the multipart boundary itself
  } else if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  }

  let response: Response;
  try {
    response = await fetch(buildUrl(path, options.query), {
      method: options.method ?? (body ? "POST" : "GET"),
      headers,
      body,
      signal: options.signal,
    });
  } catch (error) {
    if ((error as Error)?.name === "AbortError") throw error;
    throw new ApiError(0, {
      code: "network",
      message: "Cannot reach the API. Check that it is running (scripts\\run_api.ps1).",
    });
  }

  if (!response.ok) {
    const error = await readError(response);
    if (response.status === 401 && !options.noAuthRedirect) hooks.onUnauthorized();
    throw error;
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

/**
 * Error details as readable lines. The API sends either plain strings (e.g. mapping problems)
 * or field problems {field: "body.email", message, type} -> "email: Field required".
 */
export function detailLines(details: unknown): string[] {
  if (!Array.isArray(details)) return [];
  return details.map((item) => {
    if (typeof item === "string") return item;
    const entry = (item ?? {}) as { field?: string; message?: string };
    if (typeof entry.message !== "string") return JSON.stringify(item);
    const field = (entry.field ?? "").replace(/^(body|query|path|form)\.?/, "");
    return field ? `${field}: ${entry.message}` : entry.message;
  });
}
