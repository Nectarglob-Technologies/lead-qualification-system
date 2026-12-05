import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";

import { sendConsoleMessage } from "../../api/endpoints";
import type { ChatMessage, ConsoleView, StudentMessageIn } from "../../api/types";
import { Badge, StatusBadge } from "../../components/Badge";
import { ErrorMessage } from "../../components/ErrorMessage";
import { formatDateTime } from "../../lib/format";
import { chatOpen, closeReasonLabel, currentQuickReplies, messageSources, stageLabel, understoodLine } from "../../lib/console";

function Bubble({ message }: { message: ChatMessage }) {
  const fromStudent = message.sender === "student";
  const sources = messageSources(message);
  return (
    <li className={fromStudent ? "bubble bubble-student" : "bubble bubble-agent"}>
      <div className="bubble-who">
        {fromStudent ? "Student" : "Agent"} <span className="muted small">{formatDateTime(message.created_at)}</span>
      </div>
      <div className="bubble-text">{message.content}</div>
      {!fromStudent && (message.quick_replies ?? []).length > 0 && (
        <div className="muted small">Buttons: {(message.quick_replies ?? []).join(" · ")}</div>
      )}
      {!fromStudent &&
        sources.map((source) => (
          <div key={source.chunk_id} className="bubble-source small">
            Source: {source.title}
            {source.section ? ` – ${source.section}` : ""} (passage {source.chunk_id})
          </div>
        ))}
      {fromStudent && <div className="understood small">Understood: {understoodLine(message.understood)}</div>}
    </li>
  );
}

export function ChatPanel({ view }: { view: ConsoleView }) {
  const queryClient = useQueryClient();
  const [text, setText] = useState("");
  const endRef = useRef<HTMLDivElement>(null);
  const leadId = view.lead.id;
  const messages = view.conversation?.messages ?? [];
  const open = chatOpen(view);
  const buttons = currentQuickReplies(view);

  const send = useMutation({
    mutationFn: (message: StudentMessageIn) => sendConsoleMessage(leadId, message),
    onSuccess: (turn) => {
      queryClient.setQueryData(["console", leadId], turn.view);
      queryClient.invalidateQueries({ queryKey: ["console-leads"] });
      setText("");
    },
  });

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages.length]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (text.trim()) send.mutate({ text: text.trim() });
  }

  const stage = view.state.stage;
  return (
    <div className="chat">
      <div className="chat-head">
        <strong>{view.lead.full_name}</strong> <StatusBadge status={view.lead.status} />{" "}
        {view.lead.archived && <Badge>archived</Badge>}
        <div className="muted small">
          {view.lead.crm_lead_id} · {view.lead.programme_code ?? "no programme"} · {stageLabel(stage)}
        </div>
      </div>
      <ol className="chat-messages" aria-label="Messages">
        {messages.map((message) => (
          <Bubble key={message.id} message={message} />
        ))}
      </ol>
      <div ref={endRef} />
      {!open && (
        <div className="alert alert-warn" role="status">
          {view.lead.archived
            ? "This copy was reset (archived). Pick the newer copy to continue."
            : `This conversation is closed${stage === "closed" && view.state.closed_reason ? `: ${closeReasonLabel(view.state.closed_reason)}` : ""}. Use Reset to start again.`}
        </div>
      )}
      {buttons.length > 0 && (
        <div className="quick-replies" role="group" aria-label="Quick replies">
          {buttons.map((label) => (
            <button key={label} type="button" disabled={send.isPending} onClick={() => send.mutate({ quick_reply: label })}>
              {label}
            </button>
          ))}
        </div>
      )}
      <form className="chat-input" onSubmit={submit}>
        <label className="field grow">
          <span>Student message</span>
          <input
            value={text}
            onChange={(event) => setText(event.target.value)}
            disabled={!open || send.isPending}
            maxLength={2000}
            placeholder={open ? "Type as the student, e.g. B.Com 2019, around 64%" : "Conversation closed"}
          />
        </label>
        <button type="submit" className="button primary" disabled={!open || send.isPending || !text.trim()}>
          {send.isPending ? "Sending…" : "Send"}
        </button>
      </form>
      <ErrorMessage error={send.error} title="Message not sent" />
    </div>
  );
}
