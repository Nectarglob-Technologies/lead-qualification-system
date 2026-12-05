import type { ReactNode } from "react";

import { humanize } from "../lib/format";

export type Tone = "neutral" | "good" | "warn" | "bad" | "info";

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

const STATUS_TONES: Record<string, Tone> = {
  ready: "good",
  excluded: "bad",
  new: "info",
  qualified: "good",
  enrolled: "good",
  previewed: "info",
  imported: "good",
  failed: "bad",
  rejected: "bad",
  created: "good",
  updated: "info",
  unchanged: "neutral",
  kept: "good",
  merged: "warn",
  in_outreach: "info",
  engaged: "info",
  nurture: "warn",
  closed: "neutral",
};

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONES[status] ?? "neutral"}>{humanize(status)}</Badge>;
}

/** Outreach priority 0-100: 70+ high, 40+ medium, below that low. */
export function PriorityBadge({ value }: { value: number | null }) {
  if (value === null) return <span className="muted">—</span>;
  const tone: Tone = value >= 70 ? "good" : value >= 40 ? "warn" : "neutral";
  return (
    <Badge tone={tone}>
      <span aria-label={`priority ${value}`}>{value}</span>
    </Badge>
  );
}

const TIER_TONES: Record<string, Tone> = { hot: "good", warm: "warn", nurture: "info", cold: "neutral", disqualified: "bad" };

/** Step 20: the lead's tier, with the score when known. */
export function TierBadge({ tier, score }: { tier: string | null | undefined; score?: number | null }) {
  if (!tier) return <span className="muted">—</span>;
  const label = tier.charAt(0).toUpperCase() + tier.slice(1);
  return (
    <Badge tone={TIER_TONES[tier] ?? "neutral"}>
      {label}
      {score !== null && score !== undefined ? ` ${Math.round(score)}` : ""}
    </Badge>
  );
}
