import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { mockApi, type MockCall } from "../mockApi";
import { report } from "../fixtures";
import { renderApp } from "../render";

const FIELDS = { crm_lead_id: "Id of the lead in the CRM", phone: "Mobile / phone", notes: "Counsellor notes", city: "City" };

function file() {
  return new File(["Lead ID,Mobile No.\nCRM1,9820145678\n"], "sample_leads.csv", { type: "text/csv" });
}

function importRoutes(calls: { list: MockCall[] }) {
  return {
    "GET /api/v1/imports/fields": { body: FIELDS },
    "POST /api/v1/imports/leads": (call: MockCall) => {
      calls.list.push(call);
      const dryRun = call.url.searchParams.get("dry_run") === "true";
      return dryRun
        ? { body: report() }
        : {
            body: report({
              dry_run: false,
              batch_id: 8,
              created: 53,
              imported: 53,
              processing: { counts: { kept: 40, merged: 4, excluded: 9 }, leads: {} },
            }),
          };
    },
  };
}

describe("import wizard", () => {
  it("checks first, shows problems and preview, then imports with the checked mapping", async () => {
    const calls = { list: [] as MockCall[] };
    mockApi(importRoutes(calls));
    renderApp("/imports/new", "manager");
    const user = userEvent.setup();

    await user.upload(await screen.findByLabelText(/CSV or Excel/), file());
    expect(screen.queryByRole("button", { name: /^Import \d+ rows/ })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Check file" }));

    expect(await screen.findByText("Would be imported")).toBeInTheDocument();
    expect(screen.getByText("no phone and no email")).toBeInTheDocument();
    expect(screen.getByText("email: possible typo in 'gmial.com'")).toBeInTheDocument();
    expect(calls.list[0].url.searchParams.get("dry_run")).toBe("true");
    expect((calls.list[0].body as FormData).get("mapping")).toBeNull(); // first check: API suggests

    await user.click(screen.getByRole("button", { name: "Import 53 rows" }));
    expect(await screen.findByText(/import #8 finished/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the leads from this file" })).toHaveAttribute("href", "/leads?batch_id=8");
    const real = calls.list[1];
    expect(real.url.searchParams.get("dry_run")).toBe("false");
    expect(JSON.parse(String((real.body as FormData).get("mapping")))).toEqual(report().mapping);
  });

  it("asks for a new check after a column is changed", async () => {
    const calls = { list: [] as MockCall[] };
    mockApi(importRoutes(calls));
    renderApp("/imports/new", "admin");
    const user = userEvent.setup();
    await user.upload(await screen.findByLabelText(/CSV or Excel/), file());
    await user.click(screen.getByRole("button", { name: "Check file" }));
    await screen.findByText("Would be imported");

    await user.selectOptions(screen.getByLabelText("Colour"), "city");
    expect(screen.getByText("The mapping changed: check the file again.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import 53 rows" })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: "Check again" }));
    await screen.findByText("Would be imported");
    expect(JSON.parse(String((calls.list[1].body as FormData).get("mapping"))).Colour).toBe("city");
  });

  it("refuses an old .xls file before uploading", async () => {
    mockApi({ "GET /api/v1/imports/fields": { body: FIELDS } });
    renderApp("/imports/new", "admin");
    const user = userEvent.setup({ applyAccept: false });
    await user.upload(await screen.findByLabelText(/CSV or Excel/), new File(["x"], "old.xls"));
    expect(screen.getByText(/Old Excel files/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Check file" })).toBeDisabled();
  });

  it("shows mapping problems and blocks the import", async () => {
    mockApi({
      "GET /api/v1/imports/fields": { body: FIELDS },
      "POST /api/v1/imports/leads": { body: report({ mapping_problems: ["map a phone or an email column"] }) },
    });
    renderApp("/imports/new", "admin");
    const user = userEvent.setup();
    await user.upload(await screen.findByLabelText(/CSV or Excel/), file());
    await user.click(screen.getByRole("button", { name: "Check file" }));
    const alert = await screen.findByText("Column mapping problems:");
    expect(within(alert.closest("div") as HTMLElement).getByText("map a phone or an email column")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Import 53 rows" })).toBeDisabled();
    expect(screen.getByText("Fix the column mapping problems first.")).toBeInTheDocument();
  });
});
