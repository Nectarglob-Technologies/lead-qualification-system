import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { page } from "../fixtures";
import { mockApi } from "../mockApi";
import { renderApp } from "../render";

const campaign = {
  id: 7, name: "January MBA", description: null, cadence_id: 1, segment_filter: { programme_code: ["NVU-OMBA"] },
  is_pilot: false, control_group_pct: 0, daily_lead_limit: 100, status: "draft", starts_at: null, ends_at: null,
  created_at: "2026-11-27T06:00:00Z",
};
const stats = { enrolled: 0, control_group: 0, active: 0, completed: 0, stopped: 0, replied: 0, stop_reasons: {}, messages: {}, tiers: {} };

describe("campaigns", () => {
  it("shows what blocks a launch and keeps Launch disabled", async () => {
    mockApi({
      "GET /api/v1/campaigns": { body: page([campaign]) },
      "GET /api/v1/campaigns/:id/detail": {
        body: { campaign, stats, launch_problems: ["step 1: no approved whatsapp template 'mba_first_touch'"], enrollments: [] },
      },
    });
    renderApp("/campaigns", "admin");
    expect(await screen.findByText(/no approved whatsapp template/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Launch" })).toBeDisabled();
  });

  it("launches a ready draft and shows the counts", async () => {
    const calls = mockApi({
      "GET /api/v1/campaigns": { body: page([campaign]) },
      "GET /api/v1/campaigns/:id/detail": { body: { campaign, stats, launch_problems: [], enrollments: [] } },
      "POST /api/v1/campaigns/:id/launch": {
        body: {
          campaign: { ...campaign, status: "running", starts_at: "2026-11-27T07:00:00Z" },
          stats: { ...stats, enrolled: 12, active: 10, replied: 2, messages: { sent: 9 }, tiers: { warm: 3 } },
          launch_problems: [],
          enrollments: [
            { id: 1, lead_id: "l1", lead_name: "Asha Rao", lead_tier: "warm", current_step: 1, status: "stopped", stop_reason: "replied", enrolled_at: "2026-11-27T07:00:00Z", next_step_at: null, completed_at: null },
          ],
        },
      },
    });
    renderApp("/campaigns", "admin");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Launch" }));
    expect(await screen.findByText("Asha Rao")).toBeInTheDocument();
    expect(screen.getByText("Stopped (Replied)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText("Running").length).toBeGreaterThan(0));
    expect(calls.some((call) => call.method === "POST" && call.path === "/api/v1/campaigns/7/launch")).toBe(true);
  });

  it("creates a draft with the segment from the form", async () => {
    const calls = mockApi({
      "GET /api/v1/campaigns": { body: page([]) },
      "GET /api/v1/cadences": { body: [{ id: 1, name: "Default 7-day", is_default: true, is_active: true, steps: [{ step_no: 1, day_offset: 0, channel: "whatsapp", template_code: "mba_first_touch" }] }] },
      "POST /api/v1/campaigns": { body: { ...campaign, id: 9, name: "Facebook leads" } },
      "GET /api/v1/campaigns/:id/detail": { body: { campaign: { ...campaign, id: 9, name: "Facebook leads" }, stats, launch_problems: [], enrollments: [] } },
    });
    renderApp("/campaigns", "admin");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "New campaign" }));
    await user.type(screen.getByLabelText("Name"), "Facebook leads");
    await user.type(screen.getByLabelText(/Lead sources/), "facebook, instagram");
    await user.type(screen.getByLabelText("Lowest outreach priority"), "40");
    await user.click(screen.getByRole("button", { name: "Create draft" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.path === "/api/v1/campaigns")).toBe(true));
    const post = calls.find((call) => call.method === "POST" && call.path === "/api/v1/campaigns");
    expect(post?.body).toMatchObject({
      name: "Facebook leads",
      cadence_id: null,
      segment_filter: { lead_source: ["facebook", "instagram"], min_priority: 40 },
      is_pilot: false,
      control_group_pct: 0,
      daily_lead_limit: 100,
    });
  });

  it("is not in a counsellor's menu", async () => {
    mockApi({ "GET /health": { body: { status: "ok", checks: {}, app: "LQ", version: "0.1.0", environment: "development", migration_version: "0006" } } });
    renderApp("/status", "counsellor");
    const menu = await screen.findByRole("navigation", { name: "Main" });
    expect(menu).not.toHaveTextContent("Campaigns");
  });
});
