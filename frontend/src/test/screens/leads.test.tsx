import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { apiError, mockApi } from "../mockApi";
import { AMIT2_ID, AMIT_ID, lead, leadDetail, page, PRIYA_ID } from "../fixtures";
import { renderApp } from "../render";

const PROGRAMMES = page([{ code: "NVU-OMBA", name: "Online MBA", university: "NVU" }]);

describe("leads list", () => {
  it("lists leads with priority and sends the filters from the address bar", async () => {
    const calls = mockApi({
      "GET /api/v1/leads": { body: page([lead(), lead({ id: AMIT_ID, full_name: "Rahul Sharma", outreach_priority: 50, crm_lead_id: "CRM1004" })]) },
      "GET /api/v1/programmes": { body: PROGRAMMES },
    });
    renderApp("/leads?status=ready&min_priority=40", "manager");
    expect(await screen.findByRole("link", { name: "Priya Sharma" })).toHaveAttribute("href", `/leads/${PRIYA_ID}`);
    expect(screen.getByLabelText("priority 100")).toBeInTheDocument();
    expect(
      within(screen.getByRole("row", { name: /Priya Sharma CRM1001/ })).getByText(
        "+91 98201 45678",
      ),
    ).toBeInTheDocument();
    const request = calls.find((call) => call.path === "/api/v1/leads");
    expect(request?.url.searchParams.get("status")).toBe("ready");
    expect(request?.url.searchParams.get("min_priority")).toBe("40");
    expect(request?.url.searchParams.get("page_size")).toBe("50");
  });

  it("shows the exclusion reason filter only for excluded leads", async () => {
    const calls = mockApi({
      "GET /api/v1/leads": { body: page([lead({ status: "excluded", exclusion_reason: "enrolled", outreach_priority: null })]) },
      "GET /api/v1/programmes": { body: PROGRAMMES },
    });
    renderApp("/leads", "admin");
    const user = userEvent.setup();
    await screen.findByRole("link", { name: "Priya Sharma" });
    expect(screen.queryByLabelText("Reason")).not.toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Status"), "excluded");
    await user.selectOptions(await screen.findByLabelText("Reason"), "enrolled");
    const last = calls.filter((call) => call.path === "/api/v1/leads").at(-1);
    expect(last?.url.searchParams.get("exclusion_reason")).toBe("enrolled");
    expect(screen.getAllByText("Already enrolled").length).toBeGreaterThan(0);
  });

  it("says when nothing matches", async () => {
    mockApi({ "GET /api/v1/leads": { body: page([]) }, "GET /api/v1/programmes": { body: PROGRAMMES } });
    renderApp("/leads?q=zzzz", "admin");
    expect(await screen.findByText("No leads match these filters.")).toBeInTheDocument();
  });
});

