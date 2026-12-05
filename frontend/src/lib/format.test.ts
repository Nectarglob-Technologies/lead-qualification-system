import { describe, expect, it } from "vitest";

import { exclusionLabel, formatDate, formatDateTime, formatInr, formatPhone, humanize, plural, yesNo } from "./format";

describe("format", () => {
  it("shows plain dates in Indian order without shifting the day", () => {
    expect(formatDate("2026-09-20")).toMatch(/^20 Sep/);
    expect(formatDate("2026-09-20")).toMatch(/2026$/);
    expect(formatDate(null)).toBe("—");
  });
  it("shows timestamps in India time", () => {
    // 18:30 UTC is midnight in India: the next day
    expect(formatDateTime("2026-11-20T18:30:00Z")).toMatch(/^21 Nov 2026/);
    expect(formatDateTime("2026-11-20T18:30:00Z")).toContain("00:00");
  });
  it("formats Indian phones and money", () => {
    expect(formatPhone("+919820145678")).toBe("+91 98201 45678");
    expect(formatPhone("+441234")).toBe("+441234");
    expect(formatInr(100000)).toBe("₹1,00,000");
  });
  it("makes codes readable", () => {
    expect(humanize("active_with_counsellor")).toBe("Active with counsellor");
    expect(humanize("crm_note")).toBe("CRM note");
    expect(humanize("whatsapp")).toBe("WhatsApp");
    expect(exclusionLabel("no_valid_contact")).toBe("No valid phone or email");
    expect(exclusionLabel("something_new")).toBe("Something new");
    expect(yesNo(null)).toBe("Unknown");
    expect(plural(1, "lead")).toBe("1 lead");
    expect(plural(2, "lead")).toBe("2 leads");
  });
});
