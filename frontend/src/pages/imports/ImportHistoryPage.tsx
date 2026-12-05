import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";

import { listImports } from "../../api/endpoints";
import type { ImportKind } from "../../api/types";
import { StatusBadge } from "../../components/Badge";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Loading } from "../../components/Loading";
import { Pager } from "../../components/Pager";
import { formatDateTime, formatNumber } from "../../lib/format";

export const KIND_LABELS: Record<string, string> = { leads: "Leads", crm_history: "CRM history" };

export function ImportHistoryPage() {
  const [params, setParams] = useSearchParams();
  const page = Math.max(1, Number(params.get("page")) || 1);
  const kindParam = params.get("kind");
  const kind: ImportKind | "" = kindParam === "leads" || kindParam === "crm_history" ? kindParam : "";
  const batches = useQuery({
    queryKey: ["imports", page, kind],
    queryFn: () => listImports(page, kind),
    placeholderData: keepPreviousData,
  });

  function set(next: { page?: number; kind?: string }) {
    const values = new URLSearchParams();
    const nextKind = next.kind ?? kind;
    if (nextKind) values.set("kind", nextKind);
    const nextPage = next.page ?? 1;
    if (nextPage > 1) values.set("page", String(nextPage));
    setParams(values);
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Import history</h1>
        <Link className="button primary" to="/imports/new">
          Import a file
        </Link>
      </div>
      <div className="filters">
        <label className="field inline">
          <span>Type</span>
          <select value={kind} onChange={(event) => set({ kind: event.target.value })}>
            <option value="">All</option>
            <option value="leads">Leads</option>
            <option value="crm_history">CRM history</option>
          </select>
        </label>
      </div>
      <ErrorMessage error={batches.error} />
      {batches.isPending && <Loading />}
      {batches.data && (
        <>
          {batches.data.items.length === 0 ? (
            <p className="empty">No files imported yet.</p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>When</th>
                  <th>File</th>
                  <th>Type</th>
                  <th>Status</th>
                  <th className="num">Rows</th>
                  <th className="num">Imported</th>
                  <th className="num">Rejected</th>
                </tr>
              </thead>
              <tbody>
                {batches.data.items.map((batch) => (
                  <tr key={batch.id}>
                    <td>
                      <Link to={`/imports/${batch.id}`}>{batch.id}</Link>
                    </td>
                    <td>{formatDateTime(batch.created_at)}</td>
                    <td>
                      <Link to={`/imports/${batch.id}`}>{batch.file_name}</Link>
                    </td>
                    <td>{KIND_LABELS[batch.kind] ?? batch.kind}</td>
                    <td>
                      <StatusBadge status={batch.status} />
                    </td>
                    <td className="num">{formatNumber(batch.total_rows)}</td>
                    <td className="num">{formatNumber(batch.imported_rows)}</td>
                    <td className="num">{formatNumber(batch.rejected_rows)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <Pager
            page={batches.data.page}
            pages={batches.data.pages}
            total={batches.data.total}
            onPage={(next) => set({ page: next })}
          />
        </>
      )}
    </div>
  );
}
