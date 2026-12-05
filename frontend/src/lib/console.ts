// Helpers for the test console (Step 18): turn the agent's data into short, readable lines.
import type { ChatMessage, ConsoleView, JsonObject, KnowledgeSource, Understood } from "../api/types";
import { humanize } from "./format";

export const STAGE_LABELS: Record<string, string> = {
  opening: "Opening sent, waiting for the first reply",
  asking: "Asking questions",
  confirm_stop: "Checking whether the student wants to stop",
  offer: "Offered another programme",
  paused: "Paused (\"not right now\")",
  handover: "Handed over to a counsellor",
  done: "All questions asked",
  closed: "Closed",
};

export const CLOSE_REASONS: Record<string, string> = {
  opted_out: "The student said stop (opted out)",
  wrong_number: "Wrong number",
  not_interested: "Not interested",
  enrolled_elsewhere: "Already enrolled elsewhere",
  not_eligible: "Not eligible for any programme",
  declined_offer: "Said no to the other programme offered",
};

const SOURCE_LABELS: Record<string, string> = {
  conversation: "Chat",
  crm_note: "CRM note",
  crm_import: "CRM import",
  counsellor: "Counsellor",
  call: "Call",
};

const HOW_LABELS: Record<string, string> = {
  quick_reply: "button",
  rules: "rules",
  ai: "AI",
  confirmed: "confirmed",
  skipped: "not answered",
};

export const KNOWLEDGE_LABELS: Record<string, string> = {
  answered: "Answered from the knowledge base",
  no_answer: "Not in the knowledge base",
  blocked: "AI answer blocked by the checks",
  failed: "AI call failed",
  off: "AI off (fake): noted for the counsellor",
  skipped: "AI call limit reached for this message",
};

export function stageLabel(stage: unknown): string {
  return typeof stage === "string" ? (STAGE_LABELS[stage] ?? humanize(stage)) : "Not started";
}

export function closeReasonLabel(reason: unknown): string {
  return typeof reason === "string" ? (CLOSE_REASONS[reason] ?? humanize(reason)) : "";
}

export function sourceLabel(source: string): string {
  return SOURCE_LABELS[source] ?? humanize(source);
}

export function howLabel(how: string): string {
  return HOW_LABELS[how] ?? humanize(how);
}

export function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? "" : `${Math.round(value * 100)}%`;
}

function answerValue(answer: { option: string | null; number: number | null; text: string | null }): string {
  if (answer.option) return humanize(answer.option);
  if (answer.number !== null && answer.number !== undefined) return String(answer.number);
  return answer.text ?? "";
}

/** "Highest qualification = Graduate (button, 100%); graduation pct = 64 (rules, 95%)". */
export function understoodLine(raw: JsonObject | null | undefined): string {
  if (!raw) return "";
  const understood = raw as unknown as Understood;
  const parts: string[] = [];
  if (understood.signal) parts.push(`signal: ${humanize(understood.signal)}`);
  for (const answer of understood.answers ?? []) {
    parts.push(
      `${humanize(answer.data_point)} = ${answerValue(answer)} (${howLabel(answer.how)}, ${percent(answer.confidence)})`,
    );
  }
  if (understood.objection) parts.push(`concern: ${humanize(understood.objection)}`);
  if (understood.intent === "question" && understood.knowledge) {
    parts.push(`question: ${KNOWLEDGE_LABELS[understood.knowledge.status] ?? understood.knowledge.status}`);
  }
  if (understood.ai && understood.ai !== "not_needed") parts.push(`AI: ${understood.ai}`);
  if (!parts.length) parts.push("nothing understood");
  return parts.join("; ");
}

export function messageSources(message: ChatMessage): KnowledgeSource[] {
  return (message.sources ?? []) as unknown as KnowledgeSource[];
}

export interface KnowledgeEntry {
  messageId: number;
  question: string;
  status: string;
  reason: string | null;
  sources: KnowledgeSource[];
}

/** Every student message where the agent looked in the knowledge base, oldest first. */
export function knowledgeEntries(messages: ChatMessage[]): KnowledgeEntry[] {
  const entries: KnowledgeEntry[] = [];
  messages.forEach((message, index) => {
    const knowledge = (message.understood as unknown as Understood | null | undefined)?.knowledge;
    if (message.sender !== "student" || !knowledge) return;
    const reply = messages.slice(index + 1).find((next) => next.sender === "agent");
    entries.push({
      messageId: message.id,
      question: message.content ?? "",
      status: knowledge.status,
      reason: knowledge.reason,
      sources: reply ? messageSources(reply) : [],
    });
  });
  return entries;
}

/** The quick-reply buttons to show: those of the last agent message, while the chat is open. */
export function currentQuickReplies(view: ConsoleView | undefined): string[] {
  const messages = view?.conversation?.messages ?? [];
  const last = messages.at(-1);
  if (!last || last.sender !== "agent" || !chatOpen(view)) return [];
  return last.quick_replies ?? [];
}

/** Whether the student can still write: the conversation exists, is open and not closed. */
export function chatOpen(view: ConsoleView | undefined): boolean {
  if (!view?.conversation || view.lead.archived) return false;
  return view.conversation.status === "open" && view.state.stage !== "closed";
}

/** One eligibility check: "Graduation pct – pass: Graduation 64% meets the 50% minimum". */
export function reasonText(reason: unknown): string {
  if (typeof reason === "string") return reason;
  if (reason && typeof reason === "object") {
    const item = reason as JsonObject;
    const head = `${humanize(String(item.rule ?? "check"))} – ${humanize(String(item.outcome ?? ""))}`;
    if (typeof item.note === "string" && item.note) return `${head}: ${item.note}`;
    if (item.required !== undefined && item.required !== null) {
      return `${head} (needs ${String(item.required)}, has ${item.actual === null || item.actual === undefined ? "—" : String(item.actual)})`;
    }
    return head;
  }
  return JSON.stringify(reason);
}

export function listOf(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => String(item)) : [];
}

export const SENTIMENT_LABELS: Record<string, string> = {
  positive: "Positive",
  neutral: "Neutral",
  negative: "Negative",
  opt_out: "Opted out",
};

/** "Answer funding source: employer (quote: “my company will pay”)". */
export function savedAnswerLine(answer: JsonObject): string {
  const value = answer.option ?? answer.number ?? answer.text ?? "";
  const quote = typeof answer.text === "string" && answer.option ? ` (“${answer.text}”)` : "";
  return `${humanize(String(answer.data_point ?? ""))}: ${humanize(String(value))}${quote}`;
}
