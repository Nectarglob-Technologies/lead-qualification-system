import { Link } from "react-router";

import type { ImportReport, ImportRow, JsonObject } from "../../api/types";
import { Badge, type Tone } from "../../components/Badge";
import { exclusionLabel, formatNumber, humanize, plural } from "../../lib/format";

const MAX_ROWS_SHOWN = 200;

/** What happened to a row: "ok" is a dry run (nothing saved yet). */
export const OUTCOME_LABELS: Record<string, string> = {
  ok: "Will be imported",
  created: "New lead",
  updated: "Updated",
  unchanged: "Already there",
  rejected: "Rejected",
};
const OUTCOME_TONES: Record<string, Tone> = {
  ok: "info",
  created: "good",
  updated: "info",
  unchanged: "neutral",
  rejected: "bad",
};

/** A preview value as text: dates and numbers as given, lists joined, objects as JSON. */
export function cellText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.map(cellText).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** Rows that need a look: rejected, or saved with warnings. */
export function problemRows(rows: ImportRow[]): ImportRow[] {
  return rows.filter((row) => row.outcome === "rejected" || (row.warnings ?? []).length > 0);
}

interface Processing {
  counts?: Record<string, number>;
  scoring?: { attempted?: number; scored?: number; no_version?: number; failed?: number; tiers?: Record<string, number> };
  ai_notes_read?: number;
  ai_errors?: number;
  leads?: Record<string, JsonObject>;
  routing?: { assigned?: number; waiting?: number };
}

function Counts({ report }: { report: ImportReport }) {
  const items: [string, number, "good" | "bad" | "warn" | "info" | "neutral"][] = report.dry_run
    ? [
        ["Rows in file", report.total_rows, "neutral"],
        ["Would be imported", report.total_rows - report.rejected, "good"],
        ["Would be rejected", report.rejected, report.rejected ? "bad" : "neutral"],
        ["With warnings", report.with_warnings, report.with_warnings ? "warn" : "neutral"],
      ]
    : [
        ["Rows in file", report.total_rows, "neutral"],
        ["New", report.created, "good"],
        ["Updated", report.updated, "info"],
        ["Rejected", report.rejected, report.rejected ? "bad" : "neutral"],
        ["With warnings", report.with_warnings, report.with_warnings ? "warn" : "neutral"],
      ];
  return (
    <div className="stats">
      {items.map(([label, value, tone]) => (
        <div key={label} className={`stat stat-${tone}`}>
          <div className="stat-value">{formatNumber(value)}</div>
          <div className="stat-label">{label}</div>
        </div>
      ))}
    </div>
  );
}

function ProcessingSummary({ processing, batchId }: { processing: Processing; batchId: number | null }) {
  const counts = processing.counts;
  if (!counts) return null;
  const excluded = Object.values(processing.leads ?? {}).filter((lead) => lead.outcome === "excluded");
  const reasons = new Map<string, number>();
  for (const lead of excluded) {
    const reason = String(lead.reason ?? "other");
    reasons.set(reason, (reasons.get(reason) ?? 0) + 1);
  }
  return (
    <section className="card">
      <h2>Cleaning and priority</h2>
      <p>
        {plural(counts.kept ?? 0, "lead")} ready for outreach · {formatNumber(counts.merged ?? 0)}{" "}
        merged as duplicates · {formatNumber(counts.excluded ?? 0)} excluded
        {processing.ai_notes_read ? ` · AI read ${plural(processing.ai_notes_read, "note")}` : ""}
        {processing.ai_errors ? ` · ${plural(processing.ai_errors, "AI error")}` : ""}
        {processing.routing?.assigned
          ? ` · ${plural(processing.routing.assigned, "Hot lead assigned to a counsellor", "Hot leads assigned to counsellors")}`
          : ""}
        {processing.routing?.waiting
          ? ` · ${plural(processing.routing.waiting, "Hot lead waiting for an available counsellor", "Hot leads waiting for available counsellors")}`
          : ""}
      </p>
      {processing.scoring && (
        <p>
          Scoring: {formatNumber(processing.scoring.scored ?? 0)} scored
          {processing.scoring.no_version
            ? ` · ${plural(processing.scoring.no_version, "lead without an active scoring version")}`
            : ""}
          {processing.scoring.failed ? ` · ${plural(processing.scoring.failed, "scoring failure")}` : ""}
          {processing.scoring.tiers && Object.keys(processing.scoring.tiers).length > 0
            ? ` · ${Object.entries(processing.scoring.tiers).map(([tier, count]) => `${formatNumber(count)} ${tier}`).join(", ")}`
            : ""}
        </p>
      )}
      {reasons.size > 0 && (
        <ul className="inline-list">
          {[...reasons].map(([reason, count]) => (
            <li key={reason}>
              <Link to={`/leads?status=excluded&exclusion_reason=${encodeURIComponent(reason)}${batchId ? `&batch_id=${batchId}` : ""}`}>
                {exclusionLabel(reason)}: {formatNumber(count)}
              </Link>
            </li>
          ))}
        </ul>
      )}
      {batchId && (
        <p>
          <Link className="button primary" to={`/leads?batch_id=${batchId}`}>
            Open the leads from this file
          </Link>
        </p>
      )}
    </section>
  );
}

