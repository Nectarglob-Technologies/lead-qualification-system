// Message templates (Part 4): write, submit and approve the WhatsApp and email templates that
// campaigns use. WhatsApp templates must also be approved by Meta (WhatsApp Manager): this
// page shows the text in Meta's {{1}} {{2}} form to paste there.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { changeTemplateApproval, createTemplate, listTemplates, updateTemplate } from "../api/endpoints";
import type { MessageTemplate } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge, type Tone } from "../components/Badge";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { humanize } from "../lib/format";

/** What LQA can fill in when it sends (same list as the campaign launch check). */
export const FILLABLE: Record<string, string[]> = {
  whatsapp: ["first_name", "programme"],
  email: ["first_name", "programme", "chat_link"],
};
const CHANNELS = ["whatsapp", "email"];
const TONES: Record<string, Tone> = { draft: "neutral", submitted: "info", approved: "good", rejected: "bad" };

export function placeholders(text: string): string[] {
  const found: string[] = [];
  for (const match of text.matchAll(/{{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*}}/g)) {
    if (!found.includes(match[1])) found.push(match[1]);
  }
  return found;
}

export function unsupported(channel: string, subject: string | null, body: string): string[] {
  const allowed = FILLABLE[channel] ?? [];
  return placeholders(`${subject ?? ""} ${body}`).filter((name) => !allowed.includes(name));
}

/** {{first_name}} -> {{1}} in order of first use: the text to paste into WhatsApp Manager. */
export function metaText(body: string): string {
  const order = placeholders(body);
  return body.replace(/{{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*}}/g, (_all, name: string) => `{{${order.indexOf(name) + 1}}}`);
}

function TemplateForm({ template, onDone }: { template?: MessageTemplate; onDone: () => void }) {
  const [code, setCode] = useState(template?.code ?? "");
  const [channel, setChannel] = useState(template?.channel ?? "whatsapp");
  const [language, setLanguage] = useState(template?.language ?? "en");
  const [subject, setSubject] = useState(template?.subject ?? "");
  const [body, setBody] = useState(template?.body ?? "");
  const problems = unsupported(channel, channel === "email" ? subject : null, body);
  const save = useMutation({
    mutationFn: () => {
      const fields = { body, subject: channel === "email" ? subject : undefined };
      if (template) return updateTemplate(template.id, fields);
      return createTemplate({ code, channel, language, ...fields });
    },
    onSuccess: onDone,
  });
  return (
    <form
      className="form-grid"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      {!template && (
        <>
          <label>
            <span>Code (used by cadence steps)</span>
            <input value={code} onChange={(e) => setCode(e.target.value)} required placeholder="reconnect_d0" />
          </label>
          <label>
            <span>Channel</span>
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              {CHANNELS.map((c) => (
                <option key={c} value={c}>
                  {humanize(c)}
                </option>
              ))}
            </select>
          </label>
          <label>
            <span>Language</span>
            <select value={language} onChange={(e) => setLanguage(e.target.value)}>
              <option value="en">English (en)</option>
              <option value="hi">Hindi (hi)</option>
            </select>
          </label>
        </>
      )}
      {channel === "email" && (
        <label>
          <span>Subject</span>
          <input value={subject} onChange={(e) => setSubject(e.target.value)} required maxLength={200} />
        </label>
      )}
      <label>
        <span>Text</span>
        <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={6} required />
      </label>
      <p className="small muted">
        You can use: {(FILLABLE[channel] ?? []).map((v) => `{{${v}}}`).join(", ")}.
        {channel === "email" && " Put {{chat_link}} on its own line to make a button. The unsubscribe footer is added for you."}
      </p>
      {problems.length > 0 && (
        <p className="alert alert-error">LQA can't fill in {problems.map((p) => `{{${p}}}`).join(", ")}. Replace them before saving.</p>
      )}
      {template && template.approval_status !== "draft" && (
        <p className="alert alert-info">Changing the text sets the template back to draft: it must be submitted and approved again.</p>
      )}
      <div>
        <button type="submit" className="button primary" disabled={save.isPending || problems.length > 0}>
          {save.isPending ? "Saving…" : "Save"}
        </button>{" "}
        <button type="button" className="button" onClick={onDone}>
          Cancel
        </button>
      </div>
      <ErrorMessage error={save.error} title="Not saved" />
    </form>
  );
}

