import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";

import {
  addConsent,
  eraseLead,
  exportLeadData,
  getLead,
  getLeadCommunications,
  liftOptOut,
  listEmailTemplates,
  sendEmailInvitation,
} from "../../api/endpoints";
import type {
  ConsentChannel,
  ContactCheck,
  LeadDetail,
  LiftOptOutChannels,
  LiftOptOutResult,
} from "../../api/types";
import { useAuth } from "../../auth/AuthContext";
import { Badge, PriorityBadge, StatusBadge } from "../../components/Badge";
import { ErrorMessage } from "../../components/ErrorMessage";
import { Loading } from "../../components/Loading";
import {
  DASH,
  exclusionLabel,
  formatDate,
  formatDateTime,
  formatInr,
  formatPhone,
  humanize,
  yesNo,
} from "../../lib/format";
import { PriorityBreakdown } from "./PriorityBreakdown";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const CHANNELS: ConsentChannel[] = ["all", "voice", "whatsapp", "sms", "email"];

function Contact({ lead, check }: { lead: LeadDetail; check: ContactCheck | null }) {
  const details = (check?.details ?? {}) as { email_issue?: string; email_suggestion?: string };
  return (
    <dl className="facts">
      <dt>Phone</dt>
      <dd>
        {formatPhone(lead.phone_e164)}{" "}
        {check?.phone_valid === false && <Badge tone="bad">not valid</Badge>}
        {check?.phone_line_type && <span className="muted"> ({check.phone_line_type})</span>}
      </dd>
      {lead.alt_phone_e164 && (
        <>
          <dt>Second phone</dt>
          <dd>{formatPhone(lead.alt_phone_e164)}</dd>
        </>
      )}
      <dt>Email</dt>
      <dd>
        {lead.email ?? DASH}{" "}
        {check?.email_valid === false && <Badge tone="warn">check</Badge>}
        {details.email_issue && <div className="muted">{details.email_issue}</div>}
        {details.email_suggestion && <div className="muted">Did you mean {details.email_suggestion}?</div>}
      </dd>
      <dt>Phone active / WhatsApp / DND</dt>
      <dd>
        {yesNo(check?.phone_active)} / {yesNo(check?.whatsapp_available)} / {yesNo(check?.dnd_registered)}
        <span className="muted"> (checked during outreach)</span>
      </dd>
      <dt>City</dt>
      <dd>
        {[lead.city, lead.state].filter(Boolean).join(", ") || DASH}
      </dd>
      <dt>Language</dt>
      <dd>{lead.preferred_language ?? DASH}</dd>
      <dt>Do not contact</dt>
      <dd>
        {lead.do_not_contact ? <Badge tone="bad">Yes</Badge> : "No"}
        {(lead.suppression_reasons ?? []).length > 0 && (
          <div className="muted">
            On the do-not-contact list: {(lead.suppression_reasons ?? []).map(humanize).join(", ")}
          </div>
        )}
        {lead.start_requested && (
          <div>
            <Badge tone="warn">Asked to start again</Badge>
          </div>
        )}
      </dd>
      {lead.next_action_at && (
        <>
          <dt>Next contact</dt>
          <dd>{formatDateTime(lead.next_action_at)}</dd>
        </>
      )}
    </dl>
  );
}

