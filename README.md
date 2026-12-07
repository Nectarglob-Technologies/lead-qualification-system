# Lead Qualification Agent

AI agent that re-engages raw student leads, qualifies them (eligibility + BANT), scores and
prioritises them, and routes high-potential leads to counsellors.

Standalone project. Local development runs natively on Windows: Python virtual environment,
your PostgreSQL database `lead_qualification`, and Memurai (Redis-compatible). Docker is optional
and only used for deployment later.

## Continuous integration (GitHub Actions)

Every push and pull request runs `.github/workflows/ci.yml` on a fresh Linux machine:

| Job | What it checks |
|---|---|
| Backend | ruff (lint + format), then all backend tests **including integration tests**, against a temporary PostgreSQL 18 + pgvector and Redis built from `sql/01-04` and the migrations |
| API types up to date | `frontend/src/api/schema.d.ts` matches the API. If it fails: `scripts\gen_api_types.ps1`, then commit |
| Frontend | eslint, TypeScript check + production build, vitest |
| Infrastructure (Bicep build) | compiles and lints the Bicep files in `infra/` |
| Container image | builds the Docker image, runs the migrations with it, starts the API, worker and scheduler from it and checks health, the web app, login and background jobs |

Nothing in CI touches a real database, Azure, WhatsApp or email. Before pushing you can run the
same checks locally: `scripts\lint.ps1`, `scripts\test.ps1 -Integration`, and in `frontend\`
`npm run lint`, `npm run build`, `npm test`.

**Never commit:** `backend\.env`, database backups (`*.dump`), certificates (`*.pfx`), or files
with real phone numbers / emails. Keep personal test files in `local\` (ignored by Git).

## Container image (for Azure)

`Dockerfile` builds **one image** for every part of LQA; the start command picks the role.
Your Windows setup does not use it and does not change.

| Role | Start command |
|---|---|
| API + web app | (default) uvicorn on port 8000; serves the web app when `APP_ENV=production` |
| Worker | `celery -A app.jobs.celery_app:celery worker --loglevel=INFO --pool=prefork --concurrency=2 --hostname=lqa-worker@%h` |
| Scheduler (one copy only) | `celery -A app.jobs.celery_app:celery beat --loglevel=INFO --schedule=/tmp/celerybeat-schedule` |
| Migrations | `python scripts/migrate.py upgrade` |

Settings come from environment variables (in Azure: Key Vault); there is no `.env` in the image.
Without `APP_ENV` it runs as `development`. Logs go to the console. Number of API processes:
`WEB_CONCURRENCY` (default 2).

With Docker Desktop you can build and try it locally (optional):

```powershell
docker build -t lqa .
docker run --rm -p 8000:8000 --env-file backend\.env -e DB_HOST=host.docker.internal `
  -e REDIS_URL=redis://host.docker.internal:6379/0 lqa
```

**Knowledge-base files in Azure:** a container's disk is wiped on every restart, so set
`KB_STORAGE=blob`, `KB_BLOB_ACCOUNT_URL=https://<account>.blob.core.windows.net` and
`KB_BLOB_CONTAINER`. The app signs in with its managed identity, which needs the
**Storage Blob Data Contributor** role on the container; no storage key is used.
`KB_BLOB_MANAGED_IDENTITY_CLIENT_ID` = the client ID of a user-assigned identity (empty =
system-assigned, or `az login` on a developer PC). On Windows keep `KB_STORAGE=local`.

## Azure (resources)

`infra/` describes every Azure resource in Bicep: PostgreSQL 18, Azure Managed Redis, Key Vault,
container registry, storage, Container Apps (API + web app, worker, scheduler, migrations job)
and logs, in `rg-lqa-prod` (Central India). GitHub signs in to Azure with OIDC (no stored
password). Workflows, started by hand from `main` (the backup also runs nightly):

| Workflow | Does |
|---|---|
| Infrastructure | creates / updates the Azure resources (`preview` shows the changes only) |
| Database restore | loads a dump from the `db-backups` container into the Azure database (type `RESTORE`) |
| Deploy to Azure | builds the image in the registry, switches the apps to it, runs migrations, checks health (type `DEPLOY`) |
| Database backup | every night 01:30 IST (and by hand): dumps the database to `db-backups/nightly/`, kept 90 days |

One-time setup, the secrets to enter and the first load: [docs/azure_setup.md](docs/azure_setup.md).

## Project layout

```
lead-qualification-system/
├── backend/                Python backend: a uv project (everything Python lives here)
│   ├── app/                application code (package "app")
│   │   ├── ai/             AI model gateway (Azure AI Foundry), providers, prompt templates
│   │   ├── api/            web API: routes, middleware, dependencies, response schemas
│   │   ├── core/           settings, connection/health checks, errors, logging, request IDs
│   │   ├── db/             database base class, column types, engine and sessions
│   │   ├── integrations/   WhatsApp, Outlook email and CRM (Dataverse) clients
│   │   ├── jobs/           background jobs (Celery + Memurai)
│   │   ├── models/         table models + status enums
│   │   ├── services/       business logic (agent, scoring, routing, campaigns, ...)
│   │   └── main.py         creates the FastAPI application
│   ├── migrations/         Alembic migrations
│   ├── tests/              automated tests (tests/integration needs PostgreSQL + Memurai,
│   │                       tests/live makes real Azure AI Foundry calls)
│   ├── pyproject.toml      packages and tool settings (pytest, ruff)
│   ├── uv.lock             exact package versions (created by uv; keep it in Git)
│   ├── .python-version     Python version for uv (3.12)
│   ├── alembic.ini         Alembic settings (database URL comes from .env)
│   ├── .env.example        settings template (copied to backend\.env by setup)
│   ├── .env                your settings and secrets (never shared or committed)
│   └── .venv/              Python environment created by uv (never shared or committed)
├── frontend/               staff web app (React + TypeScript), see frontend/README.md
├── scripts/                PowerShell commands: setup, check, test, lint, run, migrate, ...
├── sql/                    database scripts 00-04 (already run once)
└── docs/                   guides, decisions, sample files
```