function Approval({ template, onDone }: { template: MessageTemplate; onDone: () => void }) {
  const [metaName, setMetaName] = useState(template.provider_template_name ?? template.code);
  const change = useMutation({
    mutationFn: (action: "submit" | "approve" | "reject") =>
      changeTemplateApproval(template.id, action, action === "approve" && template.channel === "whatsapp" ? { provider_template_name: metaName.trim() } : {}),
    onSuccess: onDone,
  });
  const status = template.approval_status;
  return (
    <div className="inline-form">
      {(status === "draft" || status === "rejected") && (
        <button type="button" className="button" disabled={change.isPending} onClick={() => change.mutate("submit")}>
          {template.channel === "whatsapp" ? "Mark as sent to Meta" : "Submit for approval"}
        </button>
      )}
      {status === "submitted" && (
        <>
          {template.channel === "whatsapp" && (
            <label>
              <span>Name in WhatsApp Manager</span>
              <input value={metaName} onChange={(e) => setMetaName(e.target.value)} />
            </label>
          )}
          <button
            type="button"
            className="button primary"
            disabled={change.isPending || (template.channel === "whatsapp" && !metaName.trim())}
            onClick={() => change.mutate("approve")}
          >
            {template.channel === "whatsapp" ? "Meta approved it" : "Approve"}
          </button>
          <button type="button" className="button" disabled={change.isPending} onClick={() => change.mutate("reject")}>
            Rejected
          </button>
        </>
      )}
      <ErrorMessage error={change.error} title="Not changed" />
    </div>
  );
}

export function TemplatesPage() {
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const queryClient = useQueryClient();
  const [channel, setChannel] = useState("");
  const [editing, setEditing] = useState<MessageTemplate | "new" | null>(null);
  const templates = useQuery({ queryKey: ["templates", channel], queryFn: () => listTemplates(channel) });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["templates"] });
  const rows = (templates.data?.items ?? []).filter((t) => CHANNELS.includes(t.channel));
  return (
    <div className="page">
      <h1>Message templates</h1>
      <p className="muted">
        Campaign steps send these. A WhatsApp template needs two approvals: create it in WhatsApp Manager (category Marketing, language
        English = <code>en</code> or Hindi = <code>hi</code>, the text shown under “For Meta”), then record Meta's approval here.
      </p>
      {editing && isAdmin && (
        <section className="card">
          <h2>{editing === "new" ? "New template" : `Edit ${editing.code} (${editing.language})`}</h2>
          <TemplateForm
            template={editing === "new" ? undefined : editing}
            onDone={() => {
              setEditing(null);
              refresh();
            }}
          />
        </section>
      )}
      <section className="card">
        <div className="inline-form">
          <label>
            <span>Channel</span>
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="">WhatsApp and email</option>
              {CHANNELS.map((c) => (
                <option key={c} value={c}>
                  {humanize(c)}
                </option>
              ))}
            </select>
          </label>
          {isAdmin && !editing && (
            <button type="button" className="button primary" onClick={() => setEditing("new")}>
              New template
            </button>
          )}
        </div>
        {templates.isPending && <Loading />}
        <ErrorMessage error={templates.error} />
        {rows.map((t) => {
          const problems = unsupported(t.channel, t.subject, t.body);
          return (
            <article key={t.id} className="card" aria-label={`Template ${t.code} ${t.language}`}>
              <h3>
                {t.code} <span className="muted small">{humanize(t.channel)} · {t.language}</span>{" "}
                <Badge tone={TONES[t.approval_status] ?? "neutral"}>{humanize(t.approval_status)}</Badge>
                {!t.is_active && <Badge tone="warn">Inactive</Badge>}
              </h3>
              {t.subject && (
                <p>
                  <strong>Subject:</strong> {t.subject}
                </p>
              )}
              <pre className="template-text">{t.body}</pre>
              {t.channel === "whatsapp" && (
                <details>
                  <summary>For Meta (paste into WhatsApp Manager)</summary>
                  <pre className="template-text">{metaText(t.body)}</pre>
                  {placeholders(t.body).length > 0 && (
                    <p className="small">
                      {placeholders(t.body).map((name, i) => `{{${i + 1}}} = ${name}`).join(" · ")}. Sample values: “Asha”, “Online MBA”.
                    </p>
                  )}
                  {t.provider_template_name && <p className="small">Meta name: {t.provider_template_name}</p>}
                </details>
              )}
              {problems.length > 0 && (
                <p className="alert alert-error">
                  Uses {problems.map((p) => `{{${p}}}`).join(", ")}, which LQA can't fill in: edit the text before approving.
                </p>
              )}
              {isAdmin && (
                <div className="inline-form">
                  <button type="button" className="button" onClick={() => setEditing(t)}>
                    Edit text
                  </button>
                  <Approval template={t} onDone={refresh} />
                </div>
              )}
            </article>
          );
        })}
      </section>
    </div>
  );
}
