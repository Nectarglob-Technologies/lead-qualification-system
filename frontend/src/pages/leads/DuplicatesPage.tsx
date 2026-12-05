import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { markNotDuplicate, mergeLead, possibleDuplicates } from "../../api/endpoints";
import type { LeadSummary } from "../../api/types";
import { PriorityBadge, StatusBadge } from "../../components/Badge";
import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Loading } from "../../components/Loading";
import { DASH, formatDate, formatPhone } from "../../lib/format";

type Decision =
  | { action: "merge"; duplicate: string; keep: string }
  | { action: "different"; lead: string; other: string };

function LeadCard({ lead }: { lead: LeadSummary }) {
  return (
    <div className="lead-card">
      <div className="lead-card-head">
        <Link to={`/leads/${lead.id}`}>{lead.full_name ?? "(no name)"}</Link> <PriorityBadge value={lead.outreach_priority} />
      </div>
      <div className="muted small">{lead.crm_lead_id ?? "no CRM id"}</div>
      <div>{formatPhone(lead.phone_e164)}</div>
      <div>{lead.email ?? DASH}</div>
      <div>
        {lead.city ?? DASH} · enquired {formatDate(lead.enquiry_date)} · {lead.lead_source ?? DASH}
      </div>
      <div>
        <StatusBadge status={lead.status} />
      </div>
    </div>
  );
}

export function DuplicatesPage() {
  const queryClient = useQueryClient();
  const groups = useQuery({ queryKey: ["duplicates"], queryFn: possibleDuplicates });
  const decide = useMutation({
    mutationFn: (decision: Decision) =>
      decision.action === "merge"
        ? mergeLead(decision.duplicate, decision.keep)
        : markNotDuplicate(decision.lead, decision.other),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
      queryClient.invalidateQueries({ queryKey: ["leads"] });
      queryClient.invalidateQueries({ queryKey: ["lead"] });
    },
  });

  return (
    <div className="page">
      <h1>Possible duplicates</h1>
      <p className="muted">
        Same phone or email is merged automatically during import. These have a similar name in the
        same city but different contact details, so a person decides. Merging moves every enquiry,
        call and consent to the lead you keep.
      </p>
      <ErrorMessage error={decide.error} />
      <ErrorMessage error={groups.error} />
      {groups.isPending && <Loading />}
      {groups.data && groups.data.length === 0 && <p className="empty">Nothing to review.</p>}
      {groups.data?.map((group) =>
        group.similar.map((other) => (
          <section key={`${group.lead.id}-${other.id}`} className="card pair">
            <div className="pair-leads">
              <LeadCard lead={group.lead} />
              <LeadCard lead={other} />
            </div>
            <div className="actions">
              <ConfirmButton
                label="Same person: keep the left"
                question="Merge the right lead into the left one?"
                confirmLabel="Merge"
                disabled={decide.isPending}
                onConfirm={() => decide.mutate({ action: "merge", duplicate: other.id, keep: group.lead.id })}
              />
              <ConfirmButton
                label="Same person: keep the right"
                question="Merge the left lead into the right one?"
                confirmLabel="Merge"
                disabled={decide.isPending}
                onConfirm={() => decide.mutate({ action: "merge", duplicate: group.lead.id, keep: other.id })}
              />
              <button
                type="button"
                disabled={decide.isPending}
                onClick={() => decide.mutate({ action: "different", lead: group.lead.id, other: other.id })}
              >
                Different people
              </button>
            </div>
          </section>
        )),
      )}
    </div>
  );
}
