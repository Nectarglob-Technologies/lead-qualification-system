// My leads (Part 3): the counsellor's queue, most urgent first, and one lead with the AI's
// summary, answers, messages and the outcome form. Managers see everyone's queue and can move
// a lead to another counsellor.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";

import {
  assignLead,
  getMyLead,
  handBackChat,
  listCounsellors,
  listMyLeads,
  markLeadSeen,
  recordOutcome,
  replyToStudent,
  setMyAvailability,
  takeOverChat,
} from "../api/endpoints";
import type { ChatInfo, MyLead } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, TierBadge } from "../components/Badge";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { DASH, formatDateTime, formatPhone, humanize } from "../lib/format";

const OUTCOMES: [string, string][] = [
  ["connected", "Spoke to the student"],
  ["no_answer", "No answer"],
  ["call_back_later", "Call back later"],
  ["application_started", "Application started"],
  ["fee_paid", "Fee paid"],
  ["enrolled", "Enrolled"],
  ["not_interested", "Not interested"],
  ["enrolled_elsewhere", "Enrolled elsewhere"],
  ["not_eligible", "Not eligible"],
  ["wrong_number", "Wrong number"],
  ["revisit_later", "Revisit on a date (back to AI nurture)"],
];

function Deadline({ lead }: { lead: MyLead }) {
  if (lead.first_contact_at) return <span className="muted small">Contacted</span>;
  if (!lead.sla_due_at) return <>{DASH}</>;
  return lead.overdue ? (
    <Badge tone="bad">Overdue</Badge>
  ) : (
    <span className="small">by {formatDateTime(lead.sla_due_at)}</span>
  );
}

