import { describe, expect, it } from "vitest";

import { breakdownOf, overrideLines, points, signed, tierLabel, triggerLabel, weightedLine } from "./scores";

describe("scores helpers", () => {
  it("labels tiers and triggers", () => {
    expect(tierLabel("hot")).toBe("Hot");
    expect(tierLabel(null)).toBe("Not scored");
    expect(triggerLabel("config_change")).toBe("rescore (new version)");
    expect(triggerLabel("silence")).toBe("Silence");
  });

  it("formats points", () => {
    expect(points(62.25)).toBe("62.25");
    expect(points(95)).toBe("95");
    expect(points(null)).toBe("—");
    expect(signed(5)).toBe("+5");
    expect(signed(-10)).toBe("-10");
    expect(signed(0)).toBe("0");
    expect(weightedLine(85, 0.25)).toBe("25% of 85 = 21.25");
  });

  it("lists the overrides that changed the tier", () => {
    const breakdown = breakdownOf({
      overrides: [
        { code: "far_timeline", description: "Planned start more than 12 months away", effect: "max_tier", tier: "nurture", from: "warm", to: "nurture", changed: true },
        { code: "callback_request", description: "Callback", effect: "min_tier", tier: "hot", from: "hot", to: "hot", changed: false },
        { code: "opt_out", description: "Said stop", effect: "close", tier: null, from: "cold", to: "cold", changed: true },
      ],
    });
    expect(overrideLines(breakdown)).toEqual(["Planned start more than 12 months away: Warm → Nurture", "Said stop"]);
    expect(overrideLines(breakdownOf(null))).toEqual([]);
  });
});
