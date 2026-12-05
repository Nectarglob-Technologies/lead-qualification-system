import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { metaText, placeholders, unsupported } from "../../pages/TemplatesPage";
import { mockApi } from "../mockApi";
import { renderApp } from "../render";

const member = {
  id: "s1", full_name: "Priya Nair", email: "priya@yangpoo.in", phone_e164: null, role: "counsellor",
  languages: ["en", "hi"], programme_codes: [], max_open_leads: 40, crm_user_id: null, is_available: true,
  is_active: true, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z", open_leads: 3, free_capacity: 37,
};
const page = (items: unknown[]) => ({ items, total: items.length, page: 1, page_size: 50, pages: 1 });

describe("template helpers", () => {
  it("finds placeholders, flags the ones LQA can't fill, and numbers them for Meta", () => {
    const body = "Hi {{first_name}}, {{programme}} again {{first_name}} {{ offer }}";
    expect(placeholders(body)).toEqual(["first_name", "programme", "offer"]);
    expect(unsupported("whatsapp", null, body)).toEqual(["offer"]);
    expect(unsupported("email", "{{first_name}}", "{{chat_link}}")).toEqual([]);
    expect(metaText("Hi {{first_name}}, about {{programme}}. Bye {{first_name}}")).toBe("Hi {{1}}, about {{2}}. Bye {{1}}");
  });
});

describe("staff page", () => {
  it("lists staff with workload and lets an admin add a counsellor", async () => {
    const calls = mockApi({
      "GET /api/v1/staff": { body: page([member]) },
      "POST /api/v1/staff": { status: 201, body: { ...member, id: "s2", full_name: "Rahul Mehta" } },
    });
    renderApp("/staff", "admin");
    const user = userEvent.setup();
    expect(await screen.findByText("Priya Nair")).toBeInTheDocument();
    expect(screen.getByText("3 / 40")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add a person" }));
    await user.type(screen.getByLabelText("Full name"), "Rahul Mehta");
    await user.type(screen.getByLabelText("Work email"), "rahul@yangpoo.in");
    await user.type(screen.getByLabelText("Temporary password"), "Start-Here-2026!");
    await user.clear(screen.getByLabelText("Languages (comma separated)"));
    await user.type(screen.getByLabelText("Languages (comma separated)"), "hi, en");
    await user.type(screen.getByLabelText("Programmes (blank = all)"), "NVU-OMBA");
    await user.click(screen.getByRole("button", { name: "Add person" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/api/v1/staff")).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({
      full_name: "Rahul Mehta",
      role: "counsellor",
      languages: ["hi", "en"],
      programme_codes: ["NVU-OMBA"],
      password: "Start-Here-2026!",
    });
  });

  it("lets a manager change shifts but not edit", async () => {
    const calls = mockApi({
      "GET /api/v1/staff": { body: page([member]) },
      "PUT /api/v1/staff/:id/availability": { body: { ...member, is_available: false } },
    });
    renderApp("/staff", "manager");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Set off shift: Priya Nair" }));
    await waitFor(() => expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ is_available: false }));
    expect(screen.queryByRole("button", { name: "Add a person" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
  });
});

describe("templates page", () => {
  it("shows the Meta text and records Meta's approval with the template name", async () => {
    const template = {
      id: 7, code: "reconnect_d0", channel: "whatsapp", language: "en", subject: null,
      body: "Hi {{first_name}}, you enquired about {{programme}}.", variables: ["first_name", "programme"],
      provider_template_name: null, dlt_template_id: null, approval_status: "submitted", is_active: true, created_at: "2026-11-01T00:00:00Z",
    };
    const calls = mockApi({
      "GET /api/v1/templates": { body: page([template]) },
      "POST /api/v1/templates/:id/approve": { body: { ...template, approval_status: "approved", provider_template_name: "reconnect_d0" } },
    });
    renderApp("/templates", "admin");
    const user = userEvent.setup();
    const card = await screen.findByRole("article", { name: "Template reconnect_d0 en" });
    expect(within(card).getByText("Hi {{1}}, you enquired about {{2}}.")).toBeInTheDocument();
    await user.click(within(card).getByRole("button", { name: "Meta approved it" }));
    await waitFor(() =>
      expect(calls.find((c) => c.path === "/api/v1/templates/7/approve")?.body).toEqual({ provider_template_name: "reconnect_d0" }),
    );
  });

  it("warns about placeholders LQA can't fill", async () => {
    mockApi({
      "GET /api/v1/templates": {
        body: page([{ id: 8, code: "nudge_d1", channel: "whatsapp", language: "en", subject: null, body: "{{offer}} closes {{offer_deadline}}",
          variables: ["offer", "offer_deadline"], provider_template_name: null, dlt_template_id: null, approval_status: "draft", is_active: true, created_at: "2026-11-01T00:00:00Z" }]),
      },
    });
    renderApp("/templates", "admin");
    expect(await screen.findByText(/Uses \{\{offer\}\}, \{\{offer_deadline\}\}/)).toBeInTheDocument();
  });
});

describe("reports page", () => {
  it("shows the funnel with percentages", async () => {
    const funnel = { arrived: 200, contacted: 150, replied: 60, qualified: 30, with_counsellor: 25, enrolled: 5 };
    mockApi({
      "GET /api/v1/reports/summary": {
        body: { since: "", until: "", funnel, by_source: [{ source: "Facebook", ...funnel }], by_tier: { hot: 10 },
          counsellors: [], campaigns: [], outcomes: {} },
      },
    });
    renderApp("/reports", "manager");
    expect((await screen.findAllByText("Hot or Warm")).length).toBe(2);
    expect(screen.getAllByText("15%").length).toBeGreaterThan(0);
    expect(screen.getByText("Facebook")).toBeInTheDocument();
  });
});
