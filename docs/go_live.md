# Going live

How to run LQA for real students on one Windows machine (an always-on server or an Azure
VM). Do the steps in order. `scripts\check_go_live.ps1` checks most of them for you.

## 1. The machine

* Always on, always online (not a laptop that sleeps). Windows Server 2019+ or Windows 10/11
  Pro used like a server.
* Installed as in the README "First-time setup": Python venv, PostgreSQL 18 + pgvector,
  Memurai, Node 22. PostgreSQL and Memurai run as Windows services already.
* Windows Update: set active hours so it does not restart during the day.

## 2. Code and database

```powershell
cd C:\lqa\lead-qualification-system   # your folder
scripts\setup.ps1 -NoDev              # uv sync: packages from uv.lock (after every update)
scripts\migrate.ps1 upgrade           # database to the latest version
cd frontend; npm ci; npm run build; cd ..   # the web app -> frontend\dist
```

## 3. `backend\.env` for production

Start from your working `backend\.env`. Change or check:

| Setting | Production value |
|---|---|
| `APP_ENV` | `production` (only now do messages go to real students) |
| `API_HOST` / `API_PORT` | `127.0.0.1` / `8000` (the HTTPS proxy in step 4 talks to it) |
| `API_DOCS_ENABLED` | `false` |
| `APP_PUBLIC_URL` | `https://lqa.yourdomain.in` (what staff open) |
| `EMAIL_PUBLIC_BASE_URL` | the same `https://` address (links in student emails) |
| `CORS_ORIGINS` | blank (the web app is served from the same address) |
| `AI_PROVIDER` | `azure` |
| `WHATSAPP_LIVE_SEND_ENABLED` | `true`, with the **permanent** System User token |
| `WHATSAPP_TEST_NUMBERS` | can stay; ignored in production |
| `EMAIL_ENABLED`, `EMAIL_LIVE_SEND_ENABLED` | `true` once step 6 is done |
| `GRAPH_AUTH_MODE` | `secret`, `certificate` or `managed_identity` (step 6) |
| `ALERT_EMAILS` | who looks after LQA, e.g. `it@yangpoo.in,you@yangpoo.in` |
| `RETENTION_RAW_DAYS` | `90` (raw webhook bodies emptied after 90 days) |
| `RETENTION_LEAD_DAYS` | `0` = never erase automatically; or your policy, e.g. `730` |

Keep `backend\.env` readable only by administrators (right-click > Properties > Security).

## 4. One HTTPS address

WhatsApp webhooks, email links and staff all need `https://`. The API serves the web app
itself, so one address points at `http://127.0.0.1:8000`. Pick one:

* **Cloudflare Tunnel** (no open ports, free): install `cloudflared` as a service and route
  `lqa.yourdomain.in` to `http://127.0.0.1:8000`.
* **Caddy** (gets the certificate itself): open ports 80/443 to this machine, then a
  `Caddyfile` with `lqa.yourdomain.in { reverse_proxy 127.0.0.1:8000 }`, run as a service.
* **IIS** with URL Rewrite + ARR and your company certificate.

Then in Meta (WhatsApp Manager > Configuration) set the webhook to
`https://lqa.yourdomain.in/webhooks/whatsapp` (no more ngrok).

## 5. Run it as services

PowerShell **as Administrator**:

```powershell
scripts\install_services.ps1        # API, worker, scheduler at startup + daily backup 01:30
```

Logs are in `logs\`. After an update: stop the three tasks, update (step 2), start them
(Task Scheduler, or `Start-ScheduledTask "LQA API"` etc.).

## 6. Email sign-in (Microsoft 365)

Your admin gives LQA access to **one mailbox only**, through Exchange RBAC for Applications
(`docs\email_outlook.md`). Choose the sign-in:

| `GRAPH_AUTH_MODE` | Where | What goes in `.env` |
|---|---|---|
| `managed_identity` | Azure VM, or this machine joined to Azure Arc | `GRAPH_TENANT_ID` only (and `GRAPH_MANAGED_IDENTITY_CLIENT_ID` for a user-assigned identity) |
| `certificate` | anywhere | `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CERTIFICATE_PATH` (.pfx), `GRAPH_CERTIFICATE_PASSWORD` |
| `secret` | anywhere | `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, `GRAPH_CLIENT_SECRET` (renew before it expires) |

For a managed identity the admin uses its **App ID and Object ID** (Entra ID > Enterprise
applications > filter "Managed Identities") in `New-ServicePrincipal` and the role
assignment. On an Arc machine the services run as SYSTEM, which may read the identity.

## 7. People, templates, campaigns

1. **Staff** page: add every counsellor (languages, programmes, maximum open leads) and set
   who is on shift. Deactivating someone moves their open leads to others within a minute.
2. **Message templates** page: fix the text, create each WhatsApp template in WhatsApp
   Manager (Marketing, language English = `en`, the "For Meta" text), wait for "Active",
   then "Meta approved it". Approve the email templates.
3. **Campaigns**: create, check there are no warnings, launch with a small daily limit
   first (e.g. 50).

## 8. Check, then pilot

```powershell
scripts\check_go_live.ps1           # must end with 0 to fix
```

Pilot for a week with one source and two or three counsellors. Watch **System status >
Needs attention**, **Reports**, and the alert emails. Then raise the daily limits.

## Every day / week

* Alert email or "Needs attention": act on it (a stopped job, an expired token ...).
* Backups: `backups\` keeps 14 days. **Copy it to another disk or OneDrive weekly.** Test a
  restore once: `pg_restore -d <empty database> -U postgres backups\lqa-....dump`.
* WhatsApp review queue (System status) and failed sends in communication history.
* A student asks for their data or to be forgotten: lead page > **Privacy requests**
  (admins). Erasing keeps only the phone / email on the do-not-contact list.
