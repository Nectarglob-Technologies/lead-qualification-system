# WhatsApp Cloud API operations

The WhatsApp integration uses Meta's official Cloud API and the existing `lq.conversation`,
`lq.message`, and `lq.touchpoint` tables. Verified webhook deliveries are stored in
`lq.whatsapp_webhook_event` before Meta receives an acknowledgement. A worker processes this
inbox and sends messages already queued by the application. No LangChain/LangGraph component
is used.

## Configuration and safety

Use `.env.example` as the variable-name reference. Keep existing local credentials in their
current secret store; do not replace or commit them:

- `WHATSAPP_ENABLED`: enables webhook acceptance and inbox processing; defaults to `false`.
- `WHATSAPP_LIVE_SEND_ENABLED`: separate outbound kill switch; defaults to `false`.
- `WHATSAPP_ACCESS_TOKEN`: Meta system-user access token with WhatsApp messaging permission.
- `WHATSAPP_APP_SECRET`: app secret used to validate `X-Hub-Signature-256`.
- `WHATSAPP_VERIFY_TOKEN`: a random value you choose and enter in Meta's webhook setup.
- `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`: IDs from the WhatsApp API setup.
- `WHATSAPP_GRAPH_API_VERSION`, `WHATSAPP_TIMEOUT_SECONDS`: API version and timeout.
- `WHATSAPP_TEST_NUMBERS`: outside production, the only numbers that can receive a live
  message (comma separated, e.g. `+919876543210,+919812345678`).
- `WHATSAPP_MAX_QUEUE_MINUTES` (10): a queued message older than this is cancelled, not sent late.
- `WHATSAPP_SENDING_TIMEOUT_MINUTES` (10): a message left `sending` this long becomes
  "delivery unknown" and is never resent.
- `WHATSAPP_REVIEW_DAYS` (7): messages from unknown numbers keep their text this long.

Live API calls are refused unless both enable flags are true and the required settings are
present. Outside `APP_ENV=production` a live message goes **only** to a number listed in
`WHATSAPP_TEST_NUMBERS`; any other number is refused before the network call (the message is
cancelled with that reason). Unit tests use an in-memory fake or intercepted HTTP transport and
never reach Meta. The worker does not send when either switch is off. Test Console leads are
excluded.

The Meta callback URL is `https://<public-host>/webhooks/whatsapp`. Subscribe the WhatsApp
Business Account to the `messages` field. Use HTTPS. GET verification uses the configured
verify token and returns Meta's challenge. POST requests are signature-checked on their exact
raw bytes, limited to 1 MB, then deduplicated by account and event key. Items for another
account or phone number are skipped and logged (`{"received": n, "ignored": m}`), not
rejected: a rejected batch would be resent by Meta again and again, holding up the good events.

## Consent and message rules

Record WhatsApp (or all-channel) consent on the lead before an agent-initiated template
conversation. Add a matching `message_template` row with channel `whatsapp`, active status,
`approval_status=approved`, the Meta-approved provider name, locale, body, and variables.
Currently supported template variables are `first_name` and `programme`. Start from the
staff conversation endpoint with `channel=whatsapp` and that `template_code`. The worker
checks consent, suppression, do-not-contact, lead type, and current Meta approval again before
sending.

Student-initiated messages create or continue the WhatsApp conversation and go through the
existing qualification agent and Knowledge Base. A first-time sender with a valid phone number
is saved as a normal `lead` record with source `whatsapp`, then appears in All Leads and the
conversation is attached to it. Hot leads and explicit handovers are routed in the same webhook
processing transaction when a suitable counsellor is available. Free-form replies are only
eligible while the 24-hour window from the student's most recent message is open. Opt-out
handling remains in the existing agent; queued messages are cancelled when the lead opts out.
Delivery callbacks update touchpoint sent/delivered/read/failed timestamps and are deduplicated.

- **Matching:** a known WhatsApp identity first, else the **exact** phone number
  (`phone_e164` or `alt_phone_e164`). A valid number that matches no lead creates a new WhatsApp
  enquiry lead. A number that matches more than one lead waits for review (`ambiguous_sender`).
