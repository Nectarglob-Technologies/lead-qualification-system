// The lead list filters live in the address bar (?status=ready&page=2), so a filtered list
// can be bookmarked, shared and survives a reload.
import type { LeadQuery } from "../api/endpoints";

export const LEAD_STATUSES = [
  "new",
  "ready",
  "excluded",
  "in_outreach",
  "engaged",
  "qualified",
  "nurture",
  "unresponsive",
  "with_counsellor",
  "enrolled",
  "closed",
] as const;

export const PAGE_SIZE = 50;

function int(value: string | null, min: number, max: number): number | undefined {
  if (value === null || value.trim() === "") return undefined;
  const number = Number(value);
  if (!Number.isInteger(number) || number < min || number > max) return undefined;
  return number;
}

function text(value: string | null, minLength = 1): string | undefined {
  const trimmed = (value ?? "").trim();
  return trimmed.length >= minLength ? trimmed : undefined;
}

/** Address bar -> API query. Invalid values are ignored instead of failing the request. */
export function parseLeadFilters(params: URLSearchParams): LeadQuery {
  const status = text(params.get("status"));
  return {
    page: int(params.get("page"), 1, 100_000) ?? 1,
    page_size: PAGE_SIZE,
    status: status && (LEAD_STATUSES as readonly string[]).includes(status) ? status : undefined,
    exclusion_reason: text(params.get("exclusion_reason")),
    programme: text(params.get("programme")),
    min_priority: int(params.get("min_priority"), 0, 100),
    batch_id: int(params.get("batch_id"), 1, Number.MAX_SAFE_INTEGER),
    include_merged: params.get("include_merged") === "true" || undefined,
    q: text(params.get("q"), 2), // the API needs at least 2 characters
  };
}

/** API query -> address bar (page 1 and empty values are left out). */
export function leadFiltersToParams(query: LeadQuery): URLSearchParams {
  const params = new URLSearchParams();
  const entries: [string, unknown][] = [
    ["q", query.q],
    ["status", query.status],
    ["exclusion_reason", query.exclusion_reason],
    ["programme", query.programme],
    ["min_priority", query.min_priority],
    ["batch_id", query.batch_id],
    ["include_merged", query.include_merged ? "true" : undefined],
    ["page", query.page && query.page > 1 ? query.page : undefined],
  ];
  for (const [key, value] of entries) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  return params;
}

/** Change some filters; any change other than the page goes back to page 1. */
export function updateFilters(current: LeadQuery, change: Partial<LeadQuery>): LeadQuery {
  const next = { ...current, ...change };
  if (!("page" in change)) next.page = 1;
  return next;
}

export function hasFilters(query: LeadQuery): boolean {
  return Boolean(
    query.q ||
      query.status ||
      query.exclusion_reason ||
      query.programme ||
      query.min_priority !== undefined ||
      query.batch_id !== undefined ||
      query.include_merged,
  );
}
