import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ChatMessage, ConsoleView } from "../../api/types";
import { apiError, mockApi } from "../mockApi";
import { lead, page } from "../fixtures";
import { renderApp } from "../render";

const TEST_ID = "55555555-5555-4555-8555-555555555555";
const NEW_ID = "66666666-6666-4666-8666-666666666666";

function agent(id: number, content: string, quick: string[] = [], sources: ChatMessage["sources"] = []): ChatMessage {
  return { id, direction: "outbound", sender: "agent", content_type: "text", content, quick_replies: quick, sources, language: "en", created_at: "2026-11-24T08:00:00Z", understood: null };
}

function student(id: number, content: string, understood: ChatMessage["understood"] = null): ChatMessage {
  return { id, direction: "inbound", sender: "student", content_type: "text", content, quick_replies: [], sources: [], language: "en", created_at: "2026-11-24T08:01:00Z", understood };
}

const OPENING = agent(1, "Hi Rahul, this is Yangpoo's admissions assistant (an AI).", ["Yes, still interested", "Not right now", "Stop messages"]);

function view(overrides: Partial<ConsoleView> = {}, messages: ChatMessage[] = [OPENING], id = TEST_ID): ConsoleView {
  return {
    lead: {
      id,
      crm_lead_id: "CONSOLE-CRM1004-20261124-1318-ab12",
      full_name: "Rahul Sharma (test)",
      programme_code: "NVU-OMBA",
      preferred_language: null,
      status: "in_outreach",
      close_reason: null,
      exclusion_reason: null,
      created_at: "2026-11-24T08:00:00Z",
      archived: false,
      stage: "opening",
      conversation_id: 9,
      conversation_status: "open",
    },
    conversation: {
      id: 9,
      lead: { id, full_name: "Rahul Sharma (test)", status: "in_outreach", close_reason: null, programme_code: "NVU-OMBA", do_not_contact: false },
      channel: "webchat",
      status: "open",
      started_at: "2026-11-24T08:00:00Z",
      last_message_at: null,
      state: {},
      messages,
    },
    state: { stage: "opening", turns: 0 },
    handover: null,
    answers: [],
    missing_required: [{ data_point: "fee_fit", label: "Fee comfort" }],
    eligibility: [],
    objections: [],
    consents: [],
    start: { template_lead_id: "x", copy_answers: false },
    ai: { provider: "fake", ai_on: false, kb_answers: false, note: "AI off (fake): rules only. Questions are noted for the counsellor." },
    analysis: null,
    analyses: 0,
    ...overrides,
  };
}

const AFTER_ANSWER = view(
  {
    state: { stage: "asking", turns: 2, current: "course_clarity", eligibility: { outcome: "eligible", summary: "Graduate meets Graduate" } },
    answers: [
      { data_point: "highest_qualification", label: "Highest qualification", dimension: "eligibility", required: true, option: "graduate", value: "Graduate", value_text: "B.Com", value_number: null, source: "conversation", confirmed: true, confidence: 0.95, message_id: 4, captured_at: "2026-11-24T08:02:00Z" },
      { data_point: "decision_maker", label: "Who decides", dimension: "authority", required: true, option: "parents", value: "Parents decide", value_text: null, value_number: null, source: "crm_note", confirmed: false, confidence: 0.7, message_id: null, captured_at: "2026-11-24T08:00:00Z" },
    ],
    eligibility: [
      { programme_code: "NVU-OMBA", programme_name: "Online MBA", is_lead_programme: true, status: "eligible", checked_by: "rules_engine", reasons: [{ rule: "graduation_pct", outcome: "pass", required: 50, actual: 64, note: "Graduation 64% meets the 50% minimum" }], checked_at: "2026-11-24T08:02:00Z" },
    ],
    objections: [{ kind: "fees", phrase: "too expensive", detected_by: "rules", repeated: false, message_id: 6, at: "2026-11-24T08:03:00Z" }],
  },
  [
    OPENING,
    student(2, "Yes, still interested", { answers: [] }),
    agent(3, "Got it. What is your highest qualification?", ["12th", "Graduate", "Postgraduate", "Diploma"]),
    student(4, "B.Com 2019, 64%", { answers: [{ data_point: "highest_qualification", option: "graduate", number: null, text: "B.Com", confidence: 0.95, how: "rules" }] }),
    agent(5, "Great, thank you. Which programme and specialisation are you interested in?"),
    student(6, "What is the fee?", { intent: "question", answers: [], knowledge: { status: "off", sources: [], reason: "no AI (AI_PROVIDER=fake)" } }),
    agent(7, "Good question. I've noted it for your counsellor."),
  ],
);

