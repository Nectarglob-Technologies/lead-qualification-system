// The import wizard's state, kept apart from the screen so the rules can be tested:
// 1. choose a file  2. check it (dry run)  3. adjust the mapping (check again)  4. import.
// Importing is only possible right after a successful check of exactly this file + mapping.
import type { ImportKind, ImportReport } from "../api/types";

export const MAX_FILE_BYTES = 10_000_000; // same limits as the API (lead_rules.py)
export const ACCEPTED_EXTENSIONS = [".csv", ".xlsx"];

export type Mapping = Record<string, string | null>;

export interface WizardState {
  kind: ImportKind;
  file: File | null;
  sheet: string;
  mapping: Mapping | null; // null until the first check suggests one
  checked: ImportReport | null; // the last dry run
  checkedKey: string | null; // what that dry run was for
  result: ImportReport | null; // the real import
}

export type WizardAction =
  | { type: "kind"; kind: ImportKind }
  | { type: "file"; file: File | null }
  | { type: "sheet"; sheet: string }
  | { type: "map"; column: string; field: string | null }
  | { type: "checked"; report: ImportReport }
  | { type: "imported"; report: ImportReport }
  | { type: "reset" };

export const initialWizard: WizardState = {
  kind: "leads",
  file: null,
  sheet: "",
  mapping: null,
  checked: null,
  checkedKey: null,
  result: null,
};

function sortedMapping(mapping: Mapping | null): string {
  if (!mapping) return "auto";
  return JSON.stringify(Object.keys(mapping).sort().map((key) => [key, mapping[key]]));
}

/** Identifies "this kind + this file + this sheet + this mapping". */
export function wizardKey(state: Pick<WizardState, "kind" | "file" | "sheet" | "mapping">): string {
  const file = state.file;
  const fileKey = file ? `${file.name}|${file.size}|${file.lastModified}` : "none";
  return [state.kind, fileKey, state.sheet.trim(), sortedMapping(state.mapping)].join("::");
}

export function wizardReducer(state: WizardState, action: WizardAction): WizardState {
  switch (action.type) {
    case "kind":
      return { ...initialWizard, kind: action.kind, file: state.file, sheet: state.sheet };
    case "file":
      return { ...initialWizard, kind: state.kind, file: action.file };
    case "sheet":
      return { ...state, sheet: action.sheet, mapping: null, checked: null, checkedKey: null };
    case "map":
      if (!state.mapping) return state;
      return { ...state, mapping: { ...state.mapping, [action.column]: action.field } };
    case "checked": {
      const mapping = { ...action.report.mapping };
      return {
        ...state,
        mapping,
        checked: action.report,
        checkedKey: wizardKey({ ...state, mapping }),
        result: null,
      };
    }
    case "imported":
      return { ...state, result: action.report };
    case "reset":
      return { ...initialWizard, kind: state.kind };
  }
}

/** A problem with the chosen file found before uploading, or null. */
export function fileProblem(file: File | null): string | null {
  if (!file) return "Choose a CSV or Excel (.xlsx) file.";
  const name = file.name.toLowerCase();
  if (name.endsWith(".xls")) return "Old Excel files (.xls) are not supported: save it as .xlsx or .csv.";
  if (!ACCEPTED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
    return "Only .csv and .xlsx files can be imported.";
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > MAX_FILE_BYTES) return "The file is larger than 10 MB: split it into smaller files.";
  return null;
}

/** The check no longer matches what is on screen (file, sheet or mapping changed). */
export function needsRecheck(state: WizardState): boolean {
  return state.checked !== null && wizardKey(state) !== state.checkedKey;
}

/** Fields chosen for more than one column (the API would refuse the mapping). */
export function duplicateFields(mapping: Mapping | null): string[] {
  const seen = new Map<string, number>();
  for (const field of Object.values(mapping ?? {})) {
    if (field) seen.set(field, (seen.get(field) ?? 0) + 1);
  }
  return [...seen].filter(([, count]) => count > 1).map(([field]) => field).sort();
}

export type ImportBlock =
  | "no_file"
  | "not_checked"
  | "recheck"
  | "mapping_problems"
  | "nothing_to_import"
  | "done";

/** Why "Import" is not possible right now, or null when it is. */
export function importBlock(state: WizardState): ImportBlock | null {
  if (!state.file) return "no_file";
  if (state.result) return "done";
  if (!state.checked) return "not_checked";
  if (needsRecheck(state) || duplicateFields(state.mapping).length) return "recheck";
  if (state.checked.mapping_problems.length) return "mapping_problems";
  if (state.checked.total_rows - state.checked.rejected <= 0) return "nothing_to_import";
  return null;
}

export const BLOCK_MESSAGES: Record<ImportBlock, string> = {
  no_file: "Choose a file first.",
  not_checked: "Check the file first (nothing is saved by the check).",
  recheck: "You changed the file or the mapping: check it again before importing.",
  mapping_problems: "Fix the column mapping problems first.",
  nothing_to_import: "Every row would be rejected: there is nothing to import.",
  done: "This file has been imported.",
};
