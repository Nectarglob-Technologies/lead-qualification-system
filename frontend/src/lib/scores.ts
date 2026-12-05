// Helpers for lead scores (Step 20): tiers, breakdowns and short lines for the screens.
import type { JsonObject, ScoreBreakdown } from "../api/types";
import { humanize } from "./format";

export const TIER_LABELS: Record<string, string> = {
  hot: "Hot",
  warm: "Warm",
  nurture: "Nurture",
  cold: "Cold",
  disqualified: "Disqualified",
};

export const TRIGGER_LABELS: Record<string, string> = {
  answer: "new answer",
  message: "conversation",
  manual: "Score now",
  config_change: "rescore (new version)",
};

export const DIMENSION_ORDER = ["budget", "authority", "need", "timeline"] as const;

export function tierLabel(tier: string | null | undefined): string {
  return tier ? (TIER_LABELS[tier] ?? humanize(tier)) : "Not scored";
}

export function triggerLabel(trigger: string): string {
  return TRIGGER_LABELS[trigger] ?? humanize(trigger);
}

/** The breakdown as the backend saved it (a JSON object), typed for the screens. */
export function breakdownOf(raw: JsonObject | null | undefined): ScoreBreakdown {
  return (raw ?? {}) as ScoreBreakdown;
}

/** 62.25 -> "62.25", 95 -> "95", null -> "—". */
export function points(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return Number.isInteger(value) ? String(value) : String(Math.round(value * 100) / 100);
}

export function signed(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return value > 0 ? `+${points(value)}` : points(value);
}

/** "25% of 85 = 21.25": how much a dimension adds to the BANT score. */
export function weightedLine(score: number, weight: number | undefined): string {
  if (weight === undefined) return points(score);
  return `${Math.round(weight * 100)}% of ${points(score)} = ${points(Math.round(score * weight * 100) / 100)}`;
}

/** Overrides that changed the tier, as short lines ("Planned start more than 12 months away: warm → nurture"). */
export function overrideLines(breakdown: ScoreBreakdown): string[] {
  return (breakdown.overrides ?? [])
    .filter((o) => o.changed)
    .map((o) => (o.from === o.to ? `${o.description}` : `${o.description}: ${tierLabel(o.from)} → ${tierLabel(o.to)}`));
}