describe("test console", () => {
  it("is in the menu for managers and says nothing is sent", async () => {
    mockApi({ "GET /api/v1/console/test-leads": { body: [] } });
    renderApp("/console", "manager");
    expect(await screen.findByRole("link", { name: "Test console" })).toBeInTheDocument();
    expect(screen.getByRole("note")).toHaveTextContent("nothing is sent to any student");
  });

  it("copies a lead and opens the chat", async () => {
    const calls = mockApi({
      "GET /api/v1/console/test-leads": { body: [] },
      "GET /api/v1/leads": { body: page([lead({ id: "77777777-7777-4777-8777-777777777777", full_name: "Rahul Sharma", crm_lead_id: "CRM1004", programme_code: "NVU-OMBA" })]) },
      "POST /api/v1/console/test-leads": { status: 201, body: view() },
      "GET /api/v1/console/test-leads/:id": { body: view() },
    });
    renderApp("/console", "admin");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Find a lead (name or CRM id)"), "CRM1004");
    await user.click(await screen.findByRole("button", { name: "Rahul Sharma" }));
    await user.click(screen.getByLabelText("Copy CRM-note answers (the agent confirms them)"));
    await user.click(screen.getByRole("button", { name: "Create and start chat" }));
    expect(await screen.findByText(/this is Yangpoo's admissions assistant/)).toBeInTheDocument();
    const created = calls.find((call) => call.method === "POST" && call.path === "/api/v1/console/test-leads");
    expect(created?.body).toEqual({ template_lead_id: "77777777-7777-4777-8777-777777777777", copy_answers: true, preferred_language: null });
    expect(screen.getByRole("note")).toHaveTextContent("AI off (fake)");
  });

  it("sends a quick reply and shows what the agent understood", async () => {
    const calls = mockApi({
      "GET /api/v1/console/test-leads": { body: [view().lead] },
      "GET /api/v1/console/test-leads/:id": { body: view() },
      "POST /api/v1/console/test-leads/:id/messages": { body: { replies: [], detail: {}, view: AFTER_ANSWER } },
    });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    const buttons = await screen.findByRole("group", { name: "Quick replies" });
    await user.click(within(buttons).getByRole("button", { name: "Yes, still interested" }));
    expect(await screen.findByText(/Highest qualification = Graduate \(rules, 95%\)/)).toBeInTheDocument();
    const sent = calls.find((call) => call.method === "POST" && call.path.endsWith("/messages"));
    expect(sent?.body).toEqual({ quick_reply: "Yes, still interested" });

    await user.click(screen.getByRole("tab", { name: /Answers/ }));
    expect(screen.getByText("Still needed: Fee comfort")).toBeInTheDocument();
    expect(screen.getByText("not confirmed")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Eligibility" }));
    expect(screen.getByText("Graduation pct – Pass: Graduation 64% meets the 50% minimum")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /Objections/ }));
    expect(screen.getByText("too expensive")).toBeInTheDocument();
  });

  it("previews knowledge-base passages for a noted question without AI", async () => {
    const calls = mockApi({
      "GET /api/v1/console/test-leads": { body: [AFTER_ANSWER.lead] },
      "GET /api/v1/console/test-leads/:id": { body: AFTER_ANSWER },
      "POST /api/v1/knowledge/search": {
        body: { query: "What is the fee?", words: "fee", mode: "words", embedding_model: "fake:fake", programme_code: "NVU-OMBA", warnings: [], results: [
          { rank: 1, score: 0.5, chunk_id: 101, document_id: 1, title: "Online MBA fee sheet", section: "Fees", page_no: 1, content: "Total fee Rs 1,60,000.", programme_code: "NVU-OMBA", language: "en", valid_until: null },
        ] },
      },
    });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: /Knowledge/ }));
    expect(screen.getByText("AI off (fake): noted for the counsellor")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show passages" }));
    const passages = await screen.findByRole("list", { name: "Passages found" });
    expect(passages).toHaveTextContent("Online MBA fee sheet – Fees: Total fee Rs 1,60,000.");
    const search = calls.find((call) => call.path === "/api/v1/knowledge/search");
    expect(search?.body).toEqual({ query: "What is the fee?", programme_code: "NVU-OMBA", limit: 4 });
  });

  it("shows the handover note", async () => {
    const handed = view({
      state: { stage: "handover", turns: 5 },
      handover: { reason: "asked_for_person", note: { reason: "asked_for_person", reason_text: "The student asked to talk to a person", programme: "Online MBA", preferred_time: "After 7 pm", answers: { "Highest qualification": "Graduate" }, open_questions: ["Is there a hostel?"], objections: ["fees"], eligibility: "eligible", qualified: false, student_messages: 5 } },
    });
    mockApi({ "GET /api/v1/console/test-leads": { body: [handed.lead] }, "GET /api/v1/console/test-leads/:id": { body: handed } });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: /Handover/ }));
    const panel = screen.getByRole("tabpanel");
    expect(panel).toHaveTextContent("The student asked to talk to a person");
    expect(panel).toHaveTextContent("After 7 pm");
    expect(panel).toHaveTextContent("Highest qualification: Graduate");
    expect(panel).toHaveTextContent("Is there a hostel?");
  });

  it("disables the input when the chat is closed and resets to a fresh copy", async () => {
    const closed = view({ state: { stage: "closed", closed_reason: "opted_out" } });
    closed.lead.status = "closed";
    const fresh = view({}, [OPENING], NEW_ID);
    const calls = mockApi({
      "GET /api/v1/console/test-leads": { body: [closed.lead] },
      "GET /api/v1/console/test-leads/:id": ({ path }) => ({ body: path.endsWith(NEW_ID) ? fresh : closed }),
      "POST /api/v1/console/test-leads/:id/reset": { status: 201, body: fresh },
    });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    await waitFor(() =>
      expect(screen.getAllByText(/The student said stop \(opted out\)/).length).toBeGreaterThan(0),
    );
    expect(screen.getByLabelText("Student message")).toBeDisabled();
    expect(screen.queryByRole("group", { name: "Quick replies" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reset" }));
    await user.click(within(screen.getByRole("group", { name: "Confirm" })).getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(calls.some((call) => call.path === `/api/v1/console/test-leads/${TEST_ID}/reset`)).toBe(true));
    await waitFor(() => expect(screen.getByLabelText("Student message")).toBeEnabled());
  });

  it("shows the analysis and runs it on demand", async () => {
    const analysed = view({
      analyses: 1,
      analysis: {
        id: 31, conversation_id: 9, created_at: "2026-11-24T09:00:00Z", method: "ai", trigger: "manual", ai: "used",
        model: "gpt-4o-mini", prompt: "conversation_analysis@1",
        summary: "Rahul has a B.Com (64%) and wants the Online MBA; his company will pay.",
        sentiment: "positive",
        objections: [{ kind: "fees", resolved: true, note: "chose EMI", by: "ai" }],
        next_best_action: "call_at_preferred_time", next_best_action_label: "Call at the student's preferred time",
        key_facts: ["my company will pay for it"],
        answers_saved: [{ data_point: "funding_source", option: "employer", number: null, text: "my company will pay for it", confidence: 0.85, how: "ai", message_id: 6 }],
        dropped: ["key fact: not the student's words ('I was promised a discount')"],
        cost_inr: 0.12,
      },
    });
    const calls = mockApi({
      "GET /api/v1/console/test-leads": { body: [view().lead] },
      "GET /api/v1/console/test-leads/:id": { body: view() },
      "POST /api/v1/console/test-leads/:id/analyse": { body: analysed },
    });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Summary" }));
    expect(screen.getByText(/No analysis yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Analyse now" }));
    expect(await screen.findByText("Rahul has a B.Com (64%) and wants the Online MBA; his company will pay.")).toBeInTheDocument();
    const panel = screen.getByRole("tabpanel");
    expect(panel).toHaveTextContent("Positive");
    expect(panel).toHaveTextContent("Call at the student's preferred time");
    expect(panel).toHaveTextContent("Fees resolved");
    expect(panel).toHaveTextContent("Funding source: Employer (“my company will pay for it”)");
    expect(panel).toHaveTextContent("Removed by the checks (1)");
    expect(calls.some((call) => call.method === "POST" && call.path.endsWith("/analyse"))).toBe(true);
  });

  it("shows the score breakdown and scores on demand", async () => {
    const scored = view({
      lead: { ...view().lead, current_score: 62, current_tier: "nurture" },
      scores: [
        {
          id: 41, lead_id: TEST_ID, config_id: 1, version_label: "v1", trigger: "manual",
          budget_score: 95, authority_score: 100, need_score: 60, timeline_score: 10, bant_score: 62.25,
          engagement_adj: 0, final_score: 62, tier_calculated: "warm", tier_final: "nurture",
          overrides_applied: ["far_timeline"],
          reason: "BANT 62.25 (B 95 A 100 N 60 T 10); override: Planned start more than 12 months away -> nurture; final 62 nurture",
          created_at: "2026-11-24T09:05:00Z",
          breakdown: {
            version: "v1",
            weights: { budget: 0.25, authority: 0.15, need: 0.35, timeline: 0.25 },
            dimensions: {
              budget: { score: 95, earned: 95, max: 100, items: [
                { data_point: "fee_fit", label: "Fee comfort", answer: "Can pay the full fee", option: "full_fee", points: 70, max_points: 70 },
                { data_point: "funding_source", label: "Funding source", answer: "Self-funded", option: "self", points: 25, max_points: 30 },
              ] },
              authority: { score: 100, earned: 100, max: 100, items: [] },
              need: { score: 60, earned: 60, max: 100, items: [
                { data_point: "next_step_request", label: "Next step asked for", answer: null, option: null, points: 0, max_points: 40 },
              ] },
              timeline: { score: 10, earned: 10, max: 100, items: [] },
            },
            bant: 62.25, engagement: 0, engagement_rules: [], final: 62,
            tier_calculated: "warm", tier_final: "nurture",
            overrides: [{ code: "far_timeline", description: "Planned start more than 12 months away", effect: "max_tier", tier: "nurture", from: "warm", to: "nurture", changed: true }],
            disqualified: [],
          },
        },
      ],
    });
    const calls = mockApi({
      "GET /api/v1/console/test-leads": { body: [view().lead] },
      "GET /api/v1/console/test-leads/:id": { body: view() },
      "POST /api/v1/console/test-leads/:id/score": { body: scored },
    });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    await user.click(await screen.findByRole("tab", { name: "Score" }));
    expect(screen.getByText(/Not scored yet/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Score now" }));
    const panel = await screen.findByRole("tabpanel");
    await waitFor(() => expect(panel).toHaveTextContent("Nurture 62"));
    expect(panel).toHaveTextContent("calculated Warm, changed by a rule");
    expect(panel).toHaveTextContent("Fee comfort: Can pay the full fee (70 of 70)");
    expect(panel).toHaveTextContent("Next step asked for: not answered (0 of 40)");
    expect(panel).toHaveTextContent("25% of 95 = 23.75");
    expect(panel).toHaveTextContent("62.25");
    expect(panel).toHaveTextContent("No engagement rule applies");
    expect(panel).toHaveTextContent("Planned start more than 12 months away: Warm → Nurture");
    expect(screen.getByRole("tab", { name: "Score (Nurture)" })).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST" && call.path.endsWith("/score"))).toBe(true);
  });

  it("shows an error when a message is refused", async () => {
    mockApi({
      "GET /api/v1/console/test-leads": { body: [] },
      "GET /api/v1/console/test-leads/:id": { body: view() },
      "POST /api/v1/console/test-leads/:id/messages": apiError(400, "bad_request", "Only test leads made in the test console can be used here, never real leads."),
    });
    renderApp(`/console?lead=${TEST_ID}`, "manager");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Student message"), "hello");
    await user.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("never real leads");
  });
});
