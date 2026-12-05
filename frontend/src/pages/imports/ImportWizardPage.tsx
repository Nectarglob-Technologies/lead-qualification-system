import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useReducer, useRef } from "react";

import { getImportFields, importFile } from "../../api/endpoints";
import type { ImportKind, ImportReport } from "../../api/types";
import { ErrorMessage } from "../../components/ErrorMessage";
import { formatNumber } from "../../lib/format";
import {
  BLOCK_MESSAGES,
  duplicateFields,
  fileProblem,
  importBlock,
  initialWizard,
  needsRecheck,
  wizardReducer,
} from "../../lib/wizard";
import { MappingTable } from "./MappingTable";
import { ReportView } from "./ReportView";

const KIND_HELP: Record<ImportKind, string> = {
  leads: "One row per lead (a CRM export). Leads are matched by CRM lead id; the same file again updates them.",
  crm_history:
    "Past calls and notes, several rows per lead. Each row is matched to a lead by CRM lead id, phone or email.",
};

export function ImportWizardPage() {
  const [state, dispatch] = useReducer(wizardReducer, initialWizard);
  const fileInput = useRef<HTMLInputElement>(null);
  const queryClient = useQueryClient();
  const fields = useQuery({ queryKey: ["import-fields"], queryFn: getImportFields, staleTime: Infinity });

  const check = useMutation({
    mutationFn: () =>
      importFile({
        kind: state.kind,
        file: state.file as File,
        mapping: state.mapping,
        sheet: state.sheet || null,
        dryRun: true,
      }),
    onSuccess: (report: ImportReport) => {
      dispatch({ type: "checked", report });
      queryClient.invalidateQueries({ queryKey: ["imports"] });
    },
  });
  const run = useMutation({
    mutationFn: () =>
      importFile({
        kind: state.kind,
        file: state.file as File,
        mapping: state.mapping,
        sheet: state.sheet || null,
        dryRun: false,
      }),
    onSuccess: (report: ImportReport) => {
      dispatch({ type: "imported", report });
      queryClient.invalidateQueries({ queryKey: ["imports"] });
      queryClient.invalidateQueries({ queryKey: ["leads"] });
      queryClient.invalidateQueries({ queryKey: ["duplicates"] });
    },
  });

  const busy = check.isPending || run.isPending;
  const problem = state.file ? fileProblem(state.file) : null;
  const block = importBlock(state);
  const duplicates = duplicateFields(state.mapping);
  const stale = needsRecheck(state);
  const isExcel = state.file?.name.toLowerCase().endsWith(".xlsx") ?? false;

  function startOver() {
    dispatch({ type: "reset" });
    check.reset();
    run.reset();
    if (fileInput.current) fileInput.current.value = "";
  }

  return (
    <div className="page">
      <h1>Import a file</h1>
      <ol className="steps" aria-label="Steps">
        <li className={state.file ? "done" : "current"}>Choose file</li>
        <li className={state.checked ? "done" : state.file ? "current" : ""}>Check (nothing saved)</li>
        <li className={state.result ? "done" : state.checked ? "current" : ""}>Import</li>
      </ol>

      <section className="card">
        <h2>1. File</h2>
        <fieldset className="radio-row" disabled={busy || !!state.result}>
          <legend>What is in the file?</legend>
          {(["leads", "crm_history"] as const).map((kind) => (
            <label key={kind}>
              <input
                type="radio"
                name="kind"
                value={kind}
                checked={state.kind === kind}
                onChange={() => dispatch({ type: "kind", kind })}
              />{" "}
              {kind === "leads" ? "Leads" : "CRM call history"}
            </label>
          ))}
        </fieldset>
        <p className="muted">{KIND_HELP[state.kind]}</p>
        <label className="field">
          <span>CSV or Excel (.xlsx) file, up to 10 MB and 20,000 rows</span>
          <input
            ref={fileInput}
            type="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            disabled={busy || !!state.result}
            onChange={(event) => dispatch({ type: "file", file: event.target.files?.[0] ?? null })}
          />
        </label>
        {isExcel && (
          <label className="field small">
            <span>Sheet name (empty = first sheet)</span>
            <input
              type="text"
              value={state.sheet}
              maxLength={100}
              disabled={busy || !!state.result}
              onChange={(event) => dispatch({ type: "sheet", sheet: event.target.value })}
            />
          </label>
        )}
        {problem && <div className="alert alert-error">{problem}</div>}
        <div className="actions">
          <button
            type="button"
            className={state.checked && !stale ? undefined : "primary"}
            disabled={!state.file || !!problem || busy || !!state.result || duplicates.length > 0}
            onClick={() => check.mutate()}
          >
            {check.isPending ? "Checking…" : state.checked ? "Check again" : "Check file"}
          </button>
          {(state.file || state.checked) && (
            <button type="button" onClick={startOver} disabled={busy}>
              Start over
            </button>
          )}
        </div>
        <ErrorMessage error={check.error} title="Check failed" />
      </section>

      {state.checked && !state.result && (
        <section className="card">
          <h2>2. Check result</h2>
          <ReportView report={state.checked} />
          <div className="actions">
            <button
              type="button"
              className="primary"
              disabled={block !== null || busy}
              onClick={() => run.mutate()}
            >
              {run.isPending
                ? "Importing… (cleaning and ranking can take a minute)"
                : `Import ${formatNumber(state.checked.total_rows - state.checked.rejected)} rows`}
            </button>
            {block && block !== "done" && <span className="muted">{BLOCK_MESSAGES[block]}</span>}
          </div>
          <ErrorMessage error={run.error} title="Import failed" />
        </section>
      )}

      {state.mapping && state.checked && !state.result && (
        <section className="card">
          <h2>3. Columns</h2>
          <p className="muted">
            Matched automatically by column name. Change a column if it is wrong, then check again.
            {state.checked.unmapped_columns.length > 0 &&
              ` Not used: ${state.checked.unmapped_columns.join(", ")}.`}
          </p>
          {fields.data ? (
            <MappingTable
              mapping={state.mapping}
              fields={fields.data}
              duplicates={duplicates}
              disabled={busy || !!state.result}
              onChange={(column, field) => dispatch({ type: "map", column, field })}
            />
          ) : (
            <ErrorMessage error={fields.error} />
          )}
          {stale && (
            <div className="actions">
              <span className="alert alert-warn inline-alert">The mapping changed: check the file again.</span>
              <button
                type="button"
                className="primary"
                disabled={busy || duplicates.length > 0}
                onClick={() => check.mutate()}
              >
                {check.isPending ? "Checking…" : "Check again with these columns"}
              </button>
            </div>
          )}
        </section>
      )}

      {state.result && (
        <section className="card">
          <h2>Imported</h2>
          <div className="alert alert-success" role="status">
            {state.result.file_name}: import #{state.result.batch_id} finished.
          </div>
          <ReportView report={state.result} />
          <div className="actions">
            <button type="button" onClick={startOver}>
              Import another file
            </button>
          </div>
        </section>
      )}
    </div>
  );
}
