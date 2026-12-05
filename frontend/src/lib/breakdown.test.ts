import { describe, expect, it } from "vitest";

import { leadDetail } from "../test/fixtures";
import { breakdownView } from "./breakdown";

describe("breakdownView", () => {
  it("shows Priya's four parts adding up to 100", () => {
    const view = breakdownView(leadDetail().outreach_priority_breakdown);
    expect(view?.total).toBe(100);
    expect(view?.parts.map((part) => [part.key, part.points, part.max])).toEqual([
      ["recency", 40, 40],
      ["source", 25, 25],
      ["disposition", 25, 25],
      ["notes", 10, 10],
    ]);
    expect(view?.parts[3].detail).toBe("comparing: NMIMS");
    expect(view?.firstChannel).toBe("whatsapp");
    expect(view?.course).toEqual({ text: "online mba - hr", programmeCode: "NVU-OMBA", method: "alias", confidence: 0.9 });
  });

  it("shows exclusion reasons for an excluded lead", () => {
    const view = breakdownView({ excluded: ["enrolled", "opted_out"], computed_on: "2026-11-21" });
    expect(view?.excluded).toEqual(["enrolled", "opted_out"]);
    expect(view?.parts).toEqual([]);
  });

  it("survives missing or odd data", () => {
    expect(breakdownView(null)).toBeNull();
    const view = breakdownView({ recency: { points: "x" }, skip_calls: "yes", prefilled: [1, "fee_fit"] });
    expect(view?.parts[0].points).toBe(0);
    expect(view?.skipCalls).toBe(false);
    expect(view?.prefilled).toEqual(["fee_fit"]);
  });

  it("describes a lead with no calls", () => {
    const view = breakdownView({ disposition: { points: 10, group: "none", latest: null } });
    expect(view?.parts[0].detail).toBe("No calls yet");
  });
});
