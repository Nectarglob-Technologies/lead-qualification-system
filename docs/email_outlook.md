# Email through Outlook (Microsoft 365), Phase A

Phase A sends **invitation emails** from your work mailbox. Each email has a
**Chat on WhatsApp** button. The system records clicks (clicks raise the score), offers an
unsubscribe that needs a confirmation, and reads **only the LQA folder** for bounces and
replies. In Phase A the agent does not answer by email: replies are saved for the counsellor.

Everything is **off by default**. Outside production, real emails go only to
`EMAIL_TEST_RECIPIENTS`.

## 1. Microsoft 365 set-up (your admin, once)

**App registration** (Microsoft Entra admin center → App registrations → New registration)

1. Name `LQA Email`, "Accounts in this organizational directory only", no redirect URI.
2. Copy the **Application (client) ID** and the **Directory (tenant) ID**.
3. Certificates & secrets → New client secret (12 months). Copy the secret's **Value**.
4. **API permissions: add nothing for mail.** If Mail.Send or Mail.ReadWrite is listed, remove
   it and revoke admin consent. Microsoft adds Entra grants and Exchange grants together, so a
   mail permission granted in Entra would reach **every** mailbox.

**Give the app your mailbox only** (Exchange Online PowerShell, as an Exchange administrator):

```powershell
Install-Module ExchangeOnlineManagement      # first time only
Connect-ExchangeOnline

New-ManagementScope -Name "LQA-Mailbox" -RecipientRestrictionFilter "PrimarySmtpAddress -eq 'you@yangpoo.com'"
New-ServicePrincipal -AppId <client-id> -ObjectId <object-id> -DisplayName "LQA Email"
New-ManagementRoleAssignment -App "LQA Email" -Role "Application Mail.Send" -CustomResourceScope "LQA-Mailbox"
New-ManagementRoleAssignment -App "LQA Email" -Role "Application Mail.ReadWrite" -CustomResourceScope "LQA-Mailbox"

Test-ServicePrincipalAuthorization -Identity "LQA Email" -Resource you@yangpoo.com | Format-Table
Test-ServicePrincipalAuthorization -Identity "LQA Email" -Resource someone.else@yangpoo.com | Format-Table
```

Take `<client-id>` and `<object-id>` from **Microsoft Entra → Enterprise applications →
LQA Email** (not App registrations). The first test must show `InScope: True`, the second
`False`. Changes can take 30 minutes to 2 hours to apply.

**Domain:** check that SPF (`include:spf.protection.outlook.com`), DKIM (Microsoft Defender →
Email authentication settings) and DMARC (`_dmarc` TXT record) are set for your domain.

## 2. Outlook (your mailbox)