function ConsentForm({ leadId }: { leadId: string }) {
  const queryClient = useQueryClient();
  const [channel, setChannel] = useState<ConsentChannel>("all");
  const [status, setStatus] = useState<"granted" | "withdrawn">("granted");
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => addConsent(leadId, { channel, status, note: note.trim() || null }),
    onSuccess: (lead) => {
      queryClient.setQueryData(["lead", leadId], lead);
      queryClient.invalidateQueries({ queryKey: ["leads"] });
      setNote("");
    },
  });
  function onSubmit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }
  return (
    <form className="filters" onSubmit={onSubmit} aria-label="Record consent">
      <label className="field inline">
        <span>Channel</span>
        <select value={channel} onChange={(event) => setChannel(event.target.value as ConsentChannel)}>
          {CHANNELS.map((item) => (
            <option key={item} value={item}>
              {item === "all" ? "All channels" : humanize(item)}
            </option>
          ))}
        </select>
      </label>
      <label className="field inline">
        <span>Consent</span>
        <select value={status} onChange={(event) => setStatus(event.target.value as "granted" | "withdrawn")}>
          <option value="granted">Granted</option>
          <option value="withdrawn">Withdrawn</option>
        </select>
      </label>
      <label className="field inline grow">
        <span>Note (how it was given)</span>
        <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} />
      </label>
      <button type="submit" disabled={save.isPending}>
        {save.isPending ? "Saving…" : "Record consent"}
      </button>
      <ErrorMessage error={save.error} />
    </form>
  );
}

const MIN_NOTE = 10;

/** The latest consent status for a channel ("all" records count for every channel). */
function latestConsent(lead: LeadDetail, channel: "whatsapp" | "email"): string | null {
  const records = lead.consents
    .filter((consent) => consent.channel === channel || consent.channel === "all")
    .sort((a, b) => a.recorded_at.localeCompare(b.recorded_at) || a.id - b.id);
  return records.length ? records[records.length - 1].status : null;
}

function optedOut(lead: LeadDetail): boolean {
  return (
    lead.do_not_contact ||
    (lead.suppression_reasons ?? []).length > 0 ||
    latestConsent(lead, "whatsapp") === "withdrawn" ||
    latestConsent(lead, "email") === "withdrawn"
  );
}

/** Admins allow contact again after an opt-out, with a note kept in the audit. */
function LiftOptOutBox({ lead, isAdmin }: { lead: LeadDetail; isAdmin: boolean }) {
  const queryClient = useQueryClient();
  const [channels, setChannels] = useState<LiftOptOutChannels>("whatsapp");
  const [note, setNote] = useState("");
  const [result, setResult] = useState<LiftOptOutResult | null>(null);
  const lift = useMutation({
    mutationFn: () => liftOptOut(lead.id, { channels, note: note.trim() }),
    onSuccess: (data) => {
      queryClient.setQueryData(["lead", lead.id], data.lead);
      queryClient.invalidateQueries({ queryKey: ["leads"] });
      queryClient.invalidateQueries({ queryKey: ["suppression"] });
      setResult(data);
      setNote("");
    },
  });
  const whatsapp = latestConsent(lead, "whatsapp");
  const email = latestConsent(lead, "email");
  const ready = note.trim().length >= MIN_NOTE;
  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (ready) lift.mutate();
  }
  return (
    <>
      <p>
        WhatsApp consent: <strong>{humanize(whatsapp ?? "not recorded")}</strong> · Email consent:{" "}
        <strong>{humanize(email ?? "not recorded")}</strong>
      </p>
      {lead.start_requested && (
        <p>
          <Badge tone="warn">Asked to start again</Badge> The student sent START on WhatsApp, but it could
          not be applied automatically (the opt-out did not come only from their own STOP). Check the
          reason, then lift the opt-out below if contact is allowed.
        </p>
      )}
      <p className="muted">
        A student can opt in again on WhatsApp by sending START, SUBSCRIBE, UNSTOP or START AGAIN, when
        the block came only from their own STOP. Email stays off until it is lifted here.
      </p>
      {result && (
        <p role="status">
          Contact allowed again on {result.granted.map(humanize).join(" and ")}.{" "}
          {result.suppression_removed} do-not-contact entr{result.suppression_removed === 1 ? "y" : "ies"} removed
          {result.reopened ? "; the lead is open again" : ""}.
        </p>
      )}
      {isAdmin ? (
        <form className="filters" onSubmit={onSubmit} aria-label="Lift opt-out">
          <label className="field inline">
            <span>Allow contact on</span>
            <select value={channels} onChange={(event) => setChannels(event.target.value as LiftOptOutChannels)}>
              <option value="whatsapp">WhatsApp</option>
              <option value="email">Email</option>
              <option value="all">WhatsApp and email</option>
            </select>
          </label>
          <label className="field inline grow">
            <span>Audit note (required: who asked, when and how)</span>
            <input
              value={note}
              minLength={MIN_NOTE}
              maxLength={500}
              required
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          <button type="submit" disabled={!ready || lift.isPending}>
            {lift.isPending ? "Saving…" : "Lift opt-out"}
          </button>
          <ErrorMessage error={lift.error} />
        </form>
      ) : (
        <p className="muted">Only an admin can lift an opt-out.</p>
      )}
    </>
  );
}

