# Frontend (staff web app)

React + TypeScript (Vite), React Router, TanStack Query, plain CSS. English only, desktop first.

| Step | Screens |
|---|---|
| F1 | Login, change password, menu by role, system status |
| F2 | Import wizard, import history, leads list, lead detail, possible duplicates, do-not-contact list |
| Step 18 | Test console: chat with the agent as a test copy of a lead; answers, eligibility, knowledge sources, objections, handover |
| F3 (next) | Staff, programmes, qualification setup, scoring versions, templates / cadences / campaigns |

Admins and managers see the lead screens. Counsellors see system status and change password
only, for now (their own screens come with the conversation steps). The API checks every
permission again; the menu only hides what someone cannot use.

## Setup on Windows (once)

1. Install **Node.js 22 LTS** from https://nodejs.org (tick "Add to PATH"), open a new PowerShell.
2. `scripts\setup_frontend.ps1` installs the packages and creates the API types.
   The first run creates `frontend\package-lock.json`: commit it.

## Daily use

```powershell
scripts\run_api.ps1          # window 1: the API on port 8000
scripts\run_frontend.ps1     # window 2: open http://localhost:5173
scripts\test_frontend.ps1    # type check, lint, tests (-Build also builds frontend\dist)
scripts\gen_api_types.ps1    # after a backend change to an API response
```

In development the browser only talks to Vite (port 5173). Vite forwards `/api` and `/health`
to the API, so no CORS setting is needed. API on another port:
`scripts\run_frontend.ps1 -ApiTarget http://127.0.0.1:8001`.

## How it fits together

| Folder | What |
|---|---|
| `src/api/client.ts` | The only place that calls the API: token, error format, request id, expired session |
| `src/api/endpoints.ts` | Every API call the screens make |
| `src/api/types.ts` | Response shapes used by the screens |
| `src/api/contract.ts` | Checks `types.ts` against `schema.d.ts` (generated from the backend) at compile time |
| `src/auth/` | Login session (sessionStorage), roles and menu, route guard |
| `src/lib/` | Rules kept apart from the screens so they can be tested: import wizard, filters, formatting |
| `src/pages/` | The screens |
| `src/test/` | Test helpers: fake API (`mockApi`), sample data, render with providers |

**API types.** `scripts\gen_api_types.ps1` writes `openapi.json` from the FastAPI app (no server
needed) and turns it into `src/api/schema.d.ts`. If a backend change renames, removes or retypes a
field the screens use, `npm run typecheck` fails in `contract.ts`. Commit both generated files.

**Login session.** The token is kept in the browser tab's sessionStorage: closing the tab logs
out, a reload does not. It ends when the token expires (60 minutes by default,
`ACCESS_TOKEN_MINUTES`) or when the API answers 401; a restored session is checked once with
`/api/v1/auth/me`. "Log out" calls `/api/v1/auth/logout`, which ends the user's sessions on all
devices.

**Import wizard.** A file is always checked first (dry run, nothing saved). Import is only
possible right after a check of exactly this file, sheet and column mapping; changing a column
asks for a new check.