Packages are managed with **uv**: `uv add <package>` (in `backend\`) adds one and updates
`uv.lock`; `uv lock --upgrade` then `scripts\setup.ps1` upgrades everything.

## First-time setup on Windows

### 1. Install (once)

| Tool | Notes |
|---|---|
| uv | `winget install astral-sh.uv`, then open a new PowerShell window. uv installs Python 3.12 for the project by itself |
| Git | git-scm.com |
| Memurai Developer | memurai.com; installs as a Windows service on port 6379 |
| VS Code (recommended) | Install the recommended extensions when VS Code asks |
| PostgreSQL + pgvector | Already installed; database created with `sql/00`-`04` |

Check Memurai is running:

```powershell
Get-Service Memurai*
memurai-cli ping        # should print PONG
```

### 2. Allow PowerShell scripts for your user (once)

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

### 3. Run the setup script

From the project folder (for example `C:\Projects\lead-qualification-system`):

```powershell
scripts\setup.ps1
```

It runs `uv sync` in `backend\`: creates `backend\.venv`, writes `backend\uv.lock` (first time)
and installs exactly those versions, then creates `backend\.env` from `backend\.env.example`.

### 4. Put the database password in `backend\.env`

```powershell
notepad backend\.env
```

Set `DB_PASSWORD` to the `lq_app` password you chose in `sql/00_create_database.sql`. Save.

### 5. Check everything

```powershell
scripts\check_env.ps1
```

Expected:

```
[ OK ] Python                     3.12.x
[ OK ] Virtual environment        C:\Projects\lead-qualification-system\backend\.venv
[ OK ] Packages                   all installed
[ OK ] .env file                  C:\Projects\lead-qualification-system\backend\.env
[ OK ] Settings                   APP_ENV=development, DB=postgresql+psycopg://lq_app:***@localhost:5432/lead_qualification
[ OK ] PostgreSQL                 lead_qualification as lq_app (PostgreSQL 16.x), 40 tables in schema lq
[ OK ] Memurai / Redis            Memurai at redis://localhost:6379/0 (Redis API 7.x)
All checks passed. The environment is ready.
```

### 6. Run the tests

```powershell
scripts\test.ps1                # fast tests
scripts\test.ps1 -Integration   # also tests the real PostgreSQL and Memurai connections
scripts\lint.ps1                # code style check (use -Fix to auto-fix)
```

## Step 2: data access layer (models, sessions, migrations)

After updating the project files:

```powershell
scripts\setup.ps1          # installs the new package (pgvector); .env is left unchanged
notepad backend\.env       # add the two admin lines below if your .env does not have them
```

```
DB_ADMIN_USER=postgres
DB_ADMIN_PASSWORD=your-postgres-password
```

These are used **only** by `scripts\migrate.ps1`, never by the running application.

```powershell
scripts\migrate.ps1 stamp --sql # PREVIEW: prints the SQL, does not connect to the database
scripts\migrate.ps1 stamp       # once: marks your existing database as baseline 0001
scripts\migrate.ps1 current     # shows: 0001 (head)
scripts\show_config.ps1         # reads the active rules through the new models
scripts\test.ps1 -Integration   # all tests, including models-vs-database checks
```

Migration commands: `current`, `stamp`, `upgrade`, `history`, `new "message"`, `downgrade -1`.
Add `--sql` to `stamp`, `upgrade` or `downgrade` to preview the SQL without connecting
(offline `downgrade` needs a range, e.g. `downgrade 0002:0001 --sql`).

`stamp`, `upgrade` and `downgrade` also make `lq.alembic_version` **read-only** for `lq_app`
(in the same transaction), so only migrations can change the recorded version.

## Step 3: API core

```powershell
scripts\setup.ps1      # installs httpx (test client); .env is left unchanged
scripts\run_api.ps1    # starts the API with auto-reload; stop with Ctrl+C
```

Open in a browser:

| Address | What |
|---|---|
| http://127.0.0.1:8000/docs | Interactive API documentation (development only) |
| http://127.0.0.1:8000/health | Full health: database, Memurai, migration version |
| http://127.0.0.1:8000/health/ready | 200 when database and Memurai are reachable, else 503 |
| http://127.0.0.1:8000/api/v1/programmes | Programme list (paged: `?page=1&page_size=50`) |

Every response has an `X-Request-ID` header; every error has the shape
`{"error": {"code", "message", "details", "request_id"}}`.
Optional new `.env` settings (all have safe defaults): `API_HOST`, `API_PORT`, `API_DOCS_ENABLED`,
`CORS_ORIGINS`, `LOG_FORMAT` (console/json), `LOG_FILE`, `PAGE_SIZE_DEFAULT`, `PAGE_SIZE_MAX`.

## Step 4: login and roles

```powershell
scripts\setup.ps1                           # installs pyjwt, pwdlib[argon2], python-multipart
scripts\generate_secret.ps1                 # writes a strong JWT_SECRET_KEY into .env (not shown)
scripts\migrate.ps1 upgrade 0001:0002 --sql # PREVIEW migration 0002 (no database connection)
scripts\migrate.ps1 upgrade                 # apply it (adds table lq.staff_credential only)
scripts\create_admin.ps1                    # create your admin user (password hidden)
```

Then `scripts\run_api.ps1`, open http://127.0.0.1:8000/docs, click **Authorize**, enter your
**email in the "username" field** and your password. Programme endpoints now need a login;
health endpoints stay open.

| Endpoint | Who |
|---|---|
| `POST /api/v1/auth/login` | anyone (rate-limited) |
| `GET /api/v1/auth/me` | logged in |
| `POST /api/v1/auth/change-password` | logged in (returns a new token; old ones stop working) |
| `POST /api/v1/auth/logout` | logged in (all your tokens stop working) |

Protection: Argon2 password hashes; 5 wrong passwords lock the account for 15 minutes; 10 login
attempts per minute per address; inactive users are refused; security events go to `lq.audit_log`.
A locked-out counsellor: `scripts\reset_password.ps1 --email name@example.com`.

## Step 5: AI model gateway (Azure AI Foundry)

Every AI call in the project goes through one gateway (`backend/app/ai`). It starts with the
**fake provider** (`AI_PROVIDER=fake`): offline, repeatable answers, no Azure needed. All tests use it.

```powershell
scripts\setup.ps1          # installs openai and anthropic
scripts\ai_check.ps1       # with the fake provider: proves the gateway works offline
```

To use your Foundry resource, set in `.env` (see `.env.example` for details):

| Setting | Example |
|---|---|
| `AI_PROVIDER` | `foundry` |
| `AZURE_AI_ENDPOINT` | `https://my-resource.services.ai.azure.com` |
| `AZURE_AI_API_KEY` | key from the Foundry portal (secret) |
| `AI_CHAT_API` | `anthropic` for a Claude deployment, `openai` for GPT and other Azure-sold models |
| `AI_CHAT_DEPLOYMENT` | your chat deployment **name** |
| `AI_EMBED_DEPLOYMENT` | your `text-embedding-3-small` deployment name |

Then:

```powershell
scripts\check_env.ps1      # "AI gateway" line: settings complete? (no call made)
scripts\ai_check.ps1       # one tiny real call per deployment: tokens, time, cost
scripts\test.ps1 -Live     # optional: live tests against Foundry (a few tokens)
```

In `/docs` (admins only, switched off in production): `GET /api/v1/ai/status` and
`POST /api/v1/ai/check`.

What the gateway does on every call: daily cap check (`AI_DAILY_BUDGET_INR`, optional), timeout,
retries for temporary errors (429, 5xx, timeouts) with backoff, one error type (`AIError`),
JSON answers checked against a schema (one automatic repair attempt), tokens and INR cost
(`AI_PRICE_*`), and one log line **without the prompt or the reply**.

## Step 6: staff management

Admins manage counsellors, managers and admins through the API (no database change: all fields
already exist in `lq.staff_user`). In `/docs`, log in as admin and open the **Staff** section.

| Endpoint | Who | What |
|---|---|---|
| `GET /api/v1/staff` | admin, manager | List with filters `role`, `active`, `available`, `language`, `programme`, `q`, plus workload |
| `GET /api/v1/staff/{id}` | admin, manager | One person: profile, `open_leads`, `free_capacity` |
| `POST /api/v1/staff` | admin | Create with an initial password (password rules apply) |
| `PATCH /api/v1/staff/{id}` | admin | Change only the fields you send (languages, programmes, capacity, role ...) |
| `POST /api/v1/staff/{id}/deactivate` | admin | Blocks login and new leads, logs them out; reports open leads to reassign |
| `POST /api/v1/staff/{id}/activate` | admin | Allows login again (availability stays off) |
| `POST /api/v1/staff/{id}/reset-password` | admin | New password, account unlocked, old sessions end |
| `PUT /api/v1/staff/{id}/availability` | admin, manager | On or off shift |
| `PUT /api/v1/staff/me/availability` | anyone logged in | My own shift status |

Rules: phone numbers are stored as `+91...`; languages are short codes (`en`, `hi`, `mr`);
`programme_codes` must exist (empty = all programmes); capacity 0-500. Nobody can change their own
role or deactivate themselves, and the last active admin is always kept. There is no delete:
deactivate instead. Every change is written to `lq.audit_log` with before and after values.

## Step 7: programme catalogue

Programmes, eligibility rules, intakes and offers (no database change). Anyone logged in can read
them; only admins can change them. In `/docs` see the **Programmes**, **Intakes** and **Offers** sections.

| Endpoint | What |
|---|---|
| `GET /api/v1/programmes` | List; filters `active`, `q`, `level`, `mode`, `university` |
| `GET /api/v1/programmes/{code}` | Detail with eligibility rule, intakes and offers valid today |
| `POST /api/v1/programmes`, `PATCH .../{code}` | Create; change only the fields sent (the code never changes) |
| `POST .../{code}/deactivate`, `.../activate` | Instead of delete |
| `PUT .../{code}/eligibility`, `DELETE .../{code}/eligibility` | Create or replace the rule; remove it |
| `GET/POST /api/v1/intakes`, `PATCH .../{id}` | No programme = all programmes; close with `{"is_open": false}` |
| `GET/POST /api/v1/offers`, `PATCH .../{id}` | `?current=true` = valid today (India date) |
| `POST /api/v1/programmes/import` | CSV upload; **dry run unless `dry_run=false`**; saves all rows or none |

Import from the command line (same rules):

```powershell
scripts\import_programmes.ps1 docs\programmes_template.csv            # dry run: report only
scripts\import_programmes.ps1 my_programmes.csv --apply --actor admin@example.com
```

CSV rules: UTF-8 (Excel: *Save As > CSV UTF-8*), at most 1 MB / 2,000 rows, one row per programme
matched by `code`. Only the columns in the file are changed; an empty cell clears the field.
Lists (aliases, specialisations, accreditations) are separated by `|`. Fees may be written as
`1,60,000` or `Rs 160000`. If all eligibility cells of a row are empty, that programme's rule is
left as it is. Aliases are stored lowercase, and each alias may belong to only one active programme.

## Steps 8-10: qualification setup, scoring versions, outreach setup

No database change. Reading: admins and managers. Changes: admins. Every change is in `lq.audit_log`.

**Step 8 - qualification setup** (`/api/v1/qualification/...`): data points (what the agent
collects), answer options and their points, questions per language and channel, and
per-programme differences. `GET /api/v1/qualification/check` shows whether each BANT dimension
adds up to 100 points. Codes never change; retire with `is_active: false` instead of deleting.

**Step 9 - scoring versions** (`/api/v1/scoring/...`): create a draft (`copy_from` an existing
version), edit it and its engagement/override rules, `validate`, `activate` (the previous version
is retired), and `rollback` to the version used before. Active and retired versions never change,
so every score can be explained later. Activation is refused if the weights do not add up to 100%,
tiers are out of order, a rule condition is malformed or the qualification setup does not add up.

**Step 10 - templates, cadences, campaigns** (setup only, nothing is sent):
`/api/v1/templates` (variables like `{{first_name}}` are checked; approval:
draft > submitted > approved/rejected; new text on an approved template makes it a draft again),
`/api/v1/cadences` (replace steps as a list; days never go back; windows inside 09:00-21:00; each
step's template must exist; one default cadence), `/api/v1/campaigns` (drafts; launching is Step 22).

## Steps 11-14: lead import, cleaning, CRM notes, outreach priority

**Database change: migration 0003** adds the table `lq.import_batch` (one row per uploaded file)
and an optional `import_batch_id` link on `lead_source_record` and `crm_history`. Nothing is
removed and existing rows are not changed. Preview first, then apply:

```powershell
scripts\migrate.ps1 upgrade 0002:0003 --sql   # PREVIEW only, no database connection
scripts\migrate.ps1 upgrade                   # apply
scripts\migrate.ps1 current                   # 0003 (head)
```

**Step 11 - import** (`/api/v1/imports/...`, admins and managers; or `scripts\import_leads.ps1`):
CSV or Excel (.xlsx), max 10 MB and 20,000 rows. Columns are matched to lead fields by name
(`GET /api/v1/imports/fields`); send your own `mapping` to override. **A dry run is the default**:
you get the suggested mapping, problems per row and a 5-row preview, and no lead is saved.
Phones become +91 numbers, emails are checked (typos like `gmial.com` are flagged), dates in
Indian order are read, the original row is kept in `raw_import`. Re-importing a file updates the
same leads (matched by CRM lead id). Opt-out / DND rows go to the suppression list.

**Step 12 - cleaning**: the same phone or email = one student (merged automatically, the oldest
lead is kept, every enquiry stays as a source record). A similar name in the same city is only
flagged (`GET /api/v1/leads/possible-duplicates`; merge or mark "not duplicate" by hand).
Leads are excluded with a reason: duplicate, opted out / suppressed, enrolled, joined elsewhere,
active with a counsellor, not interested recently, no valid contact.

**Step 13 - CRM history and notes**: dispositions are normalised ("RNR", "Ringing, no response"
> unreachable). Notes are read by rules first (father decides, budget, call after Diwali,
comparing institutes...), the AI only reads notes the rules could not, at most 500 per run.
What the notes answer is saved as a qualification answer with source `crm_note` and confidence at
most 0.7: the agent confirms it with the student. A separate history file can be imported with
`/api/v1/imports/crm-history` or `scripts\import_leads.ps1 --history`.

**Step 14 - course matching and priority**: the CRM course text is matched to a programme
(alias, then similar name, then AI). Every ready lead gets an outreach priority 0-100
(recency + source + past disposition + notes) with a breakdown, a first channel and an opening
line. `GET /api/v1/leads` lists them highest first. Phone active, WhatsApp availability and DND
registry status stay unknown until outreach (later steps).

Rules and points are in `backend/app/services/lead_rules.py` (reviewed in code). Try it with the
sample file:

```powershell
scripts\import_leads.ps1 docs\sample_leads.csv                       # dry run
scripts\import_leads.ps1 docs\sample_leads.csv --apply --no-ai       # save
scripts\import_leads.ps1 docs\sample_crm_history.csv --history --apply
```

## Step 17a: conversation agent (questions, answers, eligibility, stop)

No migration: conversations, messages and answers use the existing `conversation` (the agent's
memory is in `agent_state`), `message` and `qualification_answer` tables.

For every student message the agent: (1) checks stop / wrong number / not interested / "I want a
person" with fixed word lists (English, Hindi, Hinglish), before anything else; (2) reads the
answer with rules (quick replies, words like "EMI chalega", numbers like "64%" or "7.8 CGPA",
"B.Com final year", month names), and only if the rules can't tell, makes **one** AI call;
(3) saves the answers (source `conversation`, linked to the message); (4) runs the Step 16
eligibility check after eligibility answers: continues, offers another programme (switched
only after the student says yes) or closes kindly; (5) picks the next question (eligibility
first, then required, then optional; known answers skipped; CRM-note answers confirmed);
(6) replies with your configured question texts and fixed phrases (no AI-written text in 17a).

Stop = do-not-contact + suppression list + consent withdrawn, and the agent never replies again.
Asking for a person records a handover request (assignment comes in Step 28). With
`AI_PROVIDER=fake` the agent works on rules only. Settings: `AGENT_BRAND_NAME`,
`AGENT_MAX_TURNS` (40), `AGENT_MAX_ATTEMPTS` (2).

```powershell
scripts\agent_chat.ps1 --lead CRM1004                 # chat as the lead in the terminal
scripts\agent_chat.ps1 --lead CRM1004 --restart       # start a new conversation
scripts\agent_chat.ps1 --lead CRM1004 --no-ai --say "yes" --say "B.Com 2019, 64%"
```

API (`/docs`, "Conversations", admins and managers): `POST /api/v1/conversations` (start),
`POST /api/v1/conversations/{id}/messages` (the student says something),
`GET /api/v1/conversations/{id}` (messages, what the agent read, its state). Everything is saved
like a real conversation, so use test leads: "stop" really puts the lead on the suppression list.

## Step 20: lead scoring (BANT + engagement + overrides -> tier)

No migration. The score is worked out from the active scoring version of the lead's
programme (else the default version, programme blank):

1. each BANT part (budget, authority, need, timeline) = the points of its answers, out of
   100 (an unanswered question gives 0 points; eligibility and profile questions do not score)
2. BANT = the parts weighted by the version (v1: 25% / 15% / 35% / 25%)
3. plus engagement: the points of every engagement rule that applies (fast replies, own
   questions, slow or one-word replies, negative tone or an open objection, silence), kept
   within the version's limits (v1: -15 to +10)
4. final score 0-100, rounded half up; tier from the cut-offs (v1: Hot 75, Warm 50, Nurture 25)
5. **Disqualified** when not eligible for the lead's programme (after any accepted re-route)
   or a disqualifier answer such as "cannot afford" (the score is still kept)
6. override rules in priority order, a later rule wins: callback request -> at least Hot,
   start over 12 months away -> at most Nurture, no two-way contact for 21 / 45 days ->
   at most Warm / Nurture, stop or not interested -> Cold

It runs by itself after each turn that saved an answer or changed eligibility, the stage or
the programme, and after each analysis; and on demand. A `score_history` row (full breakdown,
version, short reason) is written only when the score or tier changed, or on demand; the
lead's `current_score` / `current_tier` follow it. Scoring never changes a lead's status.
Activating a version does not rescore by itself: use **Rescore all**.

    scripts\rescore.ps1 --lead CRM1001            # score one lead, print the breakdown
    scripts\rescore.ps1 --lead CRM1001 --dry-run  # calculate only
    scripts\rescore.ps1 --all                     # every lead (after activating a version)

API: `POST /api/v1/leads/{id}/score`, `GET /api/v1/leads/{id}/scores` (admins, managers),
`POST /api/v1/scoring/rescore` (admins), `POST /api/v1/console/test-leads/{id}/score`.
Screens: the console's **Score** tab (breakdown, rules that changed the tier, history,
**Score now**) and the **Score** / **Tier** columns on the Leads page.

## Step 19: response analysis (summary, sentiment, objections, next action)

No migration. When a conversation is handed over, has every question answered, or closes (and
on demand: console **Summary > Analyse now**, or `POST /api/v1/conversations/{id}/analyse`),
one AI call reads the conversation and returns a 3-5 sentence counsellor summary, the
sentiment (positive / neutral / negative / opt_out), the objections (resolved or not),
answers the chat missed, a next best action from a fixed list and key student quotes.
Code checks it before saving: no number in the summary that is not in the conversation or the
answers; `opt_out` only when the stop word list fired; known objection types and actions only
(stopped / not eligible / not interested keep their certain action); missed answers need a
quote found word for word in a student message, fill only empty or unconfirmed answers (never
eligibility ones), confidence at most 0.85, linked to that message; key facts must be the
student's own words. With AI off or failing, rules build the same result from what the agent
recorded. Saved as a new `ai_analysis` row (source `conversation_analysis`, history kept);
the handover note gets the summary and next action. The next action is advice only.
`GET /api/v1/conversations/{id}/analysis` returns the latest one.

## Step 18: test console (browser)

No migration. Menu **Testing > Test console** (admins and managers): you play the student.

- **Test copies only.** Pick a lead as a template ("Copy a lead", optionally with its CRM-note
  answers) or make a blank test lead (name, programme, language). The copy has no phone, no
  email and no city, the `webchat` channel only, `crm_lead_id` `CONSOLE-...` and
  `lead_source` `test_console`: a test "stop" or "wrong number" never touches the suppression
  list, and nothing is ever sent to a student. Test leads are hidden from the Leads,
  duplicates and re-processing screens; the console refuses real leads.
- **Reset** closes the chat, archives the copy (excluded, `test_console_reset`) and starts a
  fresh copy from the same template (same programme, even after a re-route). Nothing is deleted.
- **Screen:** the chat (quick-reply buttons, what the agent understood under each student
  message, sources under each answer) and tabs: Status, Answers (source, confidence, still
  needed), Eligibility (each rule), Knowledge (status per question; "Show passages" runs the
  offline word search, no AI), Objections, Handover (the counsellor note).
- **AI** follows `.env`: with `AI_PROVIDER=fake` the agent runs on rules only (shown at the top).

API (`/docs`, "Test console"): `GET/POST /api/v1/console/test-leads`,
`GET /api/v1/console/test-leads/{id}`, `POST .../{id}/messages`, `POST .../{id}/reset`.

```powershell
scripts\gen_api_types.ps1      # refresh the frontend's API types (new console endpoints)
scripts\test_frontend.ps1      # type check + lint + tests
scripts\run_api.ps1            # terminal 1
scripts\run_frontend.ps1       # terminal 2, then http://localhost:5173/console
```

## Step 17b: answers from the knowledge base, objections, handover note

No migration. When the student asks something ("What is the fee?", "Is it UGC approved?"), the
agent searches the knowledge base (Step 15: the lead's programme + general documents) and one
AI call writes a 2-3 sentence answer from those passages only. Code checks it before it is
sent: it must cite a passage it was given, every number must appear in a cited passage, and
promise words (guarantee, assured, discount, scholarship, waiver) are blocked. A failed check
or no answer = "noted for your counsellor"; the same unanswerable question asked twice hands
the student over. Each answer keeps its sources (document, passage) in the message.

Objections (fees, time, recognition, online value, placement, family, thinking) get a fixed,
kind opening plus facts from the knowledge base (EMI and loans for fees). "Too expensive" is
not recorded as "cannot afford" until the student has heard the EMI / loan options (or says
"even with EMI"); any other concern raised again after it was answered goes to a counsellor.
Objections are saved in `ai_analysis.objections` (for the summary and scoring steps). A question
without text in the student's language is translated once by the AI. Every handover saves a
note for the counsellor (reason, preferred time, answers, open questions, objections,
eligibility). At most `AGENT_MAX_AI_CALLS` (2) AI calls per student message; none with
`AI_PROVIDER=fake`. Settings: `AGENT_KB_ANSWERS`, `AGENT_KB_PASSAGES`, `AGENT_MAX_AI_CALLS`.

```powershell
scripts\kb_upload.ps1 --samples                    # the Step 15 samples, if not uploaded yet
scripts\agent_chat.ps1 --lead CRM1004 --restart     # then ask: what is the fee? is it UGC approved?
```

## Step 16: eligibility engine

No migration: rules are each programme's eligibility settings (`programme_eligibility_rule`,
edited with `PUT /api/v1/programmes/{code}/eligibility` or the programme CSV import); results go
to `eligibility_result` as history (the newest per programme counts).

The engine compares the student's answers (highest qualification, graduation %, work experience)
with the rules and explains every rule. Results: **eligible**, **not eligible**, **needs review**
(CGPA instead of %, final-year student, only the reserved-category minimum met, an unknown extra
rule, or a failure based on a CRM-note answer the student has not confirmed) and **incomplete**
(an answer is missing: the result says which question to ask; not stored). When the student is
not eligible for the programme they asked about, up to 3 eligible programmes are suggested (same
university first; graduates are not offered bachelor's programmes). The lead's programme is not
changed: the agent confirms the switch with the student (Step 17). A counsellor's decision stays
the current result. Age is not asked by the agent: it is verified with the documents.

```powershell
scripts\eligibility_check.ps1 --qualification graduate --pct 64 --programme NVU-OMBA   # what if
scripts\eligibility_check.ps1 --qualification 12th --programme NVU-OMBA                # re-route
scripts\eligibility_check.ps1 --lead CRM1001 --all                                     # a lead
scripts\eligibility_check.ps1 --recheck --programme NVU-OMBA        # after changing its rules
```

API (`/docs`, "Eligibility"): check a lead, current results, a person's decision, what-if,
re-check after a rule change (admins and managers). Supported extra rules in `other_rules`:
`final_year_allowed`, `reserved_category_min_pct`, `max_age`; any other key = needs review.

## Step 15: knowledge base (what the agent may answer from)

No migration: the tables `kb_document` / `kb_chunk` and the search function
`lq.kb_hybrid_search()` already exist (Phase 0). New packages: `pypdf`, `python-docx`.

Upload fee sheets, brochures and FAQs (PDF, Word .docx, .txt/.md, FAQ .csv/.xlsx with Question
and Answer columns). Each document can belong to one programme (or be general), has a language
and an optional "valid until" date (expired documents are never searched). The text is cut into
pieces of about 400 tokens, each piece gets an embedding from the AI gateway, and the search
combines meaning and words, filtered to the student's programme.

```powershell
scripts\setup.ps1                                     # installs pypdf and python-docx
scripts\kb_upload.ps1 --samples                       # the invented samples in docs\kb_samples
scripts\kb_search.ps1 "online MBA fees and EMI" --programme NVU-OMBA
scripts\kb_upload.ps1 fees.pdf --programme NVU-OMBA --valid-until 2027-06-30
scripts\kb_upload.ps1 new_fees.pdf --replaces 7       # new version: document #7 is archived
scripts\kb_reindex.ps1                                # after switching to real embeddings
```

API (`/docs`, "Knowledge base"): upload, typed facts, list, details with pieces, edit,
re-process, archive / restore, delete (admin), search (every staff member), re-embed (admin).
Originals are kept for re-processing in `KB_UPLOAD_DIR` (default `uploads\kb`, not in Git), or
in Azure Blob Storage with `KB_STORAGE=blob` (see "Container image").

**With `AI_PROVIDER=fake` the search uses words only** (`mode: words`): "online MBA fees and EMI"
finds the fee sheet, but "can I pay monthly?" finds EMI only with the real embedding deployment
(`AI_PROVIDER=foundry`, `AI_EMBED_DEPLOYMENT`). After switching, run `scripts\kb_reindex.ps1`
once. Word search does not stem: "fees" does not match "fee" (meaning search does).
Not supported yet: old .doc files, scanned PDFs (no text layer), web pages.

## C1: CRM connector, Dataverse as a test CRM (read-only)

No change to our database, no migration; write-back to the CRM stays off. Leads can be read
from a CRM through a **connector**; Dataverse is the first one (others later, one file each).

```powershell
scripts\setup.ps1                      # installs msal and httpx
scripts\crm_check.ps1                  # login, tables, record counts (reads only)
scripts\dataverse_setup.ps1 [--apply]  # sandbox tables in Dataverse (preview without --apply)
scripts\dataverse_seed.ps1 [--apply]   # sample leads as TEST data (--cleanup removes only those)
scripts\crm_check.ps1 --validate       # how the import rules would treat every CRM record
```

Setup in Microsoft's portals and the safety rules: `docs/dataverse_setup.md`.

## WhatsApp Cloud API

The Meta webhook, worker, consent/template rules, environment settings, and communication
history are documented in `docs/whatsapp_cloud_api.md`. WhatsApp and live sending default off;
outside production real messages go only to `WHATSAPP_TEST_NUMBERS`.

WhatsApp fixes (migration 0005): a message is saved as `sending` before Meta is called and
each result is saved on its own, so a crash can never send it twice (a stuck `sending` becomes
"delivery unknown", never resent); old queued messages are cancelled, not sent late; items for
another account are skipped (200), not rejected; quick replies go as buttons / a list / a
numbered text; unknown numbers are never answered and wait for review
(`GET /api/v1/whatsapp/review`); opted-out leads' messages are saved without a reply; the
worker can run with `--loop`; numbers match exactly.
Code: `backend/app/integrations/crm/` (`base.py` = what every connector offers).

## Step 21: background jobs (Celery + Memurai)

Two processes keep everything running by itself (no `--loop` windows needed):

    scripts\run_worker.ps1      # the worker: does the jobs (keep it open)
    scripts\run_scheduler.ps1   # the clock: starts each job on time (run only ONE)

| Job | When | What |
|---|---|---|
| whatsapp_round | every 10 s | inbox to agent, safe sending, delivery unknown, review clean-up |
| email_round | every 1 min | safe sending, LQA folder (does nothing while email is off) |
| campaign_tick | every 1 min | running campaigns: enrol leads, send due steps, stop / complete |
| routing | every 1 min | missed deadlines to another counsellor, Hot / handed-over leads assigned, missed callbacks |
| revisit_due | 08:00 IST | "revisit on" dates reached: lead open for nurture campaigns again |
| nightly_rescore | 02:00 IST | every open lead scored again (silence / no contact / planned start) |

Each job takes a Redis lock (two copies never overlap) and keeps its last run in Redis;
**System status → Background jobs** shows it (`GET /api/v1/system/jobs`). A repeating job's
message expires before the next is due, so a stopped worker never builds a backlog. The manual
scripts (`whatsapp_worker.ps1`, `email_worker.ps1`) run the same code and still work.

## Step 22: campaigns (automatic outreach)

**Campaigns** page (admins create and launch; managers watch). A campaign = a cadence (steps:
day, channel, template, hours) + which leads (segment) + new leads per day + an optional
control group. The `campaign_tick` job (every minute):

1. enrols matching leads up to the daily limit; control-group leads are set aside, never
   contacted (pilot campaigns only)
2. sends each due step inside its hours (India time): WhatsApp = the approved template (starts
   the chat, or goes into the open chat for a follow-up), email = the invitation; all through
   the existing safe sending (consent, test numbers / recipients, never twice)
3. stops a lead's enrolment when the student replies, opts out, is assigned to a counsellor or
   is closed; a step that can't run (no consent, no phone, channel off) is skipped and logged;
   after the last step and 2 more days without a reply the lead becomes **Unresponsive**

Segment keys: `programme_code`, `course_enquired`, `lead_source`, `status` (default ready, new,
nurture), `min_priority`, `tier`, `preferred_language`, `city`, `enquired_within_days`,
`first_channel`. Never enrolled: merged, test console, do-not-contact, suppressed, excluded /
closed / enrolled / with a counsellor, assigned, or active in another campaign. SMS and voice
steps are skipped (not available yet).

API: `GET /api/v1/campaigns/{id}/detail`, `POST .../launch | pause | resume` (admins).

## Part 3: counsellor routing, My leads, outcomes

Hot leads and students the agent handed over (asked for a person) are given to a counsellor
automatically. Hot leads from imports are routed immediately after scoring; live WhatsApp
handover and Hot events are routed while the inbound webhook is processed. The `routing` job
retries waiting leads within a minute. The counsellor is chosen by:

1. **programme**: counsellors with no programmes listed take any programme
2. **language**: the lead's preferred language among the counsellor's languages
3. **load**: fewest open leads, never above the counsellor's maximum; away / inactive skipped

Set each counsellor's languages, programmes and maximum with `PATCH /api/v1/staff/{id}`
(in `/docs`, Staff section, Step 6); counsellors switch themselves on or off shift on My leads.
Assigning stops the lead's campaigns (the agent still answers the student's messages).
Each assignment has a first-contact deadline (`ASSIGNMENT_SLA_MINUTES`, default 120). Missed:
the lead moves to a counsellor who hasn't had it; if nobody else is free it stays and the
deadline is extended. `ROUTING_ENABLED=false` turns automatic routing off (manual assigning
still works).

**My leads** (a counsellor's home page): their open leads, overdue first, then callbacks due,
tier, deadline, score; for each the AI summary, answers, messages and history. Recording an
outcome meets the deadline and closes pending callbacks:

| Outcome | Effect |
|---|---|
| Spoke / No answer / Application started | stays with the counsellor |
| Call back later | callback at that time (shown in the queue) |
| Fee paid / Enrolled | lead Enrolled, assignment finished |
| Not interested / Enrolled elsewhere / Not eligible / Wrong number | lead Closed with that reason (wrong number also marks the phone invalid) |
| Revisit on a date | back to Nurture, unassigned; campaigns may contact it again from that date |

Managers and admins see every counsellor's queue (filter by counsellor) and can move a lead.
Callbacks more than a day overdue are marked missed. No database change in this part.

API: `GET /api/v1/my-leads`, `GET /api/v1/my-leads/{lead_id}`, `POST /api/v1/leads/{lead_id}/outcomes`,
`POST /api/v1/leads/{lead_id}/assign` (managers / admins), `GET /api/v1/counsellors`.

## Email Phase A: Outlook invitations (migration 0006)

Invitation emails from your Microsoft 365 work mailbox with a **Chat on WhatsApp** button;
clicks raise the score; unsubscribe only after the student confirms (email only); bounces and
replies are read from the **LQA folder only**. Off by default; outside production real emails go
only to `EMAIL_TEST_RECIPIENTS`. Never sent twice (marked `sending` and saved first; a lost send
result = "delivery unknown", never resent). Set-up, `.env`, Outlook rule and testing:
`docs/email_outlook.md`.

    scripts\email_worker.ps1 --check     # test the Microsoft 365 set-up (sends nothing)
    scripts\email_worker.ps1 --loop      # send queued emails, check the LQA folder

API: `POST /api/v1/leads/{id}/email-invitation`, `GET /api/v1/email/status` (admins, managers).
Public pages: `/e/c/...` (click), `/e/o/...` (open), `/e/u/...` (unsubscribe, with Confirm).

## Frontend F1 + F2: staff web app (login, leads, imports)

No backend or database change. Needs **Node.js 22 LTS** (once). Details: `frontend/README.md`.

```powershell
scripts\setup_frontend.ps1    # once: installs packages, creates the API types (commit package-lock.json)
scripts\run_api.ps1           # window 1
scripts\run_frontend.ps1      # window 2, then open http://localhost:5173
scripts\test_frontend.ps1     # type check (also against the API), lint, tests
```

Admins and managers: leads list (highest priority first, filters), lead detail (priority
breakdown, CRM history, enquiries, answers from notes, consent), import wizard (check first, then
import), import history, possible duplicates (merge / different people), do-not-contact list.
Everyone: system status, change password. After a backend change to an API response, run
`scripts\gen_api_types.ps1`.

## Daily use

You do not need to activate the virtual environment for the scripts. To work in Python directly:

```powershell
backend\.venv\Scripts\Activate.ps1
```

or run one command in it without activating: `cd backend; uv run python ...`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `running scripts is disabled on this system` | Step 2 (`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`) |
| `uv is not installed` | `winget install astral-sh.uv`, then open a new PowerShell window |
| PostgreSQL `password authentication failed` | `DB_PASSWORD` in `.env` does not match the `lq_app` password |
| PostgreSQL `expected 38 tables` | Run `sql/01_lead_qualification_schema.sql` (see the database setup guide) |
| `search_path` warning | Run `sql/04_grant_app_user.sql` |
| Memurai `cannot connect` | Start the service: `Start-Service Memurai` (or restart it from Services) |
| `DB_ADMIN_USER and DB_ADMIN_PASSWORD must be set` | Add both lines to `.env` (Step 2 section) |
| `permission denied for schema lq` when running migrations | `DB_ADMIN_USER` must be `postgres` (or another owner of schema lq), not `lq_app` |
| `run_api.ps1`: address already in use | Another program uses port 8000: set `API_PORT=8001` in `.env` |
| Browser shows nothing at `/docs` | Docs are off when `APP_ENV=production` (or `API_DOCS_ENABLED=false`) |
| `ai_check`: `ai_auth` | Wrong `AZURE_AI_API_KEY`, or the key belongs to another resource |
| `ai_check`: `ai_not_found` | `AI_CHAT_DEPLOYMENT` / `AI_EMBED_DEPLOYMENT` must be the deployment **name** shown in Foundry |
| `ai_check`: Claude fails, address ends in `.openai.azure.com` | Claude needs `https://<resource>.services.ai.azure.com` |
| `ai_check`: `embedding length ... instead of 1536` | Use a `text-embedding-3-small` (or `-large`) deployment |
| `ai_check`: `ai_rate_limited` | Deployment quota reached: wait, or raise the quota in the Foundry portal |
| API will not start: `JWT_SECRET_KEY is not set` | Run `scripts\generate_secret.ps1` |
| `expected 40 tables ... a migration is not applied yet` | Preview (`scripts\migrate.ps1 upgrade 0002:0003 --sql`), then run `scripts\migrate.ps1 upgrade` |
| Import: `.xls files are not supported` | Open the file in Excel and save as `.xlsx` or `.csv` |
| Import: `No module named openpyxl` | Run `scripts\setup.ps1` again |
| Knowledge upload: `this looks like a scanned PDF` | Upload a PDF with selectable text, or the Word file |
| Knowledge upload: `already uploaded as document #N` | Re-process or delete #N, or upload with `--replaces N` |
| Knowledge search says `found by words only: run scripts\\kb_reindex.ps1` | Pieces were embedded with another model; run it once |
| CRM check / Dataverse setup messages | See the troubleshooting table in `docs/dataverse_setup.md` |
| `setup_frontend.ps1`: `Node.js not found` | Install Node.js 22 LTS, then open a new PowerShell window |
| Frontend shows `Cannot reach the API` | Start `scripts\run_api.ps1` (the frontend forwards to port 8000) |
| `npm run typecheck` fails in `src/api/contract.ts` | The API changed: run `scripts\gen_api_types.ps1`, then update `frontend/src/api/types.ts` |
| Login says the account is temporarily locked | Wait 15 minutes, or `scripts\reset_password.ps1 --email ...` |
| `401 Please log in` on `/api/v1/programmes` | Use **Authorize** on `/docs` (email in the username field) |
| `uv sync` fails | Run `scripts\setup.ps1` again; if a package can't be found, check the internet / proxy, then `cd backend; uv sync -v` |
| Settings not picked up | `.env` must be in `backend\` (not the project root); `scripts\check_env.ps1` shows which file is used |
