import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { analyseTestLead, scoreTestLead, searchKnowledge } from "../../api/endpoints";
import type { ConsoleView, JsonObject } from "../../api/types";
import { Badge, StatusBadge, TierBadge, type Tone } from "../../components/Badge";
import { ErrorMessage } from "../../components/ErrorMessage";
import { DASH, formatDateTime, humanize, yesNo } from "../../lib/format";
import {
  closeReasonLabel,
  KNOWLEDGE_LABELS,
  knowledgeEntries,
  listOf,
  percent,
  reasonText,
  savedAnswerLine,
  SENTIMENT_LABELS,
  sourceLabel,
  stageLabel,
} from "../../lib/console";
import { breakdownOf, DIMENSION_ORDER, overrideLines, points, signed, tierLabel, triggerLabel, weightedLine } from "../../lib/scores";

const TABS = ["Status", "Summary", "Score", "Answers", "Eligibility", "Knowledge", "Objections", "Handover"] as const;

const SENTIMENT_TONES: Record<string, Tone> = { positive: "good", neutral: "neutral", negative: "warn", opt_out: "bad" };
type Tab = (typeof TABS)[number];

const ELIGIBILITY_TONES: Record<string, Tone> = {
  eligible: "good",
  not_eligible: "bad",
  needs_review: "warn",
  incomplete: "info",
};

function StatusTab({ view }: { view: ConsoleView }) {
  const state = view.state;
  const turns = typeof state.turns === "number" ? state.turns : 0;
  const offer = state.offer as JsonObject | null | undefined;
  return (
    <dl className="facts">
      <dt>Conversation</dt>
      <dd>
        {stageLabel(state.stage)}
        {state.closed_reason ? ` – ${closeReasonLabel(state.closed_reason)}` : ""}
      </dd>
      <dt>Lead status</dt>
      <dd>
        <StatusBadge status={view.lead.status} />
        {view.lead.close_reason && <span className="muted"> {closeReasonLabel(view.lead.close_reason)}</span>}
      </dd>
      <dt>Qualified</dt>
      <dd>{state.qualified ? <Badge tone="good">Yes</Badge> : "Not yet"}</dd>
      <dt>Asking now</dt>
      <dd>{state.current ? humanize(String(state.current)) : DASH}</dd>
      {offer && (
        <>
          <dt>Offered programme</dt>
          <dd>{String(offer.programme_name ?? offer.programme_code)}</dd>
        </>
      )}
      <dt>Student messages</dt>
      <dd>{turns} of 40</dd>
      <dt>Language</dt>
      <dd>{state.language === "hi" ? "Hindi / Hinglish" : "English"}</dd>
      <dt>Do not contact</dt>
      <dd>{view.conversation?.lead.do_not_contact ? <Badge tone="bad">Yes (said stop)</Badge> : "No"}</dd>
      <dt>Consent</dt>
      <dd>
        {view.consents.length === 0
          ? DASH
          : view.consents.map((c, index) => (
              <div key={index}>
                {humanize(c.status)} ({c.channel}, {humanize(c.source)}) {formatDateTime(c.at)}
              </div>
            ))}
      </dd>
      <dt>AI</dt>
      <dd>{view.ai.note}</dd>
      <dt>Test copy</dt>
      <dd className="muted">
        {view.lead.crm_lead_id}
        {view.start.copy_answers ? " · CRM-note answers copied" : ""}
      </dd>
    </dl>
  );
}

