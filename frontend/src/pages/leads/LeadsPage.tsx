import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { listLeads, listProgrammes, processLeads, type LeadQuery } from "../../api/endpoints";
import { PriorityBadge, StatusBadge, TierBadge } from "../../components/Badge";
import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Loading } from "../../components/Loading";
import { Pager } from "../../components/Pager";
import {
  DASH,
  EXCLUSION_LABELS,
  exclusionLabel,
  formatDate,
  formatNumber,
  formatPhone,
  humanize,
} from "../../lib/format";
import {
  hasFilters,
  LEAD_STATUSES,
  leadFiltersToParams,
  parseLeadFilters,
  updateFilters,
} from "../../lib/leadFilters";

export function LeadsPage() {
  const [params, setParams] = useSearchParams();
  const filters = parseLeadFilters(params);
  const [search, setSearch] = useState(filters.q ?? "");
  const queryClient = useQueryClient();

  const leads = useQuery({
    queryKey: ["leads", filters],
    queryFn: () => listLeads(filters),
    placeholderData: keepPreviousData,
  });
  const programmes = useQuery({ queryKey: ["programmes", "active"], queryFn: listProgrammes, staleTime: 300_000 });
  const reprocess = useMutation({
    mutationFn: (useAi: boolean) => processLeads(null, useAi),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["leads"] });
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
    },
  });

  function apply(change: Partial<LeadQuery>) {
    setParams(leadFiltersToParams(updateFilters(filters, change)));
  }

  function onSearch(event: FormEvent) {
    event.preventDefault();
    apply({ q: search.trim().length >= 2 ? search.trim() : undefined });
  }

  function clearAll() {
    setSearch("");
    setParams(new URLSearchParams());
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Leads</h1>
        <div className="actions">
          <Link className="button" to="/imports/new">
            Import a file
          </Link>
          <ConfirmButton
            label="Re-run cleaning and priority"
            question="Re-check every new and ready lead (duplicates, exclusions, priority)?"
            confirmLabel="Run"
            disabled={reprocess.isPending}
            onConfirm={() => reprocess.mutate(true)}
          />
        </div>
      </div>
      {reprocess.isPending && <Loading text="Processing leads… this can take a minute." />}
      <ErrorMessage error={reprocess.error} title="Processing failed" />
      {reprocess.data && (
        <div className="alert alert-success" role="status">
          {formatNumber(reprocess.data.leads)} leads checked:{" "}
          {Object.entries(reprocess.data.counts)
            .map(([name, count]) => `${humanize(name)} ${formatNumber(count)}`)
            .join(" · ")}
        </div>
      )}

      <form className="filters" onSubmit={onSearch} aria-label="Filters">
        <label className="field inline grow">
          <span>Search</span>
          <input
            type="search"
            placeholder="Name, phone, email or CRM id"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label className="field inline">
          <span>Status</span>
          <select
            value={filters.status ?? ""}
            onChange={(event) =>
              apply({
                status: event.target.value || undefined,
                exclusion_reason: event.target.value === "excluded" ? filters.exclusion_reason : undefined,
              })
            }
          >
            <option value="">All</option>
            {LEAD_STATUSES.map((status) => (
              <option key={status} value={status}>
                {humanize(status)}
              </option>
            ))}
          </select>
        </label>
        {filters.status === "excluded" && (
          <label className="field inline">
            <span>Reason</span>
            <select
              value={filters.exclusion_reason ?? ""}
              onChange={(event) => apply({ exclusion_reason: event.target.value || undefined })}
            >
              <option value="">Any</option>
              {Object.entries(EXCLUSION_LABELS).map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field inline">
          <span>Programme</span>
          <select
            value={filters.programme ?? ""}
            onChange={(event) => apply({ programme: event.target.value || undefined })}
          >
            <option value="">Any</option>
            {(programmes.data?.items ?? []).map((programme) => (
              <option key={programme.code} value={programme.code}>
                {programme.code} · {programme.name}
              </option>
            ))}
            {filters.programme &&
              !(programmes.data?.items ?? []).some((programme) => programme.code === filters.programme) && (
                <option value={filters.programme}>{filters.programme}</option>
              )}
          </select>
        </label>
        <label className="field inline">
          <span>Priority at least</span>
          <select
            value={filters.min_priority ?? ""}
            onChange={(event) =>
              apply({ min_priority: event.target.value === "" ? undefined : Number(event.target.value) })
            }
          >
            <option value="">Any</option>
            {[80, 70, 50, 40, 20].map((value) => (
              <option key={value} value={value}>
                {value}
              </option>
            ))}
          </select>
        </label>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={Boolean(filters.include_merged)}
            onChange={(event) => apply({ include_merged: event.target.checked || undefined })}
          />{" "}
          Show merged duplicates
        </label>
        <button type="submit" className="primary">
          Search
        </button>
        {hasFilters(filters) && (
          <button type="button" onClick={clearAll}>
            Clear
          </button>
        )}
      </form>
      {filters.batch_id !== undefined && (
        <div className="alert alert-info">
          Only leads from <Link to={`/imports/${filters.batch_id}`}>import #{filters.batch_id}</Link>.{" "}
          <button type="button" className="link-button" onClick={() => apply({ batch_id: undefined })}>
            Show all leads
          </button>
        </div>
      )}

      <ErrorMessage error={leads.error} />
      {leads.isPending && <Loading />}
      {leads.data && (
        <>
          {leads.data.items.length === 0 ? (
            <p className="empty">
              {hasFilters(filters) ? "No leads match these filters." : "No leads yet. Import a CRM file to start."}
            </p>
          ) : (
            <div className="table-scroll">
              <table className={`table${leads.isPlaceholderData ? " stale" : ""}`}>
                <thead>
                  <tr>
                    <th className="num">Priority</th>
                    <th className="num">Score</th>
                    <th>Tier</th>
                    <th>Name</th>
                    <th>Phone</th>
                    <th>City</th>
                    <th>Course / programme</th>
                    <th>Source</th>
                    <th>Enquiry</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.data.items.map((lead) => (
                    <tr key={lead.id}>
                      <td className="num">
                        <PriorityBadge value={lead.outreach_priority} />
                      </td>
                      <td className="num">
                        {lead.current_score !== null && lead.current_score !== undefined ? Math.round(lead.current_score) : DASH}
                      </td>
                      <td>
                        <TierBadge tier={lead.current_tier} />
                      </td>
                      <td>
                        <Link to={`/leads/${lead.id}`}>{lead.full_name ?? "(no name)"}</Link>
                        {lead.crm_lead_id && <div className="muted small">{lead.crm_lead_id}</div>}
                      </td>
                      <td>{formatPhone(lead.phone_e164)}</td>
                      <td>{lead.city ?? DASH}</td>
                      <td>
                        {lead.programme_code ? <strong>{lead.programme_code}</strong> : null}
                        <div className="muted small">{lead.course_enquired ?? ""}</div>
                      </td>
                      <td>{lead.lead_source ?? DASH}</td>
                      <td>{formatDate(lead.enquiry_date)}</td>
                      <td>
                        <StatusBadge status={lead.status} />
                        {lead.exclusion_reason && (
                          <div className="muted small">{exclusionLabel(lead.exclusion_reason)}</div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pager
            page={leads.data.page}
            pages={leads.data.pages}
            total={leads.data.total}
            onPage={(page) => apply({ page })}
          />
        </>
      )}
    </div>
  );
}
