import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { createTestLead, listLeads, listProgrammes, listTestLeads, resetTestLead } from "../../api/endpoints";
import type { ConsoleLead, ConsoleLeadIn, ConsoleView, LeadSummary } from "../../api/types";
import { Badge, StatusBadge } from "../../components/Badge";
import { ConfirmButton } from "../../components/ConfirmButton";
import { ErrorMessage } from "../../components/ErrorMessage";
import { formatDateTime } from "../../lib/format";
import { stageLabel } from "../../lib/console";

type Mode = "copy" | "blank";

function NewTestLead({ onCreated }: { onCreated: (view: ConsoleView) => void }) {
  const [mode, setMode] = useState<Mode>("copy");
  const [search, setSearch] = useState("");
  const [template, setTemplate] = useState<LeadSummary | null>(null);
  const [copyAnswers, setCopyAnswers] = useState(false);
  const [name, setName] = useState("");
  const [programme, setProgramme] = useState("");
  const [language, setLanguage] = useState<"" | "en" | "hi">("");

  const term = search.trim();
  const found = useQuery({
    queryKey: ["console-template-search", term],
    queryFn: () => listLeads({ q: term, page: 1, page_size: 8 }),
    enabled: mode === "copy" && term.length >= 2 && !template,
  });
  const programmes = useQuery({
    queryKey: ["programmes", "active"],
    queryFn: listProgrammes,
    enabled: mode === "blank",
  });
  const create = useMutation({
    mutationFn: (body: ConsoleLeadIn) => createTestLead(body),
    onSuccess: (view) => {
      setTemplate(null);
      setSearch("");
      setName("");
      onCreated(view);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    const lang = language || null;
    if (mode === "copy" && template) {
      create.mutate({ template_lead_id: template.id, copy_answers: copyAnswers, preferred_language: lang });
    } else if (mode === "blank" && name.trim()) {
      create.mutate({ full_name: name.trim(), programme_code: programme || null, preferred_language: lang, copy_answers: false });
    }
  }

  const ready = mode === "copy" ? Boolean(template) : Boolean(name.trim());
  return (
    <form className="console-new" onSubmit={submit} aria-label="New test lead">
      <h2>New test lead</h2>
      <div className="radio-row" role="radiogroup" aria-label="Start from">
        <label>
          <input type="radio" name="mode" checked={mode === "copy"} onChange={() => setMode("copy")} /> Copy a lead
        </label>
        <label>
          <input type="radio" name="mode" checked={mode === "blank"} onChange={() => setMode("blank")} /> Blank
        </label>
      </div>
      {mode === "copy" && (
        <>
          {template ? (
            <div className="console-template">
              <strong>{template.full_name ?? template.crm_lead_id}</strong>{" "}
              <span className="muted">
                {template.crm_lead_id} · {template.programme_code ?? "no programme"}
              </span>{" "}
              <button type="button" className="link-button" onClick={() => setTemplate(null)}>
                change
              </button>
            </div>
          ) : (
            <label className="field">
              <span>Find a lead (name or CRM id)</span>
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="e.g. CRM1004" />
            </label>
          )}
          {!template && found.data && (
            <ul className="console-results" aria-label="Leads found">
              {found.data.items.length === 0 && <li className="muted">No leads found.</li>}
              {found.data.items.map((item) => (
                <li key={item.id}>
                  <button type="button" className="link-button" onClick={() => setTemplate(item)}>
                    {item.full_name ?? item.crm_lead_id}
                  </button>{" "}
                  <span className="muted">
                    {item.crm_lead_id} · {item.programme_code ?? "no programme"}
                  </span>
                </li>
              ))}
            </ul>
          )}
          {found.error && <ErrorMessage error={found.error} />}
          <label className="checkbox">
            <input type="checkbox" checked={copyAnswers} onChange={(event) => setCopyAnswers(event.target.checked)} />{" "}
            Copy CRM-note answers (the agent confirms them)
          </label>
        </>
      )}
      {mode === "blank" && (
        <>
          <label className="field">
            <span>Student name</span>
            <input value={name} onChange={(event) => setName(event.target.value)} maxLength={120} />
          </label>
          <label className="field">
            <span>Programme</span>
            <select value={programme} onChange={(event) => setProgramme(event.target.value)}>
              <option value="">No programme</option>
              {(programmes.data?.items ?? []).map((item) => (
                <option key={item.code} value={item.code}>
                  {item.name} ({item.code})
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      <label className="field">
        <span>Language</span>
        <select value={language} onChange={(event) => setLanguage(event.target.value as "" | "en" | "hi")}>
          <option value="">{mode === "copy" ? "As the lead" : "English"}</option>
          <option value="en">English</option>
          <option value="hi">Hindi / Hinglish</option>
        </select>
      </label>
      <button type="submit" className="button primary" disabled={!ready || create.isPending}>
        {create.isPending ? "Creating…" : "Create and start chat"}
      </button>
      <ErrorMessage error={create.error} />
    </form>
  );
}

function LeadRow({ lead, selected, onSelect }: { lead: ConsoleLead; selected: boolean; onSelect: () => void }) {
  return (
    <li className={selected ? "console-lead selected" : "console-lead"}>
      <button type="button" className="link-button" onClick={onSelect} aria-current={selected || undefined}>
        {lead.full_name ?? lead.crm_lead_id}
      </button>{" "}
      {lead.archived ? <Badge>archived</Badge> : <StatusBadge status={lead.status} />}
      <div className="muted small">
        {stageLabel(lead.stage)} · {formatDateTime(lead.created_at)}
      </div>
    </li>
  );
}

export function TestLeadPicker({ selectedId, onSelect }: { selectedId: string | null; onSelect: (id: string | null) => void }) {
  const queryClient = useQueryClient();
  const [showArchived, setShowArchived] = useState(false);
  const leads = useQuery({
    queryKey: ["console-leads", showArchived],
    queryFn: () => listTestLeads(showArchived),
  });
  const reset = useMutation({
    mutationFn: (id: string) => resetTestLead(id),
    onSuccess: (view) => opened(view),
  });

  function opened(view: ConsoleView) {
    queryClient.setQueryData(["console", view.lead.id], view);
    queryClient.invalidateQueries({ queryKey: ["console-leads"] });
    onSelect(view.lead.id);
  }

  return (
    <section className="card console-leads" aria-label="Test leads">
      <NewTestLead onCreated={opened} />
      <h2>Your test leads</h2>
      <label className="checkbox small">
        <input type="checkbox" checked={showArchived} onChange={(event) => setShowArchived(event.target.checked)} />{" "}
        Show archived (reset) copies
      </label>
      <ErrorMessage error={leads.error} />
      {leads.data?.length === 0 && <p className="muted">No test leads yet.</p>}
      <ul className="console-lead-list">
        {(leads.data ?? []).map((lead) => (
          <LeadRow key={lead.id} lead={lead} selected={lead.id === selectedId} onSelect={() => onSelect(lead.id)} />
        ))}
      </ul>
      {selectedId && (
        <div className="actions">
          <ConfirmButton
            label="Reset"
            question="Archive this copy and start again?"
            confirmLabel="Reset"
            disabled={reset.isPending}
            onConfirm={() => reset.mutate(selectedId)}
          />
        </div>
      )}
      <ErrorMessage error={reset.error} title="Reset failed" />
    </section>
  );
}
