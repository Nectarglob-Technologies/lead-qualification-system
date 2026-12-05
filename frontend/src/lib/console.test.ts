import { describe, expect, it } from "vitest";

import type { ChatMessage, ConsoleView } from "../api/types";
import {
  chatOpen,
  closeReasonLabel,
  currentQuickReplies,
  knowledgeEntries,
  reasonText,
  savedAnswerLine,
  stageLabel,
  understoodLine,
} from "./console";

function message(overrides: Partial<ChatMessage>): ChatMessage {
  return {
    id: 1,
    direction: "outbound",
    sender: "agent",
    content_type: "text",
    content: "Hi",
    quick_replies: [],
    sources: [],
    language: "en",
    created_at: "2026-11-24T08:00:00Z",
    understood: null,
    ...overrides,
  };
}

function view(overrides: Partial<ConsoleView> = {}, messages: ChatMessage[] = []): ConsoleView {
  return {
    lead: {
      id: "l1",
      crm_lead_id: "CONSOLE-CRM1004-1",
      full_name: "Rahul Sharma (test)",
      programme_code: "NVU-OMBA",
      preferred_language: null,
      status: "engaged",
      close_reason: null,
      exclusion_reason: null,
      created_at: "2026-11-24T08:00:00Z",
      archived: false,
    },
    conversation: {
      id: 9,
      lead: { id: "l1", full_name: "Rahul", status: "engaged", close_reason: null, programme_code: null, do_not_contact: false },
      channel: "webchat",
      status: "open",
      started_at: "2026-11-24T08:00:00Z",
      last_message_at: null,
      state: {},
      messages,
    },
    state: { stage: "asking" },
    handover: null,
    answers: [],
    missing_required: [],
    eligibility: [],
    objections: [],
    consents: [],
    start: {},
    ai: { provider: "fake", ai_on: false, kb_answers: false, note: "AI off" },
    analysis: null,
    analyses: 0,
    ...overrides,
  };
}

describe("console helpers", () => {
  it("describes what the agent understood", () => {
    expect(
      understoodLine({
        signal: null,
        answers: [
          { data_point: "highest_qualification", option: "graduate", number: null, text: "B.Com", confidence: 1, how: "quick_reply" },
          { data_point: "graduation_pct", option: null, number: 64, text: "64%", confidence: 0.95, how: "rules" },
        ],
        ai: "not_needed",
      }),
    ).toBe("Highest qualification = Graduate (button, 100%); Graduation pct = 64 (rules, 95%)");
    expect(understoodLine({ signal: "stop", answers: [] })).toBe("signal: Stop");
    expect(understoodLine({ answers: [], objection: "fees", ai: "off" })).toBe("concern: Fees; AI: off");
    expect(understoodLine({ answers: [] })).toBe("nothing understood");
    expect(understoodLine(null)).toBe("");
  });

  it("labels stages and close reasons", () => {
    expect(stageLabel("handover")).toBe("Handed over to a counsellor");
    expect(stageLabel(undefined)).toBe("Not started");
    expect(closeReasonLabel("opted_out")).toBe("The student said stop (opted out)");
  });

  it("collects the knowledge-base lookups with the sources of the reply", () => {
    const messages = [
      message({ id: 1, content: "Hi" }),
      message({
        id: 2,
        sender: "student",
        content: "What is the fee?",
        understood: { intent: "question", knowledge: { status: "answered", sources: [], reason: null } },
      }),
      message({ id: 3, content: "The fee is...", sources: [{ chunk_id: 101, document_id: 1, title: "Fee sheet" }] }),
      message({ id: 4, sender: "student", content: "B.Com", understood: { answers: [] } }),
    ];
    expect(knowledgeEntries(messages)).toEqual([
      { messageId: 2, question: "What is the fee?", status: "answered", reason: null, sources: [{ chunk_id: 101, document_id: 1, title: "Fee sheet" }] },
    ]);
  });

  it("shows quick replies only for the last agent message of an open chat", () => {
    const agent = message({ id: 5, quick_replies: ["Yes", "No"] });
    expect(currentQuickReplies(view({}, [agent]))).toEqual(["Yes", "No"]);
    expect(currentQuickReplies(view({}, [agent, message({ id: 6, sender: "student" })]))).toEqual([]);
    expect(currentQuickReplies(view({ state: { stage: "closed" } }, [agent]))).toEqual([]);
  });

  it("knows when the student can still write", () => {
    expect(chatOpen(view())).toBe(true);
    expect(chatOpen(view({ state: { stage: "closed" } }))).toBe(false);
    expect(chatOpen(view({ conversation: null }))).toBe(false);
    const archived = view();
    archived.lead.archived = true;
    expect(chatOpen(archived)).toBe(false);
  });

  it("explains an eligibility check", () => {
    expect(reasonText({ rule: "graduation_pct", outcome: "fail", required: 50, actual: 45, note: "Graduation 45% is below the 50% minimum" })).toBe(
      "Graduation pct – Fail: Graduation 45% is below the 50% minimum",
    );
    expect(reasonText({ rule: "qualification", outcome: "missing", required: "graduate", actual: null, note: null })).toBe(
      "Qualification – Missing (needs graduate, has —)",
    );
    expect(reasonText("plain text")).toBe("plain text");
  });

  it("describes an answer the analysis filled", () => {
    expect(savedAnswerLine({ data_point: "funding_source", option: "employer", text: "my company will pay" })).toBe(
      "Funding source: Employer (“my company will pay”)",
    );
    expect(savedAnswerLine({ data_point: "preferred_contact_time", option: null, text: "after 7 pm" })).toBe(
      "Preferred contact time: After 7 pm",
    );
  });
});