- **Review:** messages without a usable phone number and ambiguous matches appear in
  `GET /api/v1/whatsapp/review` (admins, managers) or `scripts\whatsapp_worker.ps1 --review`.
  After resolving an ambiguous match, `POST /api/v1/whatsapp/review/{id}/retry` processes it
  again. After `WHATSAPP_REVIEW_DAYS` the retained text and number are removed.
- **Opted out / suppressed lead:** the message is saved for the counsellor, with no reply.
- **Closed chat:** a new chat starts; the answers already known are not asked again.
- **A refused message** (for example empty) gets a clear reason and is not retried; only
  temporary problems are retried (up to 8 times, with growing waits).
- **Buttons:** the agent's quick replies are sent as WhatsApp reply buttons (up to 3, each at
  most 20 characters) or a list (up to 10, each at most 24 characters). Options that do not fit
  become a numbered text, and a reply of just the number counts as that option.

## Safe sending (no double messages)

1. **Claim:** every check runs (consent, suppression, do-not-contact, template approval,
   24-hour window, not waiting too long), then the message is marked `sending` and that is
   saved before Meta is called.
2. **Send:** one call per message; each result is saved on its own.
3. **Outcomes:** sent -> `sent` with Meta's id. Refused before the call, or HTTP 4xx from Meta
   -> `failed` "Not sent" (a number outside `WHATSAPP_TEST_NUMBERS` -> `cancelled`). HTTP 429
   -> queued again a little later (up to 5 times). A timeout, lost connection, 5xx or any
   unexpected error -> `failed` "Delivery unknown"; it may have been delivered, so it is never
   sent again automatically.
4. **Crash:** a message left `sending` for `WHATSAPP_SENDING_TIMEOUT_MINUTES` becomes `failed`
   "Delivery unknown" and is never resent.

Check "Delivery unknown" messages in WhatsApp before sending anything again by hand.

## Running the worker

The webhook is an inbox only; the worker does the work:

```powershell
scripts\whatsapp_worker.ps1                    # one round, then stop
scripts\whatsapp_worker.ps1 --loop             # keep running (Ctrl+C to stop), every 5 seconds
scripts\whatsapp_worker.ps1 --loop --interval 10
scripts\whatsapp_worker.ps1 --review           # messages from unknown numbers
```

Each round: inbound events go to the agent (replies are queued), messages stuck in `sending`
become "delivery unknown", queued messages are sent when live sending is on, and old review
rows lose their text and number. With `--loop` a failed round is reported (without details:
no credentials or message text are printed) and the next round runs as usual. The worker is
a separate process; it never stops the API. Step 21 runs the same round as a scheduled
background job.

## Staff communication history

Admins and managers can read `GET /api/v1/leads/{lead_id}/communications`. The Lead Detail
page shows the same conversation, messages, and delivery state. The existing role checks and
test-lead exclusion apply.

## Checks

```powershell
scripts\lint.ps1
scripts\test.ps1
scripts\test.ps1 -Integration
```

These commands do not call Meta or send messages. Use the PostgreSQL migration check before
the WhatsApp integration tests:

```powershell
scripts\migrate.ps1 current
scripts\test.ps1 -Integration
```

## Meta Dashboard setup

This API route is exactly `/webhooks/whatsapp`; the callback URL must be
`https://<your-public-host>/webhooks/whatsapp` with no `/api/v1` prefix. It must resolve from
Meta to a publicly reachable HTTPS service with a valid certificate; localhost and
self-signed certificates cannot receive Meta callbacks. Do not use a made-up tunnel hostname.

In the Meta App Dashboard:

1. Open the app that owns the WhatsApp test/business number. For an app made with **Connect
   with customers through WhatsApp**, go to **Use cases → Customize → Configuration**. For
   other app setup flows, use **WhatsApp → Configuration**.
2. Enter the exact HTTPS callback URL above.
3. Enter the same private verify token already configured as `WHATSAPP_VERIFY_TOKEN`. The GET
   handler checks `hub.mode=subscribe` and returns `hub.challenge` only when the token matches.
4. Save/verify the callback. Meta's POST payloads are accepted only when
   `X-Hub-Signature-256` matches an HMAC-SHA256 made with the app secret. The app secret is
   available under the app's **Settings → Basic**; keep it in the secret store as
   `WHATSAPP_APP_SECRET`.
