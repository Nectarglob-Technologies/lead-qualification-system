import { describe, expect, it } from "vitest";

import { hasFilters, leadFiltersToParams, parseLeadFilters, updateFilters } from "./leadFilters";

const parse = (text: string) => parseLeadFilters(new URLSearchParams(text));

describe("lead filters", () => {
  it("reads the address bar", () => {
    expect(parse("status=excluded&exclusion_reason=enrolled&min_priority=50&batch_id=8&page=3&q=priya")).toEqual({
      page: 3,
      page_size: 50,
      status: "excluded",
      exclusion_reason: "enrolled",
      programme: undefined,
      min_priority: 50,
      batch_id: 8,
      include_merged: undefined,
      q: "priya",
    });
  });

  it("ignores values the API would refuse", () => {
    const filters = parse("status=bogus&min_priority=150&page=-1&q=a&batch_id=x");
    expect(filters).toMatchObject({ page: 1, status: undefined, min_priority: undefined, q: undefined, batch_id: undefined });
    expect(hasFilters(filters)).toBe(false);
  });

  it("round-trips and leaves page 1 out", () => {
    const filters = parse("q=CRM1001&status=ready&include_merged=true");
    expect(leadFiltersToParams(filters).toString()).toBe("q=CRM1001&status=ready&include_merged=true");
    expect(leadFiltersToParams({ ...filters, page: 2 }).get("page")).toBe("2");
  });

  it("goes back to page 1 when a filter changes, not when the page changes", () => {
    const filters = parse("status=ready&page=4");
    expect(updateFilters(filters, { min_priority: 70 }).page).toBe(1);
    expect(updateFilters(filters, { page: 5 }).page).toBe(5);
  });

  it("keeps min_priority 0 as a filter", () => {
    expect(hasFilters(parse("min_priority=0"))).toBe(true);
    expect(leadFiltersToParams(parse("min_priority=0")).get("min_priority")).toBe("0");
  });
});
