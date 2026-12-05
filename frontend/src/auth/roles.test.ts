import { describe, expect, it } from "vitest";

import { canUse, homeFor, menuFor, OPERATORS } from "./roles";

describe("roles", () => {
  it("shows the lead screens to admins and managers only", () => {
    expect(menuFor("admin").map((item) => item.path)).toContain("/leads");
    expect(menuFor("manager").map((item) => item.path)).toContain("/imports/new");
    expect(menuFor("counsellor").map((item) => item.path)).toEqual(["/my-leads", "/status", "/account/password"]);
  });
  it("knows nothing about unknown roles", () => {
    expect(menuFor("superuser")).toEqual([]);
    expect(canUse("superuser", OPERATORS)).toBe(false);
  });
  it("sends each role to a screen it can use", () => {
    expect(homeFor("admin")).toBe("/leads");
    expect(homeFor("manager")).toBe("/leads");
    expect(homeFor("counsellor")).toBe("/my-leads");
  });
});