5. Subscribe the WhatsApp Business Account to the **messages** webhook field. That field
   carries both incoming messages and outgoing delivery status updates. The endpoint validates
   the configured `WHATSAPP_BUSINESS_ACCOUNT_ID` and `WHATSAPP_PHONE_NUMBER_ID` before it
   stores an event.
6. In **WhatsApp → API Setup**, confirm the test phone number and recipient/tester are listed.
   Keep the phone-number ID and WABA ID in their existing settings. Use a supported system-user
   access token in `WHATSAPP_ACCESS_TOKEN` when production sending is eventually approved.

Meta sends a GET challenge when you save the callback and sends POST notifications to the same
URL. Incoming callback POSTs return after events are committed to the inbox; run the worker to
match the sender, process the current LQA agent turn, and queue any reply. Meta documents the
callback setup, HTTPS requirement, signature header and retry behavior in its [WhatsApp webhook
endpoint guide](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint/)
and the [messages webhook reference](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/).

## First test sequence

### Safe local checks (no Meta send)

Open three PowerShell windows from the repository root:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_api.ps1
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\run_frontend.ps1
```

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\whatsapp_worker.ps1 --limit 100
```

`-ExecutionPolicy Bypass` applies only to that PowerShell process; it does not change the
machine or user execution policy. If your local policy already permits project scripts, you
can invoke the `.ps1` files directly.

The API is normally `http://127.0.0.1:8000`, the frontend `http://localhost:5173`, and OpenAPI
docs `http://127.0.0.1:8000/docs`. Check that `/webhooks/whatsapp` and the
`GET /api/v1/leads/{lead_id}/communications` operation appear in OpenAPI. The local worker
processes queued webhooks; with live send disabled it never sends a real WhatsApp message.

### First real inbound (still no outbound send)

This needs the HTTPS callback configured above and the API reachable from the public internet.
Use a Meta test number and an allowed test recipient. Ensure there is exactly one non-test LQA
lead with that phone (or create a prior WABA-scoped WhatsApp identity). Send `Hi` from the
recipient's WhatsApp account to the business test number. Run the worker once. Then inspect the
lead's Communication history: the inbound message should be stored, the conversation should be
open, and any agent response should show as queued. With live sending disabled, the response
will remain queued and no outbound network call occurs.

### First outbound (requires your explicit approval)

For a controlled real test from your machine, first obtain explicit approval to send from the
Meta test number, put your own test recipient(s) in `WHATSAPP_TEST_NUMBERS` (every other
number is refused in development), and verify the recipient is allowed in Meta. In the LQA
UI, record **WhatsApp granted** consent for a dedicated test lead, or call
`POST /api/v1/leads/{lead_id}/consent` with:

```json
{"channel":"whatsapp","status":"granted","source":"test_recipient_opt_in"}
```

Create the test template in WhatsApp Manager and wait for Meta to approve it. Create the
matching LQA template through `POST /api/v1/templates`:

```json
{"code":"wa_test_greeting","channel":"whatsapp","language":"en_US","body":"Hi {{first_name}}, thanks for contacting us."}
```

Call `POST /api/v1/templates/{template_id}/submit`, then
`POST /api/v1/templates/{template_id}/approve` with the exact provider name Meta approved:

```json
{"provider_template_name":"wa_test_greeting"}
```

Start it through `POST /api/v1/conversations`:

```json
{"lead_id":"<test-lead-uuid>","channel":"whatsapp","template_code":"wa_test_greeting"}
```
Only after approval, set `WHATSAPP_ENABLED=true` and `WHATSAPP_LIVE_SEND_ENABLED=true` in your
`.env` (development: with `WHATSAPP_TEST_NUMBERS`) and run the worker once. Check
the provider message ID and sent/delivered/read state in Communication history. Turn the live
send flag off again after the controlled check if you do not intend to continue sending.

Never use an arbitrary phone number for this test, and do not bypass consent, suppression,
do-not-contact, template approval, or the 24-hour service-window checks.

## Verification recorded for this workspace

The configured PostgreSQL database reports Alembic revision `0004`; the migration was already
applied, so no migration was run during this verification. WhatsApp/schema integration checks
passed against that database. Local settings report WhatsApp enabled in development, with the
live-send switch off; all five WhatsApp credential/ID settings are present, but their values
are intentionally not printed here. No public callback URL or Meta Dashboard subscription was
available to verify, so no real Meta webhook or message delivery is claimed.
