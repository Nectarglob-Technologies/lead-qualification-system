import { describe, expect, it } from "vitest";

import { ApiError } from "./client";
import { shouldRetry } from "./queryClient";

describe("shouldRetry", () => {
  it("never retries 4xx answers and retries other problems once", () => {
    const notFound = new ApiError(404, { code: "not_found", message: "x" });
    const network = new ApiError(0, { code: "network", message: "x" });
    expect(shouldRetry(0, notFound)).toBe(false);
    expect(shouldRetry(0, network)).toBe(true);
    expect(shouldRetry(1, network)).toBe(false);
    expect(shouldRetry(0, new Error("boom"))).toBe(true);
  });
});