function OutcomeForm({ leadId, onDone }: { leadId: string; onDone: () => void }) {
  const [disposition, setDisposition] = useState("connected");
  const [notes, setNotes] = useState("");
  const [revisitOn, setRevisitOn] = useState("");
  const [callbackAt, setCallbackAt] = useState("");
  const save = useMutation({
    mutationFn: () =>
      recordOutcome(leadId, {
        disposition,
        notes: notes.trim() || null,
        revisit_on: disposition === "revisit_later" ? revisitOn || null : null,
        callback_at: disposition === "call_back_later" && callbackAt ? new Date(callbackAt).toISOString() : null,
        score_feedback: null,
      }),
    onSuccess: () => {
      setNotes("");
      onDone();
    },
  });
  return (
    <form
      className="form-grid"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <label>
        <span>Outcome</span>
        <select value={disposition} onChange={(event) => setDisposition(event.target.value)}>
          {OUTCOMES.map(([code, label]) => (
            <option key={code} value={code}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {disposition === "call_back_later" && (
        <label>
          <span>Call back at</span>
          <input type="datetime-local" value={callbackAt} onChange={(event) => setCallbackAt(event.target.value)} required />
        </label>
      )}
      {disposition === "revisit_later" && (
        <label>
          <span>Revisit on</span>
          <input type="date" value={revisitOn} onChange={(event) => setRevisitOn(event.target.value)} required />
        </label>
      )}
      <label>
        <span>Notes</span>
        <textarea value={notes} onChange={(event) => setNotes(event.target.value)} rows={2} maxLength={4000} />
      </label>
      <div>
        <button type="submit" className="button primary" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save outcome"}
        </button>
      </div>
      {save.data && <p className="alert alert-info">Saved. Lead is now {humanize(save.data.lead_status)}.</p>}
      <ErrorMessage error={save.error} title="Not saved" />
    </form>
  );
}

function Reassign({ leadId, onDone }: { leadId: string; onDone: () => void }) {
  const counsellors = useQuery({ queryKey: ["counsellors"], queryFn: listCounsellors });
  const [staffId, setStaffId] = useState("");
  const move = useMutation({ mutationFn: () => assignLead(leadId, staffId), onSuccess: onDone });
  return (
    <div className="inline-form">
      <label>
        <span>Move to</span>
        <select value={staffId} onChange={(event) => setStaffId(event.target.value)}>
          <option value="">Choose a counsellor</option>
          {(counsellors.data ?? []).map((c) => (
            <option key={c.id} value={c.id}>
              {c.full_name} ({c.open_leads}/{c.max_open_leads}){c.is_available ? "" : " · away"}
            </option>
          ))}
        </select>
      </label>
      <button type="button" className="button" disabled={!staffId || move.isPending} onClick={() => move.mutate()}>
        Move
      </button>
      <ErrorMessage error={move.error} title="Not moved" />
    </div>
  );
}

const SENDER_LABELS: Record<string, string> = { student: "Student", agent: "AI", counsellor: "Counsellor", system: "LQA" };

/** AI or counsellor: take the WhatsApp chat over, reply, or give it back to the AI. */
function ChatPanel({ leadId, chat, onChange }: { leadId: string; chat: ChatInfo; onChange: () => void }) {
  const [text, setText] = useState("");
  const take = useMutation({ mutationFn: () => takeOverChat(leadId), onSuccess: onChange });
  const back = useMutation({ mutationFn: () => handBackChat(leadId), onSuccess: onChange });
  const send = useMutation({
    mutationFn: () => replyToStudent(leadId, text.trim()),
    onSuccess: () => {
      setText("");
      onChange();
    },
  });
  if (chat.mode === "none") {
    return <p className="muted">No open WhatsApp chat with this student. Call them, or start one from All leads.</p>;
  }
  return (
    <div>
      <div className="chat-mode">
        {chat.mode === "counsellor" ? (
          <Badge tone="info">{chat.taken_by ?? "A counsellor"} has the chat: the AI is not answering</Badge>
        ) : (
          <Badge tone="neutral">The AI is answering this chat</Badge>
        )}
        {chat.mode === "ai" ? (
          <button type="button" className="button" disabled={take.isPending} onClick={() => take.mutate()}>
            Take over chat
          </button>
        ) : (
          <button type="button" className="button" disabled={back.isPending} onClick={() => back.mutate()}>
            Hand back to AI
          </button>
        )}
        <span className="small muted">
          {chat.window_open
            ? `Free text allowed until ${formatDateTime(chat.window_ends_at)}`
            : "The student hasn't written in 24 hours: WhatsApp allows only an approved template. Call instead."}
        </span>
      </div>
      {chat.window_open && (
        <form
          className="inline-form"
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            if (text.trim()) send.mutate();
          }}
        >
          <label style={{ flex: 1 }}>
            <span>Reply on WhatsApp</span>
            <textarea value={text} onChange={(event) => setText(event.target.value)} rows={2} maxLength={4000} />
          </label>
          <button type="submit" className="button primary" disabled={send.isPending || !text.trim()}>
            {send.isPending ? "Sending…" : "Send"}
          </button>
        </form>
      )}
      {send.isSuccess && <p className="small muted">Queued: it goes out within a few seconds.</p>}
      <ErrorMessage error={send.error ?? take.error ?? back.error} title="Not done" />
    </div>
  );
}

function LeadPanel({ leadId, isManager }: { leadId: string; isManager: boolean }) {
  const queryClient = useQueryClient();
  const detail = useQuery({ queryKey: ["my-lead", leadId], queryFn: () => getMyLead(leadId) });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["my-lead", leadId] });
    queryClient.invalidateQueries({ queryKey: ["my-leads"] });
    queryClient.invalidateQueries({ queryKey: ["my-lead-counts"] });
  };
  const unread = detail.data?.chat?.unread ?? 0;
  useEffect(() => {
    if (unread > 0) {
      markLeadSeen(leadId)
        .then(() => {
          queryClient.invalidateQueries({ queryKey: ["my-leads"] });
          queryClient.invalidateQueries({ queryKey: ["my-lead-counts"] });
        })
        .catch(() => undefined);
    }
  }, [leadId, unread, queryClient]);
  if (detail.isPending) return <Loading />;
  if (!detail.data) return <ErrorMessage error={detail.error} />;
  const lead = detail.data;
  return (
    <section className="card">
      <h2>
        {lead.full_name ?? DASH} <TierBadge tier={lead.tier} score={lead.score} />
      </h2>
      <dl className="facts">
        <dt>Phone</dt>
        <dd>{lead.phone ? formatPhone(lead.phone) : DASH}</dd>
        <dt>Email</dt>
        <dd>{lead.email ?? DASH}</dd>
        <dt>Programme</dt>
        <dd>{lead.programme_code ?? lead.course_enquired ?? DASH}</dd>
        <dt>Status</dt>
        <dd>{humanize(lead.status)}</dd>
        <dt>Counsellor</dt>
        <dd>{lead.assigned_to ?? DASH}</dd>
        {lead.chat?.handover_label && (
          <>
            <dt>Why it came to you</dt>
            <dd>
              <strong>{lead.chat.handover_label}</strong>
            </dd>
          </>
        )}
        <dt>AI summary</dt>
        <dd>{lead.summary ?? <span className="muted">No conversation summary yet.</span>}</dd>
        {lead.next_best_action && (
          <>
            <dt>Suggested next step</dt>
            <dd>{humanize(lead.next_best_action)}</dd>
          </>
        )}
        <dt>Why this score</dt>
        <dd className="small">{lead.score_reason ?? DASH}</dd>
      </dl>
      {lead.chat?.handover_note && (
        <>
          <h3>AI handover note</h3>
          <pre className="template-text">{lead.chat.handover_note}</pre>
        </>
      )}
      <h3>WhatsApp chat</h3>
      {lead.chat && <ChatPanel leadId={leadId} chat={lead.chat} onChange={refresh} />}
      <h3>Record an outcome</h3>
      <OutcomeForm leadId={leadId} onDone={refresh} />
      {isManager && <Reassign leadId={leadId} onDone={refresh} />}
      <h3>Answers</h3>
      {lead.answers.length === 0 ? (
        <p className="muted">No answers yet.</p>
      ) : (
        <dl className="facts">
          {lead.answers.map((answer) => (
            <div key={answer.data_point} style={{ display: "contents" }}>
              <dt>{answer.label}</dt>
              <dd>
                {answer.answer ?? DASH} <span className="muted small">({humanize(answer.source)})</span>
              </dd>
            </div>
          ))}
        </dl>
      )}
      <h3>Messages</h3>
      {lead.messages.length === 0 ? (
        <p className="muted">No messages.</p>
      ) : (
        <ol className="chat-messages">
          {lead.messages.map((message) => (
            <li key={message.id} className={`bubble ${message.direction === "inbound" ? "bubble-student" : "bubble-agent"}`}>
              <div className="bubble-who">
                {SENDER_LABELS[message.sender] ?? humanize(message.sender)} · {humanize(message.channel)} ·{" "}
                {formatDateTime(message.created_at)}
              </div>
              <div className="bubble-text">{message.content ?? DASH}</div>
            </li>
          ))}
        </ol>
      )}
      {(lead.outcomes.length > 0 || lead.callbacks.length > 0) && <h3>History</h3>}
      <ul>
        {lead.callbacks
          .filter((callback) => callback.status === "pending")
          .map((callback) => (
            <li key={`cb-${callback.id}`}>
              <strong>Call back</strong> {formatDateTime(callback.due_at)}
            </li>
          ))}
        {lead.outcomes.map((outcome) => (
          <li key={outcome.id}>
            {formatDateTime(outcome.created_at)}: <strong>{humanize(outcome.disposition)}</strong>
            {outcome.staff_name ? ` by ${outcome.staff_name}` : ""}
            {outcome.revisit_on ? ` · revisit ${outcome.revisit_on}` : ""}
            {outcome.notes ? <div className="muted small">{outcome.notes}</div> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A counsellor's own shift switch: off shift = no new leads are routed to them. */
function ShiftSwitch({ initial }: { initial: boolean }) {
  const [onShift, setOnShift] = useState(initial);
  const change = useMutation({
    mutationFn: (value: boolean) => setMyAvailability(value),
    onSuccess: (result) => setOnShift(result.is_available),
  });
  return (
    <div className="inline-form">
      <span>{onShift ? "On shift: new leads can be given to you." : "Off shift: no new leads are given to you."}</span>
      <button type="button" className="button" disabled={change.isPending} onClick={() => change.mutate(!onShift)}>
        {onShift ? "Go off shift" : "Go on shift"}
      </button>
      <ErrorMessage error={change.error} title="Not changed" />
    </div>
  );
}

/** Browser alerts for new leads / messages (the browser asks the counsellor once). */
function AlertsSwitch() {
  const supported = typeof Notification !== "undefined";
  const [permission, setPermission] = useState(supported ? Notification.permission : "denied");
  if (!supported || permission === "granted") return null;
  if (permission === "denied") {
    return <p className="small muted">Browser alerts are blocked: allow notifications for this site in the browser settings.</p>;
  }
  return (
    <div className="inline-form">
      <span>Get a browser alert when a new lead or message arrives.</span>
      <button
        type="button"
        className="button"
        onClick={() => {
          Notification.requestPermission()
            .then(setPermission)
            .catch(() => undefined);
        }}
      >
        Turn on alerts
      </button>
    </div>
  );
}

export function MyLeadsPage() {
  const { user } = useAuth();
  const isManager = user?.role === "admin" || user?.role === "manager";
  const [staffId, setStaffId] = useState("");
  const counsellors = useQuery({ queryKey: ["counsellors"], queryFn: listCounsellors, enabled: isManager });
  const queue = useQuery({
    queryKey: ["my-leads", staffId],
    queryFn: () => listMyLeads(staffId || undefined),
    refetchInterval: 60_000,
  });
  const [selected, setSelected] = useState<string | null>(null);
  const rows = queue.data ?? [];
  const current = selected ?? rows[0]?.lead_id ?? null;
  return (
    <div className="page">
      <h1>{isManager ? "Counsellor leads" : "My leads"}</h1>
      <section className="card">
        {user?.role === "counsellor" && <ShiftSwitch initial={user.is_available ?? true} />}
        {user?.role === "counsellor" && <AlertsSwitch />}
        {isManager && (
          <div className="inline-form">
            <label>
              <span>Counsellor</span>
              <select value={staffId} onChange={(event) => setStaffId(event.target.value)}>
                <option value="">Everyone</option>
                {(counsellors.data ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.full_name} ({c.open_leads}/{c.max_open_leads})
                  </option>
                ))}
              </select>
            </label>
          </div>
        )}
        {queue.isPending && <Loading />}
        <ErrorMessage error={queue.error} />
        {queue.data && rows.length === 0 && (
          <p className="muted">No leads waiting. Hot leads and students who ask for a person are assigned here automatically.</p>
        )}
        {rows.length > 0 && (
          <table className="table compact">
            <thead>
              <tr>
                <th>Lead</th>
                <th>Tier</th>
                <th>Deadline</th>
                <th>New messages</th>
                <th>Call back</th>
                {isManager && <th>Counsellor</th>}
              </tr>
            </thead>
            <tbody>
              {rows.map((lead) => (
                <tr key={lead.assignment_id} className={lead.lead_id === current ? "selected" : undefined}>
                  <td>
                    <button type="button" className="link-button" onClick={() => setSelected(lead.lead_id)}>
                      {lead.full_name ?? DASH}
                    </button>
                    <div className="muted small">{lead.programme_code ?? lead.course_enquired ?? ""}</div>
                  </td>
                  <td>
                    <TierBadge tier={lead.tier} score={lead.score} />
                  </td>
                  <td>
                    <Deadline lead={lead} />
                  </td>
                  <td>{(lead.unread ?? 0) > 0 ? <Badge tone="warn">{lead.unread} unread</Badge> : DASH}</td>
                  <td>{lead.next_callback_at ? formatDateTime(lead.next_callback_at) : DASH}</td>
                  {isManager && <td>{lead.counsellor}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {current && <LeadPanel key={current} leadId={current} isManager={isManager} />}
    </div>
  );
}
