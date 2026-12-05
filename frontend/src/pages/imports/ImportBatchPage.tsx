import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { getImport } from "../../api/endpoints";
import type { ImportRow, JsonObject } from "../../api/types";
import { StatusBadge } from "../../components/Badge";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Loading } from "../../components/Loading";
import { exclusionLabel, formatDateTime, formatNumber } from "../../lib/format";
import { KIND_LABELS } from "./ImportHistoryPage";
import { RowProblems } from "./ReportView";

export function ImportBatchPage() {
  const id = Number(useParams().id);
  const valid = Number.isInteger(id) && id > 0;
  const batch = useQuery({ queryKey: ["imports", "one", id], queryFn: () => getImport(id), enabled: valid });

  if (!valid) return <div className="page"><p>Unknown import.</p></div>;
  const report = (batch.data?.report ?? {}) as {
    rows?: ImportRow[];
    mapping?: Record<string, string | null>;
    processing?: { counts?: Record<string, number>; leads?: Record<string, JsonObject> };
    file_warnings?: string[];
  };
  const notKept = Object.entries(report.processing?.leads ?? {});

  return (
    <div className="page">
      <p>
        <Link to="/imports">← Import history</Link>
      </p>
      <ErrorMessage error={batch.error} />
      {batch.isPending && <Loading />}
      {batch.data && (
        <>
          <div className="page-head">
            <h1>
              Import #{batch.data.id}: {batch.data.file_name}
            </h1>
            {batch.data.status === "imported" && batch.data.kind === "leads" && (
              <Link className="button primary" to={`/leads?batch_id=${batch.data.id}`}>
                Leads from this file
              </Link>
            )}
          </div>
          <p className="muted">
            {KIND_LABELS[batch.data.kind] ?? batch.data.kind} · {formatDateTime(batch.data.created_at)} ·{" "}
            <StatusBadge status={batch.data.status} /> · {formatNumber(batch.data.total_rows)} rows,{" "}
            {formatNumber(batch.data.imported_rows)} imported, {formatNumber(batch.data.rejected_rows)} rejected
          </p>
          {batch.data.status === "previewed" && (
            <div className="alert alert-info">This was a check only: nothing was saved.</div>
          )}
          {(report.file_warnings ?? []).map((warning, index) => (
            <div key={index} className="alert alert-warn">
              {warning}
            </div>
          ))}
          {report.processing?.counts && (
            <section className="card">
              <h2>Cleaning and priority</h2>
              <p>
                {Object.entries(report.processing.counts)
                  .map(([name, count]) => `${name}: ${formatNumber(count)}`)
                  .join(" · ")}
              </p>
              {notKept.length > 0 && (
                <table className="table compact">
                  <thead>
                    <tr>
                      <th>Lead</th>
                      <th>Result</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {notKept.map(([leadId, outcome]) => (
                      <tr key={leadId}>
                        <td>
                          <Link to={`/leads/${leadId}`}>Open lead</Link>
                        </td>
                        <td>
                          <StatusBadge status={String(outcome.outcome ?? "")} />
                        </td>
                        <td>
                          {outcome.reason
                            ? exclusionLabel(String(outcome.reason))
                            : outcome.into
                              ? "Merged into another lead"
                              : ""}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
          )}
          <RowProblems rows={report.rows ?? []} />
          {Object.keys(batch.data.column_map).length > 0 && (
            <section className="card">
              <h2>Column mapping used</h2>
              <table className="table compact">
                <tbody>
                  {Object.entries(batch.data.column_map).map(([column, field]) => (
                    <tr key={column}>
                      <td>{column}</td>
                      <td>{field ? String(field) : <span className="muted">ignored</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </>
      )}
    </div>
  );
}
