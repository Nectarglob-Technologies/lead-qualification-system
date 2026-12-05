// Reports (Part 4): what happened to the leads that arrived in the period, by source,
// counsellor and campaign.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getReport } from "../api/endpoints";
import type { FunnelCounts } from "../api/types";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { DASH, formatNumber, humanize } from "../lib/format";

const STAGES: [keyof FunnelCounts, string][] = [
  ["arrived", "Arrived"],
  ["contacted", "Contacted"],
  ["replied", "Replied"],
  ["qualified", "Hot or Warm"],
  ["with_counsellor", "With a counsellor"],
  ["enrolled", "Enrolled"],
];

function pct(part: number, whole: number): string {
  return whole > 0 ? `${Math.round((part / whole) * 100)}%` : DASH;
}

export function ReportsPage() {
  const [days, setDays] = useState(30);
  const report = useQuery({ queryKey: ["report", days], queryFn: () => getReport(days) });
  const data = report.data;
  return (
    <div className="page">
      <h1>Reports</h1>
      <div className="inline-form">
        <label>
          <span>Leads that arrived in the last</span>
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 30, 90, 180, 365].map((d) => (
              <option key={d} value={d}>
                {d} days
              </option>
            ))}
          </select>
        </label>
      </div>
      {report.isPending && <Loading />}
      <ErrorMessage error={report.error} />
      {data && (
        <>
          <section className="card">
            <h2>Funnel</h2>
            <table className="table compact report-bars">
              <tbody>
                {STAGES.map(([key, label]) => (
                  <tr key={key}>
                    <th>{label}</th>
                    <td>{formatNumber(data.funnel[key])}</td>
                    <td>{pct(data.funnel[key], data.funnel.arrived)}</td>
                    <td className="bar">
                      <span style={{ width: pct(data.funnel[key], data.funnel.arrived).replace(DASH, "0%") }} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small muted">
              Tiers now:{" "}
              {Object.entries(data.by_tier)
                .map(([tier, n]) => `${humanize(tier)} ${formatNumber(n)}`)
                .join(" · ") || DASH}
            </p>
          </section>
          <section className="card">
            <h2>By lead source</h2>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Source</th>
                  {STAGES.map(([key, label]) => (
                    <th key={key}>{label}</th>
                  ))}
                  <th>Enrolled %</th>
                </tr>
              </thead>
              <tbody>
                {data.by_source.map((row) => (
                  <tr key={row.source}>
                    <td>{row.source}</td>
                    {STAGES.map(([key]) => (
                      <td key={key}>{formatNumber(row[key])}</td>
                    ))}
                    <td>{pct(row.enrolled, row.arrived)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section className="card">
            <h2>Counsellors</h2>
            {data.counsellors.length === 0 ? (
              <p className="muted">No leads were assigned in this period.</p>
            ) : (
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Counsellor</th>
                    <th>Assigned</th>
                    <th>Contacted</th>
                    <th>On time</th>
                    <th>Median time to contact</th>
                    <th>Enrolled</th>
                    <th>Open now</th>
                  </tr>
                </thead>
                <tbody>
                  {data.counsellors.map((c) => (
                    <tr key={c.counsellor ?? "?"}>
                      <td>{c.counsellor ?? DASH}</td>
                      <td>{formatNumber(c.assigned)}</td>
                      <td>{formatNumber(c.contacted)}</td>
                      <td>{pct(c.on_time, c.assigned)}</td>
                      <td>{c.median_minutes_to_contact == null ? DASH : `${c.median_minutes_to_contact} min`}</td>
                      <td>{formatNumber(c.enrolled)}</td>
                      <td>{formatNumber(c.open_now)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
          <section className="card">
            <h2>Campaigns</h2>
            {data.campaigns.length === 0 ? (
              <p className="muted">No campaign enrolments in this period.</p>
            ) : (
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Campaign</th>
                    <th>Status</th>
                    <th>Enrolled</th>
                    <th>Replied</th>
                    <th>Opted out</th>
                    <th>Still running</th>
                    <th>Finished</th>
                  </tr>
                </thead>
                <tbody>
                  {data.campaigns.map((c) => (
                    <tr key={c.campaign_id}>
                      <td>{c.name}</td>
                      <td>{humanize(c.status)}</td>
                      <td>{formatNumber(c.enrolled)}</td>
                      <td>
                        {formatNumber(c.replied)} ({pct(c.replied, c.enrolled)})
                      </td>
                      <td>{formatNumber(c.opted_out)}</td>
                      <td>{formatNumber(c.active)}</td>
                      <td>{formatNumber(c.completed)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
          <section className="card">
            <h2>Call outcomes</h2>
            <p>
              {Object.entries(data.outcomes)
                .map(([d, n]) => `${humanize(d)}: ${formatNumber(n)}`)
                .join(" · ") || "None recorded in this period."}
            </p>
          </section>
        </>
      )}
    </div>
  );
}