/** Email Phase A: queue an invitation email (the email worker sends it). */
function EmailInvitationBox({ lead }: { lead: LeadDetail }) {
  const queryClient = useQueryClient();
  const templates = useQuery({ queryKey: ["email-templates"], queryFn: listEmailTemplates });
  const [code, setCode] = useState("");
  const send = useMutation({
    mutationFn: (templateCode: string) => sendEmailInvitation(lead.id, templateCode),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["lead-communications", lead.id] }),
  });
  const options = templates.data?.items ?? [];
  const chosen = code || options[0]?.code || "";
  if (!lead.email) {
    return <p className="muted">This lead has no email address.</p>;
  }
  return (
    <>
      {templates.isPending ? (
        <Loading />
      ) : options.length === 0 ? (
        <p className="muted">No approved email template yet: create and approve one under Templates first.</p>
      ) : (
        <form
          className="inline-form"
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            send.mutate(chosen);
          }}
        >
          <label>
            <span>Template</span>
            <select value={chosen} onChange={(event) => setCode(event.target.value)}>
              {options.map((template) => (
                <option key={template.id} value={template.code}>
                  {template.code} ({template.language}){template.subject ? ` · ${template.subject}` : ""}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" className="button" disabled={send.isPending || !chosen}>
            {send.isPending ? "Queueing…" : "Send email invitation"}
          </button>
        </form>
      )}
      {send.data && (
        <p className="alert alert-info">
          Queued for {send.data.to}: “{send.data.subject}”. The email worker sends it (reference {send.data.ref}).
        </p>
      )}
      <ErrorMessage error={send.error} title="Not queued" />
      <ErrorMessage error={templates.error} />
    </>
  );
}

/** Admins: a student's data access request (download) or erasure request. */
function PrivacyBox({ lead }: { lead: LeadDetail }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [reason, setReason] = useState("");
  const download = useMutation({
    mutationFn: () => exportLeadData(lead.id),
    onSuccess: (data) => {
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `lead-${lead.id}.json`;
      link.click();
      URL.revokeObjectURL(url);
    },
  });
  const erase = useMutation({
    mutationFn: () => eraseLead(lead.id, name, reason),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["lead", lead.id] }),
  });
  return (
    <div>
      <p className="small muted">
        For a student's request under the data protection law. Erasing removes their name, phone, email, messages and answers; the phone
        and email stay only on the do-not-contact list so they are never contacted again. It cannot be undone.
      </p>
      <div className="inline-form">
        <button type="button" className="button" disabled={download.isPending} onClick={() => download.mutate()}>
          Download their data
        </button>
      </div>
      <form
        className="inline-form"
        onSubmit={(event: FormEvent) => {
          event.preventDefault();
          erase.mutate();
        }}
      >
        <label>
          <span>Type the lead's full name to confirm</span>
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          <span>Reason</span>
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Student asked by email on …" />
        </label>
        <button type="submit" className="button danger" disabled={!name.trim() || reason.trim().length < 3 || erase.isPending}>
          Erase personal data
        </button>
      </form>
      {erase.isSuccess && <p className="alert alert-info">Erased.</p>}
      <ErrorMessage error={download.error ?? erase.error} title="Not done" />
    </div>
  );
}

