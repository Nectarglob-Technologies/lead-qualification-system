// Turns a lead's stored priority breakdown (outreach_priority_breakdown) into what the
// screen shows. The breakdown is saved by the API (outreach_priority.py); unknown or missing
// parts are shown as "—" instead of breaking the page.
import type { JsonObject } from "../api/types";
import { humanize } from "./format";

/** The most points each part can give (backend/app/services/lead_rules.py). */
export const PART_MAX = { recency: 40, source: 25, disposition: 25, notes: 10 } as const;

export interface PriorityPart {
  key: keyof typeof PART_MAX;
  label: string;
  points: number;
  max: number;
  detail: string;
}

export interface CourseMatch {
  text: string | null;
  programmeCode: string | null;
  method: string | null;
  confidence: number | null;
}

export interface BreakdownView {
  excluded: string[]; // exclusion reasons (empty for a ready lead)
  total: number | null;
  parts: PriorityPart[];
  segment: string | null;
  firstChannel: string | null;
  opening: string | null;
  skipCalls: boolean;
  contactAfter: string | null;
  prefilled: string[];
  course: CourseMatch | null;
  history: JsonObject | null;
  computedOn: string | null;
}

function obj(value: unknown): JsonObject | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as JsonObject) : null;
}
function str(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}
function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}
function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

const LABELS: Record<keyof typeof PART_MAX, string> = {
  recency: "How recent the enquiry is",
  source: "Lead source",
  disposition: "Last call outcome",
  notes: "Counsellor notes",
};

function partDetail(key: keyof typeof PART_MAX, part: JsonObject): string {
  if (key === "recency") return str(part.detail) ?? "";
  if (key === "source") {
    const group = str(part.group);
    const detail = str(part.detail);
    return [detail, group ? `${humanize(group)} source` : null].filter(Boolean).join(" · ");
  }
  if (key === "disposition") {
    const latest = str(part.latest);
    const group = str(part.group);
    return latest ? `${humanize(latest)}${group && group !== "none" ? ` (${humanize(group)})` : ""}` : "No calls yet";
  }
  const reasons = strings(part.detail);
  return reasons.length ? reasons.join("; ") : "Nothing that adds points";
}

export function breakdownView(raw: JsonObject | null | undefined): BreakdownView | null {
  const data = obj(raw);
  if (!data) return null;
  const parts: PriorityPart[] = [];
  for (const key of Object.keys(PART_MAX) as (keyof typeof PART_MAX)[]) {
    const part = obj(data[key]);
    if (!part) continue;
    parts.push({
      key,
      label: LABELS[key],
      points: num(part.points) ?? 0,
      max: PART_MAX[key],
      detail: partDetail(key, part),
    });
  }
  const course = obj(data.course_match);
  return {
    excluded: strings(data.excluded),
    total: num(data.total),
    parts,
    segment: str(data.segment),
    firstChannel: str(data.first_channel),
    opening: str(data.opening),
    skipCalls: data.skip_calls === true,
    contactAfter: str(data.contact_after),
    prefilled: strings(data.prefilled),
    course: course
      ? {
          text: str(course.text),
          programmeCode: str(course.programme_code),
          method: str(course.method),
          confidence: num(course.confidence),
        }
      : null,
    history: obj(data.history),
    computedOn: str(data.computed_on),
  };
}
