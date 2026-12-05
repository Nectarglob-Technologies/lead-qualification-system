import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { SESSION_KEY } from "../../auth/session";
import { apiError, mockApi } from "../mockApi";
import { lead, page, token } from "../fixtures";
import { renderApp } from "../render";

describe("login", () => {
  it("logs in and opens the leads list for a manager", async () => {
    const calls = mockApi({
      "POST /api/v1/auth/login": { body: token("manager") },
      "GET /api/v1/leads": { body: page([lead()]) },
      "GET /api/v1/programmes": { body: page([]) },
    });
    renderApp("/leads", null);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "manager@example.com");
    await user.type(screen.getByLabelText("Password"), "secret-password");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("link", { name: "Priya Sharma" })).toBeInTheDocument();
    expect(calls.find((call) => call.path === "/api/v1/auth/login")?.body).toEqual({
      email: "manager@example.com",
      password: "secret-password",
    });
    const leadsCall = calls.find((call) => call.path === "/api/v1/leads");
    expect(leadsCall?.headers.Authorization).toBe("Bearer token-manager");
    expect(window.sessionStorage.getItem(SESSION_KEY)).toContain("token-manager");
  });

  it("shows the API's message on a wrong password", async () => {
    mockApi({ "POST /api/v1/auth/login": apiError(401, "invalid_credentials", "Email or password is wrong.") });
    renderApp("/login", null);
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "a@example.com");
    await user.type(screen.getByLabelText("Password"), "nope");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is wrong.");
    expect(screen.getByLabelText("Password")).toHaveValue("");
  });

  it("sends a logged-out visitor to the login page", async () => {
    mockApi({});
    renderApp("/leads", null);
    expect(await screen.findByRole("button", { name: "Log in" })).toBeInTheDocument();
  });

  it("ends the session when the API says the token is no longer valid", async () => {
    mockApi({
      "GET /api/v1/leads": apiError(401, "not_authenticated", "Please log in."),
      "GET /api/v1/programmes": apiError(401, "not_authenticated", "Please log in."),
    });
    renderApp("/leads", "admin");
    expect(await screen.findByText("Your session ended. Please log in again.")).toBeInTheDocument();
    expect(window.sessionStorage.getItem(SESSION_KEY)).toBeNull();
  });

  it("logs out", async () => {
    const calls = mockApi({
      "GET /api/v1/leads": { body: page([]) },
      "GET /api/v1/programmes": { body: page([]) },
      "POST /api/v1/auth/logout": { status: 204 },
    });
    renderApp("/leads", "admin");
    await userEvent.setup().click(await screen.findByRole("button", { name: "Log out" }));
    expect(await screen.findByRole("button", { name: "Log in" })).toBeInTheDocument();
    expect(calls.some((call) => call.path === "/api/v1/auth/logout")).toBe(true);
    await waitFor(() => expect(window.sessionStorage.getItem(SESSION_KEY)).toBeNull());
  });
});

describe("roles", () => {
  it("gives a counsellor My leads, status and password in the menu, and blocks other lead screens", async () => {
    mockApi({ "GET /health": { body: { status: "ok", checks: {}, app: "LQ", version: "0.1.0", environment: "development", migration_version: "0003" } } });
    renderApp("/leads", "counsellor");
    expect(await screen.findByText("Not available")).toBeInTheDocument();
    const menu = screen.getByRole("navigation", { name: "Main" });
    expect(menu).toHaveTextContent("System status");
    expect(menu).toHaveTextContent("My leads");
    expect(menu).not.toHaveTextContent("All leads");
    expect(menu).not.toHaveTextContent("Import file");
    expect(menu).not.toHaveTextContent("Campaigns");
  });
});

describe("change password", () => {
  it("checks the repeat locally and keeps the new token", async () => {
    const calls = mockApi({ "POST /api/v1/auth/change-password": { body: token("admin") } });
    renderApp("/account/password", "admin");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Current password"), "old-password-1");
    await user.type(screen.getByLabelText("New password"), "new-password-123");
    await user.type(screen.getByLabelText("Repeat new password"), "new-password-12");
    expect(screen.getByText("The two new passwords differ.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change password" })).toBeDisabled();
    await user.type(screen.getByLabelText(/Repeat new password/), "3");
    await user.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByText("Password changed.")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ current_password: "old-password-1", new_password: "new-password-123" });
  });
});

describe("background jobs on the status page", () => {
  it("shows each job's schedule and last result to a manager", async () => {
    mockApi({
      "GET /health": { body: { status: "ok", checks: {}, app: "LQ", version: "0.1.0", environment: "development", migration_version: "0006" } },
      "GET /api/v1/system/jobs": {
        body: {
          redis_ok: true,
          problem: null,
          jobs: [
            { name: "whatsapp_round", description: "WhatsApp: inbox to agent", schedule: "every 10 seconds", last_finished: "2026-11-27T08:00:00Z", running: false, ok: true, summary: { events: 2, sent: 1 }, error: null, duration_ms: 120, runs: 5, failures: 0, skipped: 0 },
            { name: "email_round", description: "Email", schedule: "every 1 min", last_finished: "2026-11-27T08:00:00Z", running: false, ok: false, summary: null, error: "OperationalError", duration_ms: 10, runs: 3, failures: 3, skipped: 0 },
            { name: "nightly_rescore", description: "Score every open lead again", schedule: "daily at 02:00 IST", running: false, ok: null, runs: 0, failures: 0, skipped: 0 },
          ],
        },
      },
    });
    renderApp("/status", "manager");
    const section = (await screen.findByRole("heading", { name: "Background jobs" })).closest("section") as HTMLElement;
    await waitFor(() => expect(section).toHaveTextContent("Events 2 · Sent 1"));
    expect(section).toHaveTextContent("every 10 seconds");
    expect(section).toHaveTextContent("Failed OperationalError");
    expect(section).toHaveTextContent("Never ran");
  });
});