export function LeadDetailPage() {
  const id = useParams().id ?? "";
  const { user } = useAuth();
  const valid = UUID.test(id);
  const lead = useQuery({ queryKey: ["lead", id], queryFn: () => getLead(id), enabled: valid });
  const communications = useQuery({
    queryKey: ["lead-communications", id],
    queryFn: () => getLeadCommunications(id),
    enabled: valid,
  });

  if (!valid) {
    return (
      <div className="page">
        <p>Unknown lead.</p>
      </div>
    );
  }
  const data = lead.data;
  const possible = ((data?.contact_check?.details ?? {}) as { possible_duplicates?: string[] }).possible_duplicates ?? [];

  return (
    <div className="page">
      <p>
        <Link to="/leads">← Leads</Link>
      </p>
      <ErrorMessage error={lead.error} />
      {lead.isPending && <Loading />}
      {data && (
        <>
          <div className="page-head">
            <h1>
              {data.full_name ?? "(no name)"} <PriorityBadge value={data.outreach_priority} />
            </h1>
            <div>
              <StatusBadge status={data.status} />
              {data.exclusion_reason && <span className="muted"> {exclusionLabel(data.exclusion_reason)}</span>}
            </div>
          </div>
          <p className="muted">
            {data.crm_lead_id ?? "No CRM id"} · enquired {formatDate(data.enquiry_date)} via{" "}
            {data.lead_source ?? DASH} · {data.course_enquired ?? "course not given"}
            {data.programme_code && (
              <>
                {" "}
                → <strong>{data.programme_code}</strong>
              </>
            )}
          </p>
          {data.merged_into_lead_id && (
            <div className="alert alert-warn">
              This record was merged into <Link to={`/leads/${data.merged_into_lead_id}`}>another lead</Link>;
              everything it had is there.
            </div>
          )}
          {possible.length > 0 && (
            <div className="alert alert-info">
              Possibly the same person as{" "}
              {possible.map((other, index) => (
                <span key={other}>
                  {index > 0 && ", "}
                  <Link to={`/leads/${other}`}>lead {index + 1}</Link>
                </span>
              ))}
              . <Link to="/duplicates">Review possible duplicates</Link>
            </div>
          )}

          <div className="grid-2">
            <section className="card">
              <h2>Contact</h2>
              <Contact lead={data} check={data.contact_check} />
            </section>
            <section className="card">
              <h2>Outreach priority</h2>
              <PriorityBreakdown breakdown={data.outreach_priority_breakdown} />
            </section>
          </div>

          {optedOut(data) && (
            <section className="card">
              <h2>Opt-out</h2>
              <LiftOptOutBox lead={data} isAdmin={user?.role === "admin"} />
            </section>
          )}

          <section className="card">
            <h2>Email invitation</h2>
            <EmailInvitationBox lead={data} />
          </section>

          {user?.role === "admin" && (
            <section className="card">
              <h2>Privacy requests</h2>
              <PrivacyBox lead={data} />
            </section>
          )}

          <section className="card">
            <h2>Communication history</h2>
            <ErrorMessage error={communications.error} />
            {communications.isPending ? <Loading /> :
              (communications.data?.conversations.length ?? 0) === 0 ? (
                <p className="muted">No conversations yet.</p>
              ) : communications.data?.conversations.map((conversation) => (
                <section key={conversation.id} aria-label={`${conversation.channel} conversation`}>
                  <h3>{humanize(conversation.channel)} · {humanize(conversation.status)}</h3>
                  {conversation.messages.length === 0 ? <p className="muted">No messages.</p> : (
                    <ol className="conversation-messages">
                      {conversation.messages.map((message) => (
                        <li key={message.id}>
                          <strong>{humanize(message.sender)}</strong> · {formatDateTime(message.created_at)}
                          <p>{message.content ?? humanize(message.content_type)}</p>
                          {message.delivery_status && <small className="muted">
                            Delivery: {humanize(message.delivery_status)}
                            {message.read_at && ` · read ${formatDateTime(message.read_at)}`}
                            {message.delivery_error && ` · ${message.delivery_error}`}
                          </small>}
                        </li>
                      ))}
                    </ol>
                  )}
                </section>
              ))}
          </section>

          <section className="card">
            <h2>Already known (from CRM notes)</h2>
            {(data.known_answers ?? []).length === 0 ? (
              <p className="muted">Nothing yet.</p>
            ) : (
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Question</th>
                    <th>Answer</th>
                    <th>Source</th>
                    <th className="num">Confidence</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.known_answers ?? []).map((answer) => (
                    <tr key={answer.data_point}>
                      <td>{humanize(answer.data_point)}</td>
                      <td>
                        {answer.answer ? humanize(answer.answer) : null}
                        {answer.value_number !== null && (
                          <div>{answer.data_point.includes("fee") ? formatInr(answer.value_number) : answer.value_number}</div>
                        )}
                        {answer.value_text && <div>{answer.value_text}</div>}
                      </td>
                      <td>
                        {humanize(answer.source)}
                        {answer.source === "crm_note" && <div className="muted small">to be confirmed by the agent</div>}
                      </td>
                      <td className="num">
                        {answer.confidence !== null ? `${Math.round(answer.confidence * 100)}%` : DASH}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="card">
            <h2>CRM history ({data.crm_history.length})</h2>
            {data.crm_history.length === 0 ? (
              <p className="muted">No calls or notes imported.</p>
            ) : (
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th>Outcome</th>
                    <th>Counsellor</th>
                    <th>Notes</th>
                  </tr>
                </thead>
                <tbody>
                  {data.crm_history.map((entry) => (
                    <tr key={entry.id}>
                      <td>{entry.occurred_at ? formatDate(entry.occurred_at.slice(0, 10)) : DASH}</td>
                      <td>{entry.disposition ?? DASH}</td>
                      <td>{entry.counsellor_name ?? DASH}</td>
                      <td>{entry.notes ?? ""}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section className="card">
            <h2>Enquiries ({data.source_records.length})</h2>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>CRM id</th>
                  <th>Source</th>
                  <th>Course asked about</th>
                  <th>Import</th>
                </tr>
              </thead>
              <tbody>
                {data.source_records.map((record) => (
                  <tr key={record.id}>
                    <td>{formatDate(record.enquiry_date)}</td>
                    <td>{record.crm_lead_id ?? DASH}</td>
                    <td>
                      {record.lead_source ?? DASH}
                      {record.source_campaign && <div className="muted small">{record.source_campaign}</div>}
                    </td>
                    <td>{record.course_enquired ?? DASH}</td>
                    <td>
                      {record.import_batch_id ? (
                        <Link to={`/imports/${record.import_batch_id}`}>#{record.import_batch_id}</Link>
                      ) : (
                        DASH
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section className="card">
            <h2>Consent</h2>
            {data.consents.length === 0 ? (
              <p className="muted">No consent recorded.</p>
            ) : (
              <table className="table compact">
                <thead>
                  <tr>
                    <th>Recorded</th>
                    <th>Channel</th>
                    <th>Status</th>
                    <th>Source</th>
                  </tr>
                </thead>
                <tbody>
                  {data.consents.map((consent) => (
                    <tr key={consent.id}>
                      <td>{formatDateTime(consent.recorded_at)}</td>
                      <td>{consent.channel === "all" ? "All channels" : humanize(consent.channel)}</td>
                      <td>
                        <Badge tone={consent.status === "granted" ? "good" : "bad"}>{humanize(consent.status)}</Badge>
                      </td>
                      <td>{humanize(consent.source)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <ConsentForm leadId={data.id} />
          </section>
        </>
      )}
    </div>
  );
}