function SummaryTab({ view }: { view: ConsoleView }) {
  const queryClient = useQueryClient();
  const analyse = useMutation({
    mutationFn: () => analyseTestLead(view.lead.id),
    onSuccess: (fresh) => queryClient.setQueryData(["console", view.lead.id], fresh),
  });
  const analysis = view.analysis;
  const button = (
    <button type="button" className="button" disabled={analyse.isPending || !view.conversation} onClick={() => analyse.mutate()}>
      {analyse.isPending ? "Analysing…" : "Analyse now"}
    </button>
  );
  if (!analysis) {
    return (
      <>
        <p className="muted">
          No analysis yet. It runs by itself when the student is handed over, when every question is asked, or when the chat
          closes. You can also run it now.
        </p>
        {button}
        <ErrorMessage error={analyse.error} title="Analysis failed" />
      </>
    );
  }
  const saved = analysis.answers_saved ?? [];
  const dropped = analysis.dropped ?? [];
  return (
    <>
      <p className="console-summary">{analysis.summary}</p>
      <dl className="facts">
        <dt>Sentiment</dt>
        <dd>
          {analysis.sentiment ? (
            <Badge tone={SENTIMENT_TONES[analysis.sentiment] ?? "neutral"}>{SENTIMENT_LABELS[analysis.sentiment] ?? humanize(analysis.sentiment)}</Badge>
          ) : (
            DASH
          )}
        </dd>
        <dt>Next best action</dt>
        <dd>
          <strong>{analysis.next_best_action_label ?? humanize(analysis.next_best_action)}</strong>
          <div className="muted small">Advice only: nothing happens automatically.</div>
        </dd>
        <dt>Concerns</dt>
        <dd>
          {analysis.objections.length === 0
            ? DASH
            : analysis.objections.map((o) => (
                <div key={o.kind}>
                  {humanize(o.kind)} {o.resolved ? <Badge tone="good">resolved</Badge> : <Badge tone="warn">not resolved</Badge>}
                  {o.note && <span className="muted small"> {o.note}</span>}
                </div>
              ))}
        </dd>
        <dt>Key facts</dt>
        <dd>
          {(analysis.key_facts ?? []).length === 0 ? (
            DASH
          ) : (
            <ul className="small">
              {(analysis.key_facts ?? []).map((fact) => (
                <li key={fact}>“{fact}”</li>
              ))}
            </ul>
          )}
        </dd>
        <dt>Answers filled</dt>
        <dd>{saved.length === 0 ? DASH : saved.map((a, index) => <div key={index}>{savedAnswerLine(a)}</div>)}</dd>
        <dt>How</dt>
        <dd className="small">
          {analysis.method === "ai" ? `AI (${analysis.prompt ?? analysis.model})` : "Rules (AI off or failed)"}
          {analysis.ai && analysis.ai.startsWith("failed") ? ` – AI ${analysis.ai}` : ""} · {analysis.trigger === "milestone" ? "automatic" : "on demand"} ·{" "}
          {formatDateTime(analysis.created_at)}
          {analysis.cost_inr !== null && analysis.cost_inr !== undefined ? ` · ₹${analysis.cost_inr.toFixed(2)}` : ""} · analysis {view.analyses}
        </dd>
      </dl>
      {dropped.length > 0 && (
        <details className="small">
          <summary>Removed by the checks ({dropped.length})</summary>
          <ul>
            {dropped.map((item, index) => (
              <li key={index}>{item}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="actions">{button}</div>
      <ErrorMessage error={analyse.error} title="Analysis failed" />
    </>
  );
}

function ScoreTab({ view }: { view: ConsoleView }) {
  const queryClient = useQueryClient();
  const score = useMutation({
    mutationFn: () => scoreTestLead(view.lead.id),
    onSuccess: (fresh) => queryClient.setQueryData(["console", view.lead.id], fresh),
  });
  const history = view.scores ?? [];
  const latest = history[0];
  const button = (
    <button type="button" className="button" disabled={score.isPending} onClick={() => score.mutate()}>
      {score.isPending ? "Scoring…" : "Score now"}
    </button>
  );
  if (!latest) {
    return (
      <>
        <p className="muted">
          Not scored yet. The score is worked out by itself after each answer, when eligibility or the conversation stage
          changes, and after each analysis. You can also score now.
        </p>
        {button}
        <ErrorMessage error={score.error} title="Scoring failed" />
      </>
    );
  }
  const b = breakdownOf(latest.breakdown);
  const overrides = overrideLines(b);
  return (
    <>
      <p>
        <TierBadge tier={latest.tier_final} score={latest.final_score} />{" "}
        {latest.tier_calculated !== latest.tier_final && latest.tier_final !== "disqualified" && (
          <span className="muted small">calculated {tierLabel(latest.tier_calculated)}, changed by a rule</span>
        )}
      </p>
      <table className="table small">
        <thead>
          <tr>
            <th>Part</th>
            <th className="num">Score</th>
            <th>Counts as</th>
          </tr>
        </thead>
        <tbody>
          {DIMENSION_ORDER.map((d) => {
            const part = b.dimensions?.[d];
            if (!part) return null;
            return (
              <tr key={d}>
                <td>
                  <strong>{d.charAt(0).toUpperCase() + d.slice(1)}</strong>
                  {part.items.map((item) => (
                    <div key={item.data_point} className="muted">
                      {item.label}: {item.answer ?? "not answered"} ({points(item.points)} of {points(item.max_points)})
                    </div>
                  ))}
                </td>
                <td className="num">{points(part.score)}</td>
                <td>{weightedLine(part.score, b.weights?.[d])}</td>
              </tr>
            );
          })}
          <tr>
            <td>
              <strong>BANT</strong>
            </td>
            <td className="num">{points(b.bant)}</td>
            <td />
          </tr>
          <tr>
            <td>
              <strong>Engagement</strong>
              {(b.engagement_rules ?? []).map((rule) => (
                <div key={rule.code} className="muted">
                  {rule.description} ({signed(rule.points)})
                </div>
              ))}
              {(b.engagement_rules ?? []).length === 0 && <div className="muted">No engagement rule applies</div>}
            </td>
            <td className="num">{signed(b.engagement)}</td>
            <td className="muted">kept within the version's limits</td>
          </tr>
          <tr>
            <td>
              <strong>Final</strong>
            </td>
            <td className="num">
              <strong>{points(latest.final_score)}</strong>
            </td>
            <td>{tierLabel(latest.tier_calculated)} by the cut-offs</td>
          </tr>
        </tbody>
      </table>
      <dl className="facts">
        <dt>Rules that changed the tier</dt>
        <dd>{overrides.length === 0 ? DASH : overrides.map((line) => <div key={line}>{line}</div>)}</dd>
        {(b.disqualified ?? []).length > 0 && (
          <>
            <dt>Disqualified because</dt>
            <dd>
              {(b.disqualified ?? []).map((why) => (
                <div key={why}>{why}</div>
              ))}
              <div className="muted small">The score is still kept. Scoring never changes the lead's status.</div>
            </dd>
          </>
        )}
        <dt>Version</dt>
        <dd>
          {latest.version_label ?? b.version ?? DASH} · {triggerLabel(latest.trigger)} · {formatDateTime(latest.created_at)}
        </dd>
      </dl>
      {history.length > 1 && (
        <details className="small">
          <summary>History ({history.length})</summary>
          <ul>
            {history.map((row) => (
              <li key={row.id}>
                {formatDateTime(row.created_at)}: <strong>{points(row.final_score)}</strong> {tierLabel(row.tier_final)} ({triggerLabel(row.trigger)})
                {row.reason && <div className="muted">{row.reason}</div>}
              </li>
            ))}
          </ul>
        </details>
      )}
      <div className="actions">{button}</div>
      <ErrorMessage error={score.error} title="Scoring failed" />
    </>
  );
}

function AnswersTab({ view }: { view: ConsoleView }) {
  return (
    <>
      {view.missing_required.length > 0 && (
        <div className="alert alert-warn">
          Still needed: {view.missing_required.map((m) => m.label).join(", ")}
        </div>
      )}
      {view.answers.length === 0 ? (
        <p className="muted">No answers yet.</p>
      ) : (
        <div className="table-scroll">
          <table className="table compact">
            <thead>
              <tr>
                <th>Question</th>
                <th>Answer</th>
                <th>From</th>
                <th className="num">Sure</th>
              </tr>
            </thead>
            <tbody>
              {view.answers.map((a) => (
                <tr key={a.data_point}>
                  <td>
                    {a.label}
                    {a.required && <span className="muted"> *</span>}
                  </td>
                  <td>{a.value ?? DASH}</td>
                  <td>
                    {sourceLabel(a.source)}
                    {!a.confirmed && <Badge tone="warn">not confirmed</Badge>}
                    {a.message_id && <div className="muted small">message {a.message_id}</div>}
                  </td>
                  <td className="num">{percent(a.confidence)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted small">* required for this programme</p>
    </>
  );
}

function EligibilityTab({ view }: { view: ConsoleView }) {
  const live = view.state.eligibility as JsonObject | null | undefined;
  return (
    <>
      {live && (
        <p>
          Latest check: <strong>{humanize(String(live.outcome))}</strong>
          {live.summary ? <span className="muted"> – {String(live.summary)}</span> : null}
        </p>
      )}
      {listOf(view.state.declined).length > 0 && (
        <p className="muted">Offers declined: {listOf(view.state.declined).join(", ")}</p>
      )}
      {view.eligibility.length === 0 ? (
        <p className="muted">No saved results yet (they are saved once the result is clear).</p>
      ) : (
        view.eligibility.map((row) => (
          <div key={row.programme_code} className="console-eligibility">
            <div>
              <strong>{row.programme_name ?? row.programme_code}</strong>{" "}
              <Badge tone={ELIGIBILITY_TONES[row.status] ?? "neutral"}>{humanize(row.status)}</Badge>{" "}
              {row.is_lead_programme && <Badge tone="info">lead's programme</Badge>}{" "}
              <span className="muted small">by {humanize(row.checked_by)}</span>
            </div>
            <ul className="small">
              {row.reasons.map((reason, index) => (
                <li key={index}>{reasonText(reason)}</li>
              ))}
            </ul>
          </div>
        ))
      )}
    </>
  );
}

function KnowledgeTab({ view }: { view: ConsoleView }) {
  const entries = knowledgeEntries(view.conversation?.messages ?? []);
  const preview = useMutation({
    mutationFn: (question: string) => searchKnowledge(question, view.lead.programme_code),
  });
  const [previewFor, setPreviewFor] = useState<number | null>(null);
  if (entries.length === 0) return <p className="muted">No questions or concerns yet.</p>;
  return (
    <>
      {entries.map((entry) => (
        <div key={entry.messageId} className="console-knowledge">
          <div>
            <strong>“{entry.question}”</strong>
          </div>
          <div>
            <Badge tone={entry.status === "answered" ? "good" : entry.status === "blocked" ? "bad" : "neutral"}>
              {KNOWLEDGE_LABELS[entry.status] ?? humanize(entry.status)}
            </Badge>
            {entry.reason && entry.status !== "answered" && <span className="muted small"> {entry.reason}</span>}
          </div>
          {entry.sources.map((source) => (
            <div key={source.chunk_id} className="small">
              Source: {source.title}
              {source.section ? ` – ${source.section}` : ""} (passage {source.chunk_id})
            </div>
          ))}
          {entry.status !== "answered" && (
            <button
              type="button"
              className="link-button small"
              disabled={preview.isPending}
              onClick={() => {
                setPreviewFor(entry.messageId);
                preview.mutate(entry.question);
              }}
            >
              Show passages
            </button>
          )}
          {previewFor === entry.messageId && preview.data && (
            <ol className="small console-passages" aria-label="Passages found">
              {preview.data.results.length === 0 && <li className="muted">Nothing found in the knowledge base.</li>}
              {preview.data.results.map((hit) => (
                <li key={hit.chunk_id}>
                  <strong>{hit.title}</strong>
                  {hit.section ? ` – ${hit.section}` : ""}: {hit.content.slice(0, 240)}
                  {hit.content.length > 240 ? "…" : ""}
                </li>
              ))}
            </ol>
          )}
          {previewFor === entry.messageId && <ErrorMessage error={preview.error} />}
        </div>
      ))}
      <p className="muted small">“Show passages” uses the word search only: no AI is called.</p>
    </>
  );
}

function ObjectionsTab({ view }: { view: ConsoleView }) {
  const fee = view.answers.find((a) => a.data_point === "fee_fit");
  if (view.objections.length === 0) return <p className="muted">No concerns raised yet.</p>;
  return (
    <>
      <table className="table compact">
        <thead>
          <tr>
            <th>Concern</th>
            <th>Words</th>
            <th>Found by</th>
            <th>Again?</th>
          </tr>
        </thead>
        <tbody>
          {view.objections.map((o, index) => (
            <tr key={index}>
              <td>{humanize(o.kind)}</td>
              <td>{o.phrase || DASH}</td>
              <td>{o.detected_by === "ai" ? "AI" : "word list"}</td>
              <td>{o.repeated ? <Badge tone="warn">repeated</Badge> : "first time"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {view.objections.some((o) => o.kind === "fees") && (
        <p className="small">
          Fee answer: {fee ? fee.value : "not recorded"}
          {fee?.option === "cannot_afford" ? " (recorded after the EMI / loan options)" : ""}
        </p>
      )}
    </>
  );
}

function HandoverTab({ view }: { view: ConsoleView }) {
  const handover = view.handover;
  const note = (handover?.note ?? null) as JsonObject | null;
  if (!handover) return <p className="muted">No handover yet. It happens when the student asks for a person or a call.</p>;
  if (!note) return <p>Handover requested ({humanize(String(handover.reason))}).</p>;
  const answers = (note.answers ?? {}) as Record<string, string>;
  return (
    <dl className="facts">
      <dt>Why</dt>
      <dd>{String(note.reason_text ?? note.reason)}</dd>
      {typeof note.summary === "string" && (
        <>
          <dt>Summary</dt>
          <dd>{note.summary}</dd>
          <dt>Next action</dt>
          <dd>{String(note.next_best_action_label ?? humanize(String(note.next_best_action ?? "")))}</dd>
        </>
      )}
      <dt>Programme</dt>
      <dd>{String(note.programme ?? DASH)}</dd>
      <dt>Call at</dt>
      <dd>{note.preferred_time ? String(note.preferred_time) : DASH}</dd>
      <dt>Eligibility</dt>
      <dd>
        {note.eligibility ? humanize(String(note.eligibility)) : DASH}
        {note.eligibility_summary ? <div className="muted small">{String(note.eligibility_summary)}</div> : null}
      </dd>
      <dt>Qualified</dt>
      <dd>{yesNo(Boolean(note.qualified))}</dd>
      <dt>Answers</dt>
      <dd>
        {Object.keys(answers).length === 0 ? (
          DASH
        ) : (
          <ul className="small">
            {Object.entries(answers).map(([label, value]) => (
              <li key={label}>
                {label}: {value}
              </li>
            ))}
          </ul>
        )}
      </dd>
      <dt>Open questions</dt>
      <dd>{listOf(note.open_questions).join(" · ") || DASH}</dd>
      <dt>Concerns</dt>
      <dd>{listOf(note.objections).map(humanize).join(", ") || DASH}</dd>
      <dt>Student messages</dt>
      <dd>{String(note.student_messages ?? DASH)}</dd>
    </dl>
  );
}

export function DetailsTabs({ view }: { view: ConsoleView }) {
  const [tab, setTab] = useState<Tab>("Status");
  const counts: Partial<Record<Tab, number>> = {
    Answers: view.answers.length,
    Objections: view.objections.length,
    Knowledge: knowledgeEntries(view.conversation?.messages ?? []).length,
  };
  return (
    <div>
      <div className="tabs" role="tablist" aria-label="Details">
        {TABS.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            aria-selected={tab === name}
            className={tab === name ? "tab active" : "tab"}
            onClick={() => setTab(name)}
          >
            {name}
            {counts[name] ? ` (${counts[name]})` : ""}
            {name === "Handover" && view.handover ? " ●" : ""}
            {name === "Summary" && view.analysis ? " ●" : ""}
            {name === "Score" && view.lead.current_tier ? ` (${tierLabel(view.lead.current_tier)})` : ""}
          </button>
        ))}
      </div>
      <div role="tabpanel" aria-label={tab}>
        {tab === "Status" && <StatusTab view={view} />}
        {tab === "Summary" && <SummaryTab view={view} />}
        {tab === "Score" && <ScoreTab view={view} />}
        {tab === "Answers" && <AnswersTab view={view} />}
        {tab === "Eligibility" && <EligibilityTab view={view} />}
        {tab === "Knowledge" && <KnowledgeTab view={view} />}
        {tab === "Objections" && <ObjectionsTab view={view} />}
        {tab === "Handover" && <HandoverTab view={view} />}
      </div>
    </div>
  );
}
