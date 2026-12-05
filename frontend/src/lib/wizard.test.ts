import { describe, expect, it } from "vitest";

import { report } from "../test/fixtures";
import {
  duplicateFields,
  fileProblem,
  importBlock,
  initialWizard,
  needsRecheck,
  wizardReducer,
  type WizardAction,
  type WizardState,
} from "./wizard";

const csv = (name = "leads.csv", size = 100) =>
  new File(["x".repeat(size)], name, { type: "text/csv", lastModified: 1 });

function run(...actions: WizardAction[]): WizardState {
  return actions.reduce(wizardReducer, initialWizard);
}

describe("fileProblem", () => {
  it("accepts csv and xlsx", () => {
    expect(fileProblem(csv())).toBeNull();
    expect(fileProblem(csv("LEADS.XLSX"))).toBeNull();
  });
  it("refuses other files, old Excel, empty and too large files", () => {
    expect(fileProblem(null)).toMatch(/Choose/);
    expect(fileProblem(csv("leads.xls"))).toMatch(/\.xls/);
    expect(fileProblem(csv("leads.pdf"))).toMatch(/Only/);
    expect(fileProblem(csv("leads.csv", 0))).toMatch(/empty/);
    const big = { name: "big.csv", size: 10_000_001 } as File;
    expect(fileProblem(big)).toMatch(/10 MB/);
  });
});

describe("wizard", () => {
  it("cannot import before a check", () => {
    expect(importBlock(run())).toBe("no_file");
    expect(importBlock(run({ type: "file", file: csv() }))).toBe("not_checked");
  });

  it("can import right after a clean check, using the suggested mapping", () => {
    const state = run({ type: "file", file: csv() }, { type: "checked", report: report() });
    expect(state.mapping).toEqual(report().mapping);
    expect(importBlock(state)).toBeNull();
  });

  it("needs a new check after the mapping changes", () => {
    const state = run(
      { type: "file", file: csv() },
      { type: "checked", report: report() },
      { type: "map", column: "Colour", field: "city" },
    );
    expect(needsRecheck(state)).toBe(true);
    expect(importBlock(state)).toBe("recheck");
    const again = wizardReducer(state, { type: "checked", report: report({ mapping: state.mapping ?? {} }) });
    expect(importBlock(again)).toBeNull();
  });

  it("starts again when another file is chosen", () => {
    const state = run(
      { type: "file", file: csv() },
      { type: "checked", report: report() },
      { type: "file", file: csv("other.csv") },
    );
    expect(state.checked).toBeNull();
    expect(state.mapping).toBeNull();
    expect(importBlock(state)).toBe("not_checked");
  });

  it("blocks on mapping problems and when every row is rejected", () => {
    const problems = run({ type: "file", file: csv() }, { type: "checked", report: report({ mapping_problems: ["map a phone"] }) });
    expect(importBlock(problems)).toBe("mapping_problems");
    const empty = run({ type: "file", file: csv() }, { type: "checked", report: report({ total_rows: 2, rejected: 2 }) });
    expect(importBlock(empty)).toBe("nothing_to_import");
  });

  it("does not import twice", () => {
    const state = run(
      { type: "file", file: csv() },
      { type: "checked", report: report() },
      { type: "imported", report: report({ dry_run: false }) },
    );
    expect(importBlock(state)).toBe("done");
  });

  it("changing the type keeps the file but needs a new check", () => {
    const state = run(
      { type: "file", file: csv() },
      { type: "checked", report: report() },
      { type: "kind", kind: "crm_history" },
    );
    expect(state.file?.name).toBe("leads.csv");
    expect(state.kind).toBe("crm_history");
    expect(importBlock(state)).toBe("not_checked");
  });

  it("finds a field chosen for two columns", () => {
    expect(duplicateFields({ A: "phone", B: "phone", C: null, D: "email" })).toEqual(["phone"]);
    expect(duplicateFields(null)).toEqual([]);
    const state = run(
      { type: "file", file: csv() },
      { type: "checked", report: report() },
      { type: "map", column: "Remarks", field: "phone" },
    );
    expect(importBlock(state)).toBe("recheck");
  });
});
