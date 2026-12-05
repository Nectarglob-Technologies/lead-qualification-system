import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockApi } from "../mockApi";
import { renderApp } from "../render";

const row = {
  assignment_id: 5, lead_id: "l1", full_name: "Asha Rao", phone: "+919800000001", email: null,
  programme_code: "NVU-OMBA", course_enquired: null, tier: "hot", score: 82, status: "with_counsellor",
  counsellor: "Priya Nair", assigned_at: "2026-11-27T06:00:00Z", reason: "language_match",
  sla_due_at: "2026-11-27T08:00:00Z", first_contact_at: null, overdue: true, next_callback_at: null, summary: null,
};
const detail = {
  lead_id: "l1", full_name: "Asha Rao", phone: "+919800000001", email: null, city: "Pune",
  programme_code: "NVU-OMBA", course_enquired: null, status: "with_counsellor", tier: "hot", score: 82,
  score_reason: "Budget confirmed", summary: "Wants the online MBA, can start in January.",
  next_best_action: "call_now", assigned_to: "Priya Nair", sla_due_at: "2026-11-27T08:00:00Z",
  answers: [{ data_point: "budget", label: "Budget", answer: "2-3 lakh", source: "conversation", captured_at: null }],
  messages: [{ id: 1, channel: "whatsapp", direction: "inbound", sender: "student", content: "Can someone call me?", created_at: "2026-11-27T05:59:00Z" }],
  outcomes: [], callbacks: [],
};

describe("my leads", () => {
  it("is a counsellor's home page and shows the overdue lead with its summary", async () => {
    mockApi({
      "GET /api/v1/my-leads": { body: [row] },
      "GET /api/v1/my-leads/:id": { body: detail },
    });
    renderApp("/", "counsellor");
    expect(await screen.findByText("Wants the online MBA, can start in January.")).toBeInTheDocument();
    expect(screen.getByText("Overdue")).toBeInTheDocument();
    expect(screen.getByText("Can someone call me?")).toBeInTheDocument();
    expect(screen.queryByLabelText("Move to")).not.toBeInTheDocument();
  });

  it("lets a counsellor go off shift", async () => {
    const calls = mockApi({
      "GET /api/v1/my-leads": { body: [] },
      "PUT /api/v1/staff/me/availability": { body: { is_available: false } },
    });
    renderApp("/my-leads", "counsellor");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Go off shift" }));
    expect(await screen.findByText("Off shift: no new leads are given to you.")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "PUT")?.body).toEqual({ is_available: false });
  });

  it("records a revisit date and sends only that date", async () => {
    const calls = mockApi({
      "GET /api/v1/my-leads": { body: [row] },
      "GET /api/v1/my-leads/:id": { body: detail },
      "POST /api/v1/leads/:id/outcomes": { status: 201, body: { id: 3, disposition: "revisit_later", lead_status: "nurture", assignment_open: false } },
    });
    renderApp("/my-leads", "counsellor");
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Outcome"), "revisit_later");
    await user.type(screen.getByLabelText("Revisit on"), "2027-01-10");
    await user.type(screen.getByLabelText("Notes"), "Exams until January");
    await user.click(screen.getByRole("button", { name: "Save outcome" }));
    expect(await screen.findByText("Saved. Lead is now Nurture.")).toBeInTheDocument();
    const post = calls.find((call) => call.method === "POST" && call.path === "/api/v1/leads/l1/outcomes");
    expect(post?.body).toMatchObject({ disposition: "revisit_later", revisit_on: "2027-01-10", callback_at: null, notes: "Exams until January" });
  });

  it("lets a manager filter by counsellor and move a lead", async () => {
    const calls = mockApi({
      "GET /api/v1/my-leads": { body: [row] },
      "GET /api/v1/my-leads/:id": { body: detail },
      "GET /api/v1/counsellors": {
        body: [
          { id: "s1", full_name: "Priya Nair", languages: ["en"], programme_codes: [], max_open_leads: 40, open_leads: 12, is_available: true },
          { id: "s2", full_name: "Rahul Mehta", languages: ["hi"], programme_codes: [], max_open_leads: 40, open_leads: 3, is_available: true },
        ],
      },
      "POST /api/v1/leads/:id/assign": { body: { id: 6, lead_id: "l1", staff_id: "s2", counsellor: "Rahul Mehta", reason: "manual", sla_due_at: null } },
    });
    renderApp("/my-leads", "manager");
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Move to"), "s2");
    await user.click(screen.getByRole("button", { name: "Move" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.path === "/api/v1/leads/l1/assign")).toBe(true));
    expect(calls.find((call) => call.path === "/api/v1/leads/l1/assign")?.body).toMatchObject({ staff_id: "s2" });
    await user.selectOptions(screen.getByLabelText("Counsellor"), "s1");
    await waitFor(() => expect(calls.some((call) => call.path === "/api/v1/my-leads" && call.url.searchParams.get("staff_id") === "s1")).toBe(true));
  });
});
