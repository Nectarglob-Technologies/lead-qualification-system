import { useQuery } from "@tanstack/react-query";

import { getAiStatus, getHealth, getJobs, getProblems } from "../api/endpoints";
import type { JobStatus } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { Badge } from "../components/Badge";
import { ErrorMessage } from "../components/ErrorMessage";
import { Loading } from "../components/Loading";
import { DASH, formatDateTime, formatInr, humanize } from "../lib/format";

const amount = (value: string | number | null | undefined) =>
  value === null || value === undefined || value === "" ? null : Number(value);

const COMPONENT_LABELS: Record<string, string> = { database: "PostgreSQL", redis: "Memurai" };

function JobResult({ job }: { job: JobStatus }) {
  if (job.running) return <Badge tone="info">Running</Badge>;
  if (job.ok === null || job.ok === undefined) return <span className="muted">Never ran</span>;
  if (!job.ok) {
    return (
      <>
        <Badge tone="bad">Failed</Badge> <span className="small">{job.error ?? ""}</span>
      </>
    );
  }
  const counts = Object.entries(job.summary ?? {})
    .filter(([, value]) => typeof value === "number" || typeof value === "string")
    .filter(([key]) => key !== "finished_at")
    .map(([key, value]) => `${humanize(key)} ${value}`)
    .join(" · ");
  return (
    <>
      <Badge tone="good">OK</Badge> <span className="small muted">{counts || DASH}</span>
    </>
  );
}

export function StatusPage() {
  const { user } = useAuth();
  const health = useQuery({ queryKey: ["health"], queryFn: getHealth, refetchInterval: 30_000 });
  const isAdmin = user?.role === "admin";
  const ai = useQuery({ queryKey: ["ai-status"], queryFn: getAiStatus, enabled: isAdmin });
  const canSeeJobs = user?.role === "admin" || user?.role === "manager";
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: getJobs, enabled: canSeeJobs, refetchInterval: 15_000 });
  const problems = useQuery({ queryKey: ["problems"], queryFn: getProblems, enabled: canSeeJobs, refetchInterval: 60_000 });

  return (
    <div className="page">
      <h1>System status</h1>
      {canSeeJobs && problems.data && (
        <section className="card" aria-label="Needs attention">
          <h2>Needs attention</h2>
          {problems.data.length === 0 ? (
            <p>
              <Badge tone="good">Nothing needs attention</Badge>
            </p>
          ) : (
            <ul>
              {problems.data.map((p) => (
                <li key={p.key}>
                  <Badge tone={p.level === "error" ? "bad" : "warn"}>{p.level === "error" ? "Problem" : "Check"}</Badge> {p.text}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      <section className="card">
        <h2>API</h2>
        {health.isPending && <Loading />}
        <ErrorMessage error={health.error} />
        {health.data && (
          <>
            <p>
              <Badge tone={health.data.status === "ok" ? "good" : "bad"}>
                {health.data.status === "ok" ? "All services up" : "A service is down"}
              </Badge>{" "}
              <span className="muted">
                {health.data.app} {health.data.version} · {health.data.environment} · database
                migration {health.data.migration_version ?? DASH}
              </span>
            </p>
            <table className="table compact">
              <thead>
                <tr>
                  <th>Service</th>
                  <th>Status</th>
                  <th>Response time</th>
                  <th>Problem</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(health.data.checks).map(([name, check]) => (
                  <tr key={name}>
                    <td>{COMPONENT_LABELS[name] ?? humanize(name)}</td>
                    <td>
                      <Badge tone={check.ok ? "good" : "bad"}>{check.ok ? "OK" : "Down"}</Badge>
                    </td>
                    <td>{Math.round(check.latency_ms)} ms</td>
                    <td>{check.error ?? DASH}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>
      {canSeeJobs && (
        <section className="card">
          <h2>Background jobs</h2>
          {jobs.isPending && <Loading />}
          <ErrorMessage error={jobs.error} />
          {jobs.data && !jobs.data.redis_ok && <p className="alert alert-warn">{jobs.data.problem}</p>}
          {jobs.data && (
            <table className="table compact">
              <thead>
                <tr>
                  <th>Job</th>
                  <th>Runs</th>
                  <th>Last run</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {jobs.data.jobs.map((job) => (
                  <tr key={job.name}>
                    <td>
                      <strong>{humanize(job.name)}</strong>
                      <div className="muted small">
                        {job.description} · {job.schedule}
                      </div>
                    </td>
                    <td>{job.runs ?? 0}</td>
                    <td>{job.last_finished ? formatDateTime(job.last_finished) : "Never"}</td>
                    <td>
                      <JobResult job={job} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p className="muted small">
            Jobs run when scripts\run_worker.ps1 and scripts\run_scheduler.ps1 are running.
          </p>
        </section>
      )}
      {isAdmin && (
        <section className="card">
          <h2>AI models (Azure AI Foundry)</h2>
          {ai.isPending && <Loading />}
          <ErrorMessage error={ai.error} />
          {ai.data && (
            <dl className="facts">
              <dt>Provider</dt>
              <dd>{ai.data.provider}</dd>
              <dt>Endpoint</dt>
              <dd>{ai.data.endpoint_host ?? DASH}</dd>
              <dt>API key</dt>
              <dd>{ai.data.api_key_set ? "Set" : "Not set"}</dd>
              <dt>Chat model</dt>
              <dd>
                {ai.data.chat_deployment ?? DASH} ({ai.data.chat_api})
              </dd>
              <dt>Embedding model</dt>
              <dd>{ai.data.embed_deployment ?? DASH}</dd>
              <dt>Spent today</dt>
              <dd>
                {formatInr(amount(ai.data.spent_today_inr))} of{" "}
                {amount(ai.data.daily_budget_inr) ? formatInr(amount(ai.data.daily_budget_inr)) : "no daily limit"}
              </dd>
              <dt>Problems</dt>
              <dd>{ai.data.problems.length ? ai.data.problems.join("; ") : "None"}</dd>
            </dl>
          )}
        </section>
      )}
    </div>
  );
}