function Preview({ rows }: { rows: JsonObject[] }) {
  if (!rows.length) return null;
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))];
  return (
    <section className="card">
      <h2>Preview: how the first rows will be saved</h2>
      <div className="table-scroll">
        <table className="table compact">
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column}>{humanize(column)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                {columns.map((column) => (
                  <td key={column}>{cellText(row[column])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function RowProblems({ rows }: { rows: ImportRow[] }) {
  const problems = problemRows(rows);
  if (!problems.length) return null;
  return (
    <section className="card">
      <h2>Rows to look at ({formatNumber(problems.length)})</h2>
      <div className="table-scroll">
        <table className="table compact">
          <thead>
            <tr>
              <th>Line</th>
              <th>CRM id</th>
              <th>Result</th>
              <th>Reason / warnings</th>
            </tr>
          </thead>
          <tbody>
            {problems.slice(0, MAX_ROWS_SHOWN).map((row) => (
              <tr key={row.line}>
                <td>{row.line}</td>
                <td>{row.crm_lead_id ?? ""}</td>
                <td>
                  <Badge tone={OUTCOME_TONES[row.outcome] ?? "neutral"}>
                    {OUTCOME_LABELS[row.outcome] ?? humanize(row.outcome)}
                  </Badge>
                </td>
                <td>
                  {row.reason && <div>{row.reason}</div>}
                  {(row.warnings ?? []).map((warning, index) => (
                    <div key={index} className="muted">
                      {warning}
                    </div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {problems.length > MAX_ROWS_SHOWN && (
        <p className="muted">Showing the first {MAX_ROWS_SHOWN}. The full list is in the import history.</p>
      )}
    </section>
  );
}

export function ReportView({ report }: { report: ImportReport }) {
  return (
    <div className="report">
      <Counts report={report} />
      {report.already_imported_batch && (
        <div className="alert alert-warn">
          This exact file was imported before (
          <Link to={`/imports/${report.already_imported_batch}`}>import #{report.already_imported_batch}</Link>).
          Importing it again updates the same leads; nothing is doubled.
        </div>
      )}
      {report.file_warnings.map((warning, index) => (
        <div key={index} className="alert alert-warn">
          {warning}
        </div>
      ))}
      {report.mapping_problems.length > 0 && (
        <div className="alert alert-error" role="alert">
          <strong>Column mapping problems:</strong>
          <ul>
            {report.mapping_problems.map((problem, index) => (
              <li key={index}>{problem}</li>
            ))}
          </ul>
        </div>
      )}
      {!report.dry_run && (
        <ProcessingSummary processing={report.processing as Processing} batchId={report.batch_id} />
      )}
      <RowProblems rows={report.rows} />
      {report.dry_run && <Preview rows={report.preview} />}
      {report.dry_run && report.rejected === 0 && report.with_warnings === 0 && !report.mapping_problems.length && (
        <p>
          <Badge tone="good">No problems found</Badge>
        </p>
      )}
    </div>
  );
}