1. Create a folder named **LQA** (top level, or directly under Inbox).
2. Create a rule: *subject includes* **[Yangpoo** → *move to* **LQA**. Every system email's
   subject starts with `[Yangpoo #REF]`, so replies and "Undeliverable" bounces carry it.

The system reads **only** that folder. It never moves, marks or deletes anything. A message in
LQA without a known `[Yangpoo #REF]` is skipped and nothing about it is saved.

## 3. `.env`

```ini
EMAIL_ENABLED=true
EMAIL_LIVE_SEND_ENABLED=false            # true only when you want real emails
EMAIL_TEST_RECIPIENTS=yourname@gmail.com # outside production, the ONLY recipients
GRAPH_TENANT_ID=<directory (tenant) id>
GRAPH_CLIENT_ID=<application (client) id>
GRAPH_CLIENT_SECRET=<secret value>
EMAIL_MAILBOX=you@yangpoo.com
EMAIL_FROM_NAME=Yangpoo Admissions
EMAIL_READ_FOLDER=LQA
EMAIL_SUBJECT_TAG=Yangpoo
EMAIL_PUBLIC_BASE_URL=http://127.0.0.1:8000   # links work only on this computer
EMAIL_LINK_SECRET=<scripts\generate_secret.ps1>
WHATSAPP_DISPLAY_NUMBER=+919876543210         # your WhatsApp business number
```

Keep `EMAIL_LINK_SECRET` unchanged once emails are sent: the links in sent emails
(unsubscribe too) are signed with it. For real students `EMAIL_PUBLIC_BASE_URL` must be a public
HTTPS address (after deployment).

Check the set-up (sends nothing, changes nothing):

```powershell
scripts\email_worker.ps1 --check
```

## 4. Sending an invitation

1. Create an email template (`POST /api/v1/templates`, channel `email`), submit and approve it.
   Variables: `{{first_name}}`, `{{programme}}`, `{{chat_link}}` (the button; put it on its
   own line, or it is added after the text). Example body:

   ```
   Hi {{first_name}},

   Thank you for your interest in the {{programme}}. Our admissions assistant can answer your
   questions on WhatsApp right away.

   {{chat_link}}

   Warm regards,
   Yangpoo Admissions
   ```

2. Record **email consent** on the lead (lead page → Consent, channel *email*, *granted*).
3. Lead page → **Email invitation** → choose the template → **Send email invitation**. The
   email is queued; the worker sends it:

```powershell
scripts\email_worker.ps1 --loop
```

Checks before queueing and again before sending: email on, a valid address not marked invalid,
consent granted and not withdrawn, not on the suppression list, not do-not-contact, not a test
console lead, an approved template, the same invitation not sent to the lead in the last 24 hours,
the daily limit (`EMAIL_DAILY_LIMIT`, 500), not waiting longer than `EMAIL_MAX_QUEUE_MINUTES`.

## 5. Never twice

Like WhatsApp: the email is marked `sending` and saved, then the draft is created (nothing is
sent yet), then the draft is sent. A failure while creating the draft = "Not sent". A timeout or
server error on the send = "Delivery unknown" (it may have gone out): never sent again
automatically; check **Sent Items**. An email left in `sending` for
`EMAIL_SENDING_TIMEOUT_MINUTES` becomes "Delivery unknown" too.

## 6. Clicks, opens, unsubscribe, bounces, replies

| What | What happens |
|---|---|
| Click on the button | Recorded, then the browser goes to WhatsApp with "Hi, I'm interested (ref K7Q2X9)". Clicks in the first minute (`EMAIL_CLICK_GRACE_SECONDS`) or by link checkers are recorded as not counted. |
| Score | Counted clicks of the last 7 days are the fact `email_clicks_7d`. Add a rule to a new scoring version (below). |
| Open | Recorded once an hour, never scored (email apps load images by themselves). |
| Unsubscribe | The link opens a page with **Confirm unsubscribe**; opening it changes nothing. Confirming records email consent as withdrawn and cancels queued emails. **Email only**: WhatsApp is not stopped and the suppression list is not changed. |
| Bounce | An "Undeliverable" in LQA marks the email bounced and the address invalid. |
| Reply | Saved in the lead's communication history (the agent answers email in Phase B). |
| WhatsApp from another number | The button's reference code links the chat to the lead (only when the number matches no lead); the number is kept as the lead's second number if that is empty. |

**Score rule** (scoring version v2, you activate it), in the API docs page
(`http://127.0.0.1:8000/docs`, as an admin):

1. `POST /api/v1/scoring/configs` with `{"version_label": "v2", "copy_from": <id of v1>}`
2. `POST /api/v1/scoring/configs/{v2 id}/engagement-rules` with

   ```json
   {"code": "email_click", "description": "Clicked a link in our email",
    "condition": {"metric": "email_clicks_7d", "op": "gte", "value": 1}, "points": 3}
   ```

3. `POST .../configs/{v2 id}/validate`, then `POST .../configs/{v2 id}/activate`
4. `scripts\rescore.ps1 --all` (activating does not rescore by itself)

Leads that were never emailed have no click count, so the rule never fires for them.

## 7. Database (migration 0006)

Two new tables, nothing else changed:

- `lq.email_event`: one row per click / open / bounce / reply / unsubscribe (`event_key`
  unique, so nothing is counted twice).
- `lq.mailbox_sync`: per mailbox and folder, where the last check stopped.

```powershell
scripts\migrate.ps1 upgrade 0005:0006 --sql   # preview, no database connection
scripts\migrate.ps1 upgrade                   # apply, after you approve the preview
scripts\migrate.ps1 downgrade 0005            # undo: drops only the two tables
```
# Microsoft Graph sign-in modes

Set `GRAPH_AUTH_MODE` to `secret`, `certificate`, or `managed_identity`. Secret mode uses
`GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID`, and `GRAPH_CLIENT_SECRET`. Certificate mode uses the
tenant and client IDs plus `GRAPH_CERTIFICATE_PATH` (a PFX file) and its optional
`GRAPH_CERTIFICATE_PASSWORD`. Managed identity mode uses an Azure VM or Azure Arc identity;
leave `GRAPH_MANAGED_IDENTITY_CLIENT_ID` empty for a system-assigned identity or set the
client ID for a user-assigned identity. The identity still needs Exchange RBAC for Applications
scoped to the configured mailbox. No email is sent until both email sending switches and the
configured runtime safeguards allow it.