describe("lead detail", () => {
  it("shows the priority breakdown, course match and the known answers", async () => {
    mockApi({
      "GET /api/v1/leads/:id": {
        body: leadDetail({
          known_answers: [
            { data_point: "decision_maker", answer: "parent", value_text: null, value_number: null, confidence: 0.7, source: "crm_note" },
            { data_point: "fee_fit", answer: null, value_text: null, value_number: 100000, confidence: 0.7, source: "crm_note" },
          ],
          crm_history: [
            { id: 1, occurred_at: "2026-09-25T00:00:00Z", disposition: "Call back later", counsellor_name: "Anjali", notes: "comparing with NMIMS", extracted: null, import_batch_id: 8 },
          ],
        }),
      },
    });
    renderApp(`/leads/${PRIYA_ID}`, "admin");
    expect(await screen.findByRole("heading", { name: /Priya Sharma/ })).toBeInTheDocument();
    expect(screen.getByText("40 / 40")).toBeInTheDocument();
    expect(screen.getByText("100 / 100")).toBeInTheDocument();
    expect(screen.getByText("send a comparison with the institutes they named")).toBeInTheDocument();
    expect(screen.getByText("₹1,00,000")).toBeInTheDocument();
    expect(screen.getAllByText("to be confirmed by the agent")).toHaveLength(2);
    expect(screen.getByText("comparing with NMIMS")).toBeInTheDocument();
  });

  it("records consent", async () => {
    const calls = mockApi({
      "GET /api/v1/leads/:id": { body: leadDetail() },
      "POST /api/v1/leads/:id/consent": {
        body: leadDetail({
          consents: [{ id: 5, channel: "whatsapp", purpose: "outreach", status: "granted", source: "counsellor", evidence: null, recorded_at: "2026-11-21T06:00:00Z" }],
        }),
      },
    });
    renderApp(`/leads/${PRIYA_ID}`, "admin");
    const user = userEvent.setup();
    await screen.findByRole("heading", { name: /Priya Sharma/ });
    await user.selectOptions(screen.getByLabelText("Channel"), "whatsapp");
    await user.type(screen.getByLabelText("Note (how it was given)"), "said yes on the call");
    await user.click(screen.getByRole("button", { name: "Record consent" }));
    expect(await screen.findByRole("cell", { name: "WhatsApp" })).toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ channel: "whatsapp", status: "granted", note: "said yes on the call" });
  });

  it("queues an email invitation from an approved template", async () => {
    const calls = mockApi({
      "GET /api/v1/leads/:id": { body: leadDetail() },
      "GET /api/v1/templates": {
        body: page([{ id: 3, code: "mba_invite", channel: "email", language: "en", subject: "Your enquiry", body: "Hi", variables: [], provider_template_name: null, dlt_template_id: null, approval_status: "approved", is_active: true, created_at: "2026-11-26T06:00:00Z" }]),
      },
      "POST /api/v1/leads/:id/email-invitation": {
        body: { touchpoint_id: 81, conversation_id: 12, status: "queued", subject: "[Yangpoo #K7Q2X9] Your enquiry", to: "priya.sharma@gmail.com", ref: "K7Q2X9" },
      },
    });
    renderApp(`/leads/${PRIYA_ID}`, "admin");
    const user = userEvent.setup();
    await screen.findByRole("heading", { name: /Priya Sharma/ });
    expect(await screen.findByRole("option", { name: /mba_invite/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send email invitation" }));
    expect(await screen.findByText(/Queued for priya.sharma@gmail.com/)).toBeInTheDocument();
    const post = calls.find((call) => call.method === "POST" && call.path.endsWith("/email-invitation"));
    expect(post?.body).toEqual({ template_code: "mba_invite" });
    const list = calls.find((call) => call.path === "/api/v1/templates");
    expect(list?.url.searchParams.get("channel")).toBe("email");
    expect(list?.url.searchParams.get("approval_status")).toBe("approved");
  });

  it("shows why an invitation was not queued", async () => {
    mockApi({
      "GET /api/v1/leads/:id": { body: leadDetail() },
      "GET /api/v1/templates": {
        body: page([{ id: 3, code: "mba_invite", channel: "email", language: "en", subject: "Your enquiry", body: "Hi", variables: [], provider_template_name: null, dlt_template_id: null, approval_status: "approved", is_active: true, created_at: "2026-11-26T06:00:00Z" }]),
      },
      "POST /api/v1/leads/:id/email-invitation": apiError(400, "bad_request", "Email consent is not recorded: record it on the lead first."),
    });
    renderApp(`/leads/${PRIYA_ID}`, "admin");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Send email invitation" }));
    expect(await screen.findByText(/Email consent is not recorded/)).toBeInTheDocument();
  });

  it("shows an error with its request id", async () => {
    mockApi({ "GET /api/v1/leads/:id": apiError(404, "not_found", "Lead not found.") });
    renderApp(`/leads/${PRIYA_ID}`, "admin");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Lead not found.");
    expect(alert).toHaveTextContent("Request id: req-123");
  });
});

describe("possible duplicates", () => {
  const amit = lead({ id: AMIT_ID, full_name: "Amit Kumar Sinha", city: "Patna", crm_lead_id: "CRM1202" });
  const amit2 = lead({ id: AMIT2_ID, full_name: "Amit Kumar Sinha.", city: "Patna", crm_lead_id: "CRM1203" });

  it("merges after confirming, keeping the chosen lead", async () => {
    const calls = mockApi({
      "GET /api/v1/leads/possible-duplicates": { body: [{ lead: amit, similar: [amit2] }] },
      "POST /api/v1/leads/:id/merge": { body: amit2 },
    });
    renderApp("/duplicates", "manager");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Same person: keep the left" }));
    const confirm = screen.getByRole("group", { name: "Confirm" });
    await user.click(within(confirm).getByRole("button", { name: "Merge" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST")).toBe(true));
    const merge = calls.find((call) => call.method === "POST");
    expect(merge?.path).toBe(`/api/v1/leads/${AMIT2_ID}/merge`);
    expect(merge?.body).toEqual({ into_lead_id: AMIT_ID });
  });

  it("marks two leads as different people", async () => {
    const calls = mockApi({
      "GET /api/v1/leads/possible-duplicates": { body: [{ lead: amit, similar: [amit2] }] },
      "POST /api/v1/leads/:id/not-duplicate": { body: amit },
    });
    renderApp("/duplicates", "admin");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Different people" }));
    await waitFor(() => expect(calls.some((item) => item.method === "POST")).toBe(true));
    const call = calls.find((item) => item.method === "POST");
    expect(call?.path).toBe(`/api/v1/leads/${AMIT_ID}/not-duplicate`);
    expect(call?.body).toEqual({ other_lead_id: AMIT2_ID });
  });
});

describe("do-not-contact list", () => {
  const entry = { id: 3, phone_e164: "+919988012345", email: null, reason: "opted_out", created_at: "2026-11-21T06:00:00Z" };

  it("lets only an admin remove an entry", async () => {
    mockApi({ "GET /api/v1/suppression": { body: page([entry]) } });
    renderApp("/suppression", "manager");
    expect(await screen.findByText("+91 99880 12345")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  it("adds an entry", async () => {
    const calls = mockApi({
      "GET /api/v1/suppression": { body: page([]) },
      "POST /api/v1/suppression": { status: 201, body: entry },
    });
    renderApp("/suppression", "admin");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Phone"), "99880 12345");
    await user.selectOptions(screen.getByLabelText("Reason"), "complaint");
    await user.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST")).toBe(true));
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ phone: "99880 12345", email: null, reason: "complaint" });
  });
});
