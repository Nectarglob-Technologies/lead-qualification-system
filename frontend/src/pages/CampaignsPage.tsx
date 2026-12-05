// Campaigns (Step 22): create a campaign, launch / pause / resume it, and watch its progress.
// The campaign job (every minute) enrols matching leads and sends each step in its hours.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { changeCampaign, createCampaign, getCampaignDetail, listCadences, listCampaigns } from "../api/endpoints";
import type { Campaign, CampaignDetail } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, type Tone } from "../components/Badge";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { DASH, formatDateTime, humanize } from "../lib/format";

const STATUS_TONES: Record<string, Tone> = { draft: "neutral", running: "good", paused: "warn", completed: "info" };

function words(text: string): string[] {
  return text
    .split(",")
    .map((word) => word.trim())
    .filter(Boolean);
}

function NewCampaign({ onCreated }: { onCreated: (campaign: Campaign) => void }) {
  const cadences = useQuery({ queryKey: ["cadences"], queryFn: listCadences });
  const [name, setName] = useState("");
  const [cadenceId, setCadenceId] = useState("");
  const [programmes, setProgrammes] = useState("");
  const [sources, setSources] = useState("");
  const [minPriority, setMinPriority] = useState("");
  const [dailyLimit, setDailyLimit] = useState("100");
  const [controlPct, setControlPct] = useState("0");
  const create = useMutation({
    mutationFn: () => {
      const segment: Record<string, unknown> = {};
      if (words(programmes).length) segment.programme_code = words(programmes);
      if (words(sources).length) segment.lead_source = words(sources);
      if (minPriority.trim()) segment.min_priority = Number(minPriority);
      const pct = Number(controlPct) || 0;
      return createCampaign({
        name: name.trim(),
        cadence_id: cadenceId ? Number(cadenceId) : null,
        segment_filter: segment,
        is_pilot: pct > 0,
        control_group_pct: pct,
        daily_lead_limit: dailyLimit.trim() ? Number(dailyLimit) : null,
      });
    },
    onSuccess: (campaign) => {
      setName("");
      onCreated(campaign);
    },
  });
  const active = (cadences.data ?? []).filter((cadence) => cadence.is_active);
  return (
    <form
      className="form-grid"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        create.mutate();
      }}
    >
      <label>
        <span>Name</span>
        <input value={name} onChange={(event) => setName(event.target.value)} required maxLength={200} />
      </label>
      <label>
        <span>Cadence</span>
        <select value={cadenceId} onChange={(event) => setCadenceId(event.target.value)}>
          <option value="">Default cadence</option>
          {active.map((cadence) => (
            <option key={cadence.id} value={cadence.id}>
              {cadence.name} ({cadence.steps.map((step) => `day ${step.day_offset} ${step.channel}`).join(", ") || "no steps"})
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>Programmes (codes, comma separated; empty = all)</span>
        <input value={programmes} onChange={(event) => setProgrammes(event.target.value)} placeholder="NVU-OMBA" />
      </label>
      <label>
        <span>Lead sources (words, comma separated; empty = all)</span>
        <input value={sources} onChange={(event) => setSources(event.target.value)} placeholder="facebook, google" />
      </label>
      <label>
        <span>Lowest outreach priority</span>
        <input type="number" min={0} max={100} value={minPriority} onChange={(event) => setMinPriority(event.target.value)} />
      </label>
      <label>
        <span>New leads per day</span>
        <input type="number" min={1} value={dailyLimit} onChange={(event) => setDailyLimit(event.target.value)} />
      </label>
      <label>
        <span>Control group % (never contacted)</span>
        <input type="number" min={0} max={50} step="0.5" value={controlPct} onChange={(event) => setControlPct(event.target.value)} />
      </label>
      <div>
        <button type="submit" className="button primary" disabled={create.isPending || !name.trim()}>
          {create.isPending ? "Creating…" : "Create draft"}
        </button>
      </div>
      <ErrorMessage error={create.error} title="Not created" />
      <ErrorMessage error={cadences.error} />
    </form>
  );
}

function Counts({ detail }: { detail: CampaignDetail }) {
  const s = detail.stats;
  const items: [string, number][] = [
    ["Contacted", s.enrolled],
    ["Active", s.active],
    ["Replied", s.replied],
    ["Finished, no reply", s.completed],
    ["Stopped", s.stopped],
    ["Control group", s.control_group],
  ];
  const line = (record: Record<string, number>) =>
    Object.entries(record)
      .map(([key, value]) => `${humanize(key)} ${value}`)
      .join(" · ") || DASH;
  return (
    <>
      <div className="stats">
        {items.map(([label, value]) => (
          <div key={label} className="stat">
            <div className="stat-value">{value}</div>
            <div className="stat-label">{label}</div>
          </div>
        ))}
      </div>
      <dl className="facts">
        <dt>Messages</dt>
        <dd>{line(s.messages)}</dd>
        <dt>Tiers now</dt>
        <dd>{line(s.tiers)}</dd>
        <dt>Stop reasons</dt>
        <dd>{line(s.stop_reasons)}</dd>
      </dl>
    </>
  );
}

function Detail({ id, isAdmin }: { id: number; isAdmin: boolean }) {
  const queryClient = useQueryClient();
  const detail = useQuery({ queryKey: ["campaign", id], queryFn: () => getCampaignDetail(id), refetchInterval: 30_000 });
  const change = useMutation({
    mutationFn: (action: "launch" | "pause" | "resume") => changeCampaign(id, action),
    onSuccess: (fresh) => {
      queryClient.setQueryData(["campaign", id], fresh);
      queryClient.invalidateQueries({ queryKey: ["campaigns"] });
    },
  });
  if (detail.isPending) return <Loading />;
  if (!detail.data) return <ErrorMessage error={detail.error} />;
  const { campaign, launch_problems, enrollments } = detail.data;
  return (
    <section className="card">
      <h2>
        {campaign.name} <Badge tone={STATUS_TONES[campaign.status] ?? "neutral"}>{humanize(campaign.status)}</Badge>
      </h2>
      <p className="muted small">
        New leads per day: {campaign.daily_lead_limit ?? 1000} · Control group: {Number(campaign.control_group_pct)}% · Leads:{" "}
        {Object.keys(campaign.segment_filter).length ? JSON.stringify(campaign.segment_filter) : "all eligible leads"}
        {campaign.starts_at ? ` · Started ${formatDateTime(campaign.starts_at)}` : ""}
      </p>
      {campaign.status === "draft" && launch_problems.length > 0 && (
        <div className="alert alert-warn">
          <strong>Before launching:</strong>
          <ul>
            {launch_problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      {isAdmin && (
        <div className="actions">
          {campaign.status === "draft" && (
            <button type="button" className="button primary" disabled={change.isPending || launch_problems.length > 0} onClick={() => change.mutate("launch")}>
              Launch
            </button>
          )}
          {campaign.status === "running" && (
            <button type="button" className="button" disabled={change.isPending} onClick={() => change.mutate("pause")}>
              Pause
            </button>
          )}
          {campaign.status === "paused" && (
            <button type="button" className="button" disabled={change.isPending} onClick={() => change.mutate("resume")}>
              Resume
            </button>
          )}
        </div>
      )}
      <ErrorMessage error={change.error} title="Not changed" />
      <Counts detail={detail.data} />
      <h3>Latest leads</h3>
      {enrollments.length === 0 ? (
        <p className="muted">No leads yet. A running campaign picks up leads within a minute.</p>
      ) : (
        <table className="table compact">
          <thead>
            <tr>
              <th>Lead</th>
              <th>Tier</th>
              <th>Step</th>
              <th>Status</th>
              <th>Next step</th>
            </tr>
          </thead>
          <tbody>
            {enrollments.map((row) => (
              <tr key={row.id}>
                <td>
                  <a href={`/leads/${row.lead_id}`}>{row.lead_name ?? DASH}</a>
                </td>
                <td>{row.lead_tier ? humanize(row.lead_tier) : DASH}</td>
                <td>{row.current_step}</td>
                <td>
                  {humanize(row.status)}
                  {row.stop_reason ? ` (${humanize(row.stop_reason)})` : ""}
                </td>
                <td>{row.next_step_at ? formatDateTime(row.next_step_at) : DASH}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function CampaignsPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const queryClient = useQueryClient();
  const campaigns = useQuery({ queryKey: ["campaigns"], queryFn: listCampaigns });
  const [selected, setSelected] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const rows = campaigns.data?.items ?? [];
  const current = selected ?? rows[0]?.id ?? null;
  return (
    <div className="page">
      <h1>Campaigns</h1>
      <section className="card">
        <div className="actions">
          <h2>All campaigns</h2>
          {isAdmin && (
            <button type="button" className="button" onClick={() => setCreating(!creating)}>
              {creating ? "Close" : "New campaign"}
            </button>
          )}
        </div>
        {creating && (
          <NewCampaign
            onCreated={(campaign) => {
              setCreating(false);
              setSelected(campaign.id);
              queryClient.invalidateQueries({ queryKey: ["campaigns"] });
            }}
          />
        )}
        {campaigns.isPending && <Loading />}
        <ErrorMessage error={campaigns.error} />
        {campaigns.data && rows.length === 0 && <p className="muted">No campaigns yet.</p>}
        {rows.length > 0 && (
          <table className="table compact">
            <thead>
              <tr>
                <th>Name</th>
                <th>Status</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((campaign) => (
                <tr key={campaign.id} className={campaign.id === current ? "selected" : undefined}>
                  <td>
                    <button type="button" className="link-button" onClick={() => setSelected(campaign.id)}>
                      {campaign.name}
                    </button>
                  </td>
                  <td>
                    <Badge tone={STATUS_TONES[campaign.status] ?? "neutral"}>{humanize(campaign.status)}</Badge>
                  </td>
                  <td>{formatDateTime(campaign.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {current !== null && <Detail key={current} id={current} isAdmin={isAdmin} />}
    </div>
  );
}
