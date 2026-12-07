# Technical decisions

A short record of the main decisions, so anyone joining the project knows why things are the way they are.

| # | Decision | Reason |
|---|---|---|
| 1 | **Standalone project**, no dependency on the Smart AI Counselling System | Can be developed, deployed and sold independently |
| 2 | **Own PostgreSQL database** `lead_qualification`, schema `lq`, app login `lq_app` with data-only rights | Separation from other systems; the app cannot change table structure |
| 3 | **Programmes, eligibility rules and knowledge base owned by this project** | Follows from decision 1 |
| 4 | **Local development runs natively on Windows**: Python venv, existing PostgreSQL, Memurai | No Docker needed on developer machines |
| 5 | **Memurai Developer** as the local Redis | Redis-compatible and native on Windows; production can use real Redis with no code change |
| 6 | **Celery worker runs with `--pool=threads` on Windows** | Celery does not officially support Windows; threads work for our I/O-bound jobs. Production on Linux uses the default pool |
| 7 | **Settings only from environment variables / `.env`** | Secrets stay out of Git; the same code runs on Windows, Linux and Docker |
| 8 | **Database password kept as a separate setting** (`DB_PASSWORD`), URL built in code | Special characters in passwords need no manual encoding |
| 9 | **Background jobs live inside the backend package** (`backend/app/workers`, from Step 21) | They share the same models and services as the API |
| 10 | **Docker is optional**, added only for deployment (Step 37) | Keeps local setup simple |
| 11 | **Synchronous SQLAlchemy 2.0** (no async) | Simpler to write, test and debug; Celery is synchronous anyway; FastAPI runs sync endpoints in threads |
| 12 | **Hand-written models**, checked against the live database by tests | Readable, with relationships and named status values; drift between code and database is caught automatically |
| 13 | **Status values stored as text** (database CHECK constraints) with **StrEnums in Python**; a test compares both | Easy to read in SQL, safe in code; text columns always store the enum value, never its name |
| 14 | **Migrations use a separate admin login** (`DB_ADMIN_USER`), the app keeps data-only rights | The running application can never change table structure |
| 15 | **Alembic baseline 0001 = schema created by sql/01-04**; later changes are migrations 0002+ | Existing database is adopted without re-creating anything |
| 16 | **`--sql` preview for stamp / upgrade / downgrade** (Alembic offline mode, never connects) | Every database change can be reviewed before it is applied |
| 17 | **`lq.alembic_version` is read-only for `lq_app`**, re-applied by every writing migration command in the same transaction | Default privileges would otherwise let the app login change the recorded migration version |
| 18 | **App factory** `create_app()`, started by uvicorn in factory mode | Tests build apps with their own settings; no app is created at import time |
| 19 | **Built-in Python logging**: console lines in development, JSON in production, secrets masked, request ID on every line | No extra dependency; logs are traceable per request and safe to share |
| 20 | **One error format** `{"error": {code, message, details, request_id}}`; unexpected crashes handled in the request middleware | Predictable for screens and integrations; no stack traces or SQL ever reach callers |
| 21 | **Feature endpoints under `/api/v1`**, health endpoints unversioned | The API can evolve without breaking existing clients |
| 22 | **Read-only programme endpoints before login**, API bound to 127.0.0.1 by default | Proves the full chain with non-personal data; Step 4 puts them behind login |
| 23 | **Docs automatic by environment** (on in development/test, off in production unless forced) | Convenient locally, not exposed in production |
| 24 | **Credentials in a separate table `lq.staff_credential`** (migration 0002); `staff_user` unchanged | Password hashes stay out of everyday staff queries; existing tables untouched |
| 25 | **Argon2 password hashing** (pwdlib); password rules: 10+ characters, not the email, not common | Current best practice for stored passwords |
| 26 | **60-minute signed access tokens (JWT, HS256)**, no refresh tokens yet; `token_version` revokes all tokens on logout / password change | Simple and secure; refresh tokens can come with the React screens (Step 30) |
| 27 | **Same message for unknown email and wrong password**, with equal timing; "locked" shown only when the password was right | Attackers cannot discover which accounts exist |
| 28 | **Lockout 5 attempts / 15 minutes; rate limit 10 logins per minute per address** in Memurai (fails open if Memurai is down) | Stops password guessing without blocking logins when the cache is unavailable |
| 29 | **Security events in `lq.audit_log`** via `record_audit()`, secrets masked | Traceability; the same helper records all later changes |
| 30 | **Programme endpoints require login (any role); health endpoints stay open** | Protects data; monitoring keeps working |
| 31 | **One AI gateway** (`backend/app/ai`); features never call a provider directly | Retries, cost, logging and privacy handled once; models can be changed in `.env` |
| 32 | **Azure AI Foundry only**: Claude via the Anthropic API (`/anthropic`), GPT/other models and embeddings via the OpenAI v1 API (`/openai/v1`), on one resource | One Azure bill and contract; Microsoft's recommended SDKs; `azure-ai-inference` is retired |
| 33 | **Fake provider is the default**; tests never need Azure; live tests only with `-Live` | Development and CI work offline and cost nothing |
| 34 | **API key authentication** for now; Entra ID can be added at deployment | Simple locally; Entra ID is not yet supported for embeddings on the v1 API |
| 35 | **30 s timeout, 2 retries for temporary errors only** (429, 5xx, timeouts), library retries off | Predictable behaviour, tested in one place; permanent errors fail at once |
| 36 | **JSON through instructions + pydantic validation**, one repair attempt; no provider-specific JSON modes | Works the same for Claude and every Foundry model |
| 37 | **Prompts and replies never logged**; error details masked for emails and phone numbers | Student personal data stays out of log files |
| 38 | **Cost in INR from a price table in settings; optional daily cap in Memurai** (India date; fails open if Memurai is down) | Spend is visible per call and can be limited; usage is stored in `lq.ai_analysis` by later steps (no new table) |
| 39 | **Prompt templates are versioned files in the code** (`app/ai/prompts`), referenced as `name@version` | Reviewed in Git with the code; results show which prompt version produced them |
| 40 | **Admin AI endpoints off in production**; `scripts\ai_check.ps1` works everywhere | Diagnostics without exposing a cost-generating endpoint in production |
| 41 | **Staff management uses the existing `lq.staff_user` columns; no migration** | Everything routing needs (languages, programmes, capacity, availability) is already in the schema |
| 42 | **Availability is an on/off flag**; working hours and leave can come with routing (Step 28) | Keeps Step 6 small; a schedule would need a schema change, proposed separately if needed |
| 43 | **Admin sets the initial password** (password rules apply); the person changes it with `/auth/change-password` | No "must change at first login" column exists |
| 44 | **Deactivate, never delete**; deactivating logs the person out (token version +1) | Audit log, assignments and dispositions point to staff users |
| 45 | **No self role change or self deactivation; the last active admin is protected** | Nobody can lock the organisation out of administration |
| 46 | **Permissions**: admin manages everything; manager reads all and sets availability; counsellor sets own availability | Matches who runs the counselling team day to day |
| 47 | **Deactivating someone with open leads is allowed**; the response gives `leads_to_reassign` | Reassignment is part of routing (Step 28) |
| 48 | **Field rules**: phones stored as E.164 (+91 assumed for 10-digit numbers), languages as short ISO codes, programme codes must exist | Clean data for routing and for matching leads to counsellors |
| 49 | **Health test compares with the newest migration file**; `alembic.ini` uses `path_separator = os` | The test no longer breaks with each migration; no Alembic warning on Windows |
| 50 | **Catalogue management uses the existing tables; no migration** | `programme`, `programme_eligibility_rule`, `intake` and `offer` already have every field |
| 51 | **Programme codes**: uppercase letters, digits, dashes; never change; no delete (deactivate) | Leads, scoring rules and documents point to programme codes |
| 52 | **Read for everyone logged in, changes for admins only** | Counsellors need the catalogue; managers do not maintain it |
| 53 | **Aliases lowercase, single spaces, one active programme per alias** (checked by the app) | Course matching (Step 14) must never find two programmes for one name |
| 54 | **CSV import: match by code, dry run by default, all or nothing, only the columns present are applied** | Safe bulk loading and partial updates (e.g. a fee list) without a half-loaded catalogue |
| 55 | **Intakes and offers through the API only** (not in the CSV) | Few rows that change often; keeps the CSV one row per programme |
| 56 | **Fee and date rules**: INR, 0 or more, EMI not above the total; deadline on or before start; offer ends on or after it starts; "today" is the India date | Data the agent may quote must be consistent |
| 57 | **`other_rules` stored as a JSON object as given** | Its meaning is defined with the eligibility engine (Step 16) |
| 58 | **Duplicate intake names checked by the app, also for all-programme intakes** | PostgreSQL's UNIQUE treats empty programme codes as all different |
| 59 | **Steps 8-10 use the existing configuration tables; no migration** | `data_point` ... `campaign` already hold everything |
| 60 | **Configuration is read by admins and managers, changed by admins** | Counsellors work leads, not the rulebook |
| 61 | **Codes never change; retire with `is_active` instead of delete** (only per-programme differences, unused scoring drafts and draft campaigns can be deleted) | Answers, scores and messages keep pointing to the same rows |
| 62 | **Eligibility and profile data points carry no points; option points stay within 0..max_points** | Eligibility is a gate, BANT is the score |
| 63 | **Setup check: each BANT dimension adds up to 100; choice data points need options** (blocking); missing English question is a warning | Scores stay on the same 0-100 scale; inferred data points are allowed |
| 64 | **Scoring versions: only drafts change; activate retires the previous; rollback re-activates the one before** | Every score in `score_history` can be explained by frozen rules |
| 65 | **Rule conditions are checked for shape when saved** (metric/field, op, value, optional lt; any/all groups) | Typos are caught at save time; meaning is applied by the scoring engine (Step 20) |
| 66 | **Template variables are read from the text and must be known names** | `{{frist_name}}` is refused instead of reaching a student |
| 67 | **Template approval is recorded, not requested**: submit/approve/reject; approve needs the WhatsApp name or SMS DLT id; new text = draft again | The provider approves outside this system; the old approval does not cover new text |
| 68 | **Cadence steps replaced as a list; windows inside 09:00-21:00; no changes after messages were sent** | Simple editing, contact-hours safety, history stays explainable |
| 69 | **Campaigns are drafts in this step; a control group needs a pilot (max 50%)** | Launch, enrolment and sending come with the cadence engine (Step 22) |
| 70 | **Migration 0003: `import_batch` table plus a nullable `import_batch_id` on `lead_source_record` and `crm_history`** (ON DELETE SET NULL) | Every lead and note can be traced to the file it came from; nothing existing changes |
| 71 | **CSV and Excel (.xlsx via openpyxl); max 10 MB, 20,000 rows; .xls refused** | Files counsellors export; limits keep one request reasonable |
| 72 | **Dry run by default; the batch and report are saved for previews too** | Mapping mistakes are seen before any lead is written |
| 73 | **Re-import matches by CRM lead id and updates; same file again gives a warning** | Safe to re-run an export |
| 74 | **Same phone or email = merged automatically (oldest kept); similar name only flagged** | Exact contacts are reliable; names are not |
| 75 | **Disposition map, exclusions and priority points live in `lead_rules.py`** (reviewed in code) | Changes go through review and tests, like code |
| 76 | **Notes: rules first, AI only when rules find nothing, max 500 AI notes per run** | Cost and predictability |
| 77 | **Prefilled answers: source `crm_note`, confidence max 0.7, never overwrite other sources** | The agent confirms with the student; real answers win |
| 78 | **Fee fit from a note compares only with the matched programme's fee** | No guess against an unrelated programme |
| 79 | **Phone active, WhatsApp availability and DND registry stay unknown at import** | Only real checks (later steps) may set them |
| 80 | **Priority 0-100 = recency + source + disposition + notes, with a stored breakdown** | Every rank can be explained |
| 81 | **Frontend: React + TypeScript (Vite), React Router, TanStack Query, plain CSS; no UI library** | Few dependencies, standard tools, full control of a simple staff UI |
| 82 | **Admin web app screens built early, only on endpoints that exist** (F1 login/status, F2 Phase 3 screens, F3 setup screens) | Phase 3 data can be reviewed by people now; agent and counsellor screens wait for their backend steps |
| 83 | **API types generated from the FastAPI app (`scripts\gen_api_types.ps1`); `contract.ts` checks the hand-written types against them** | A backend change that breaks a screen fails the type check instead of the browser |
| 84 | **Login token in sessionStorage, 60 minutes, no refresh; 401 ends the session; restored sessions checked with /auth/me** | Closing the tab logs out; no long-lived tokens in the browser |
| 85 | **Vite dev server forwards /api and /health to FastAPI** | No CORS setting needed in development; production serving decided at deployment |
| 86 | **Menus by role; the API still checks every call** (lead screens: admin + manager; removing from the do-not-contact list: admin) | Same rules as the API; the UI never grants anything |
| 87 | **Import wizard: always a dry run first; import only right after a check of the same file, sheet and mapping** | Nobody imports with a mapping they have not seen checked |
| 88 | **Lead list filters live in the address bar** | Filtered lists can be bookmarked, shared and survive a reload |
| 89 | **Irreversible actions (merge, remove from do-not-contact list, re-run processing) ask inline before running** | No accidental merges; no browser pop-ups |
| 90 | **English only, desktop first; dates in Indian order, times in India time** | Staff tool; students' languages are handled by the agent |
| 91 | **CRM access through connectors: one interface (`integrations/crm/base.py`); the core only sees CRM-neutral records with the import's field names** | A new CRM is one new file; import, cleaning, priority and qualification never change |
| 92 | **Microsoft Dataverse developer environment as the test CRM**, with custom `yp_` tables (enquiry, CRM activity, counsellor) created by a script | No client CRM access yet; realistic API (login, paging, ETags, rate limits) |
| 93 | **C1 is read-only**: no migration, nothing written to PostgreSQL; the connector's HTTP client refuses every non-GET request; `push()` refuses; `CRM_WRITE_BACK_ENABLED=true` is a setting problem | Prove reading first; write-back (C3) only after approval |
| 94 | **CRM records are checked with the Phase 3 row rules (`lead_parsing.map_row`) in memory** | Same rules as the file import; C2 feeds the same rows into the real import |
| 95 | **Login with Entra ID client credentials (msal), application user; System Customizer only while creating tables / test data, then a read-only `LQ Integration` role** | Least privilege; no personal passwords |
| 96 | **Dataverse lead numbers `DV-...` (alternate key); the CRM record GUID is kept separately** | Never collide with CSV ids; both ids needed for write-back later |
| 97 | **Sandbox scripts preview by default; seed/cleanup need `DATAVERSE_TEST_DATA_ALLOWED=true` and touch only rows with Test data = Yes and a seed reference** | Test data can never damage real CRM records |
| 98 | **Status and source are text columns in the sandbox; only agent-owned values are choices** | CRMs send any status text; nothing is lost |
| 99 | **Reads retry 429 (Retry-After, max 120 s), 5xx and network errors up to 3 times; 401 gets one fresh token; writes (sandbox scripts) retry only 429** | Retrying a write that may have run could duplicate it |
| 100 | **Knowledge base without a migration: existing `kb_document` / `kb_chunk` tables and `lq.kb_hybrid_search()` used unchanged** | Built in Phase 0 for this; no schema change needed |
| 101 | **PDF, .docx, .txt/.md and FAQ .csv/.xlsx; .doc, scanned PDFs and web pages refused with a clear message** | Covers fee sheets, brochures and FAQs; OCR can come later |
| 102 | **Pieces of ~400 tokens with ~60 overlap; never across sections; an FAQ answer is never split** | Small, self-contained passages for the agent |
| 103 | **Title and section are embedded with each piece (stored content stays clean)** | Short pieces keep their context for meaning search |
| 104 | **Word search keeps meaningful words and ORs them (English + Hinglish filler list) before calling the database function** | The function's websearch query needs every word, small ones too |
| 105 | **Fake embedding model = words-only search, said in `mode`; pieces record their embedding model; `kb_reindex` re-embeds** | Random fake vectors would add noise to the ranking |
| 106 | **Unusable files save nothing; an AI failure saves the document as failed (re-processable)** | No half-documents; nothing lost when Azure is down |
| 107 | **Originals kept in `KB_UPLOAD_DIR` by checksum; same file twice refused; `replaces` archives the old version** | Re-processing possible; no duplicates; one current fee sheet |
| 108 | **Indexing during the upload request (background jobs in Step 21)** | Seconds for normal documents |
| 109 | **Admins and managers manage documents, admins delete and re-embed, every staff member searches** | Same roles as the other configuration |
| 110 | **Eligibility without a migration: existing `programme_eligibility_rule` and `eligibility_result`; rules stay data, editable without code** | Rules change often; results keep the rule values they were checked against |
| 111 | **Engine is pure logic (`services/eligibility.py`); every rule gives a reason** | Easy to test; counsellors see why |
| 112 | **Qualification order 10th < 12th = diploma < graduate < postgraduate; graduation % only when a degree is required** | Common Indian admission practice |
| 113 | **needs_review for CGPA, final year (if allowed), reserved-category minimum only, unknown extra rules, failures based on CRM-note answers** | Edge cases go to a person; nobody is wrongly rejected |
| 114 | **incomplete is not stored; it lists the question to ask next** | The agent asks; no noise in the history |
| 115 | **Re-routing is only suggested (route_to); the lead's programme is not changed automatically** | The student confirms the switch with the agent (Step 17) |
| 116 | **Graduates are not offered undergraduate programmes; same university first; at most 3 suggestions** | Sensible alternatives only |
| 117 | **A counsellor's decision stays current; identical results are not stored twice; history is kept** | People override the engine; clean history |
| 118 | **Age is not asked by the agent: age rules are 'unverified' and checked with the documents** | No data point for age; no false needs-review |
| 119 | **`recheck` after a rule change: every lead of the programme is checked again** | Old results do not silently keep old rules |
| 120 | **Conversation flow in plain Python (a small step graph in `services/agent/flow.py`), not LangGraph** | The flow is small and mostly fixed; no extra framework; every step testable; the state lives in our own `conversation.agent_state` |
| 121 | **Agent logic is pure (no database); `conversation_service` does the database work through a small Ports interface** | Whole conversations are tested without PostgreSQL or Azure |
| 122 | **Stop, wrong number, not interested and "wants a person" come from fixed word lists (English, Hindi, Hinglish), checked before anything else** | They work when the AI is down; a stop is never missed |
| 123 | **The AI alone never opts a student out: if it thinks they want to stop, the agent asks to confirm** | No wrong opt-outs, no missed ones |
| 124 | **Rules first; at most one AI call per message, only when the question asked was not answered (or the rules found two answers); none with AI_PROVIDER=fake** | Cheap, fast, works offline; the AI handles the unclear rest |
| 125 | **AI answers are checked against the setup (data point, option, number range), need confidence >= 0.6 and are capped at 0.85; each call is saved in `ai_analysis`** | The AI cannot invent options; every AI decision can be reviewed |
| 126 | **17a replies use only the configured question texts and fixed phrases; AI-written replies come in 17b** | The agent cannot make anything up |
| 127 | **Opening message says it is an AI assistant** | Honest with students |
| 128 | **Eligibility questions are asked only when the programme's rules need them (the qualification always first)** | A 12th-pass student is not asked a graduation % |
| 129 | **Re-routing switches the lead's programme only after the student says yes (audited); no means a polite close** | The student decides |
| 130 | **Answers from CRM notes / imports are confirmed, not asked again; "no" makes the old answer not current** | Respects what is known; wrong notes are corrected |
| 131 | **A question is asked at most twice (AGENT_MAX_ATTEMPTS); then `not_answered` / `unknown` is recorded if that option exists** | No loops; the configured points for "did not answer" apply |
| 132 | **Lead status: in_outreach at the opening, engaged at the first reply, qualified when every required question has a confirmed answer and eligibility is eligible or needs review; "not right now" = nurture (the next message resumes); closed with not_interested, enrolled_elsewhere, wrong_number or opted_out** | Uses the existing statuses; not-eligible leads are marked Disqualified by scoring (Step 20) |
| 133 | **Stop = do-not-contact + phone and email on the suppression list + consent withdrawn (all channels, source stop_keyword, with the message as evidence); after that the agent never replies** | DPDP / TRAI: an opt-out is final |
| 134 | **Wrong number = that phone on the suppression list and the lead closed; the email is not blocked** | The email may belong to the right person |
| 135 | **Handover in 17a = a recorded request (state + audit + preferred time); the agent then stops asking questions** | Assignment to a counsellor is Step 28 |
| 136 | **Planned start from month names is worked out from today's India date** ("January" in November = within 3 months); "later" = 6-12 months | Matches the T1 options without asking for dates |
| 137 | **Each student message keeps what the agent read (`message.payload.understood`)** | Every answer can be traced to the message it came from |
| 138 | **One message at a time per conversation (row lock); 40 student messages then handover (AGENT_MAX_TURNS)** | No mixed-up turns; no endless chats |
| 139 | **Conversation API for admins and managers only until the test console (Step 18) and the real channels (Step 23)** | Test tool, not yet a student channel |
| 140 | **Answers only from knowledge-base passages, checked by code before sending: a valid passage cited, every number found in a cited passage, no promise words (guarantee, assured, discount, scholarship, waiver, 100% placement), at most 600 characters** | A made-up fee or promise can never reach a student |
| 141 | **A failed check, no passages or "not answerable" = the 17a "noted for your counsellor"; the same unanswerable question asked twice = handover** | Honest when the documents don't know; a person takes over |
| 142 | **Questions keep the configured texts; the AI writes only answers and objection replies, plus a one-time translation of a question that has no text in the student's language (kept for the conversation; buttons stay as configured)** | Consistent questions; real Hindi texts can be added in the setup at any time |
| 143 | **Seven objection types (fees, time, recognition, online value, placement, family, thinking): word lists first, the AI's reading as backup; a fixed empathetic opening + knowledge-base facts (none searched for family / thinking)** | Works without AI; kind, factual replies |
| 144 | **A fee worry is not `cannot_afford` until the EMI / loan options were shared; the fee worry again, or "even with EMI", records `cannot_afford` (no handover)** | Students who can pay in EMIs are not lost; the scoring sees a real "cannot afford" |
| 145 | **Any other objection raised again after it was answered = handover** | Repeating it means the facts did not settle it |
| 146 | **Objections saved as `ai_analysis` rows (source conversation_objection) with `objections` filled; answer and translation calls saved as `ai_analysis` rows too** | Steps 19-20 use them; every AI decision and cost can be reviewed |
| 147 | **Handover note in a fixed format, no AI: reason, programme, preferred time, answers (CRM-note ones marked), open questions, objections, eligibility; kept in the state and in the handover audit row** | The counsellor sees everything at once; nothing made up |
| 148 | **At most AGENT_MAX_AI_CALLS (2) AI calls per student message; a question or concern is not counted as a failed attempt at the current question** | Cost stays predictable; asking questions never skips one |
| 149 | **"A counsellor will confirm the latest fees." is added to every answer about fees** | Fees change; the counsellor has the final word |
| 150 | **The test console works only on test copies (`crm_lead_id` CONSOLE-..., `lead_source` test_console); every console endpoint refuses real leads** | Testing can never change a real lead |
| 151 | **Test copies have no phone, email or city** | A test stop / wrong number never reaches the suppression list; a copy is never suggested as a duplicate of the real lead |
| 152 | **Test leads are hidden from the regular Leads list, lead details, possible duplicates and default re-processing; shown in the test console only** | Real work stays clean (your change to decision 8 of the Step 18 plan) |
| 153 | **CRM-note answers are copied only when "copy CRM-note answers" is ticked** | Lets the confirmation flow be tested on purpose |
| 154 | **Reset = close the chat, archive the copy (excluded, test_console_reset), make a fresh copy with the same template, programme, language and options (kept in the copy's raw_import); nothing deleted** | Repeatable tests with a full history |
| 155 | **One call (`GET /console/test-leads/{id}`) returns the whole console screen; a message returns the updated screen too** | One request per student message, no polling |
| 156 | **Console always uses the webchat channel and the AI mode from .env (no AI switch in the browser)** | Fake AI stays on until Azure is fixed; nothing is sent to students |
| 157 | **"Show passages" uses the existing knowledge-base word search (no AI)** | Sources can be checked offline while AI answers are off |
| 158 | **Response analysis runs at milestones (handover, all questions asked, closed) and on demand, not after every message; a failure never breaks the student's turn (savepoint)** | Cost stays low; the chat always works |
| 159 | **One structured AI call per analysis (transcript, last 60 messages + known answers, eligibility, objections); rules fallback when AI is off or fails** | Always a result for the console and scoring |
| 160 | **Summary numbers must appear in the conversation or the answers; otherwise the rules summary is used** | Nothing invented reaches a counsellor |
| 161 | **Sentiment opt_out only when the stop word list fired, and always then** | The AI alone never opts a student out |
| 162 | **Missed answers: a word-for-word quote from a student message, only empty or unconfirmed non-eligibility answers, confidence ≤ 0.85, saved as source conversation linked to that message** | Traceable, never overwrites the student or a counsellor; eligibility stays with the agent's own questions |
| 163 | **Objections marked resolved / not resolved (fees: resolved once full fee, EMI or loan is chosen; others: not raised again); the agent's recorded objections always kept** | Step 20's "unresolved objection −10" |
| 164 | **Next best action from a fixed list (call now, call at preferred time, send details, eligibility review, nurture later, close not eligible, respect opt-out, no action), advice only; certain outcomes fixed by rules** | Clear guidance, no automatic actions |
| 165 | **Each analysis is a new ai_analysis row (source conversation_analysis); the latest counts; the handover note gets summary, sentiment, next action, key facts** | History kept, no migration |
| 166 | **Each BANT part = 100 × the answers' points ÷ the maximum points of that part's active, not-excluded data points (programme overrides count); BANT = the parts weighted by the version; + engagement kept within the version's limits; final 0-100, rounded half up; tier from the version's cut-offs** | Reproduces the walkthrough table exactly (Rahul 100, Ajay 91, Pooja 58, Sneha 54, Neha 62 Nurture, Vikram Disqualified) |
| 167 | **An unanswered question gives 0 points; eligibility and profile data points do not score** | A lead earns a high score only by answering |
| 168 | **Disqualified = not eligible for the lead's current programme (saved result, after any accepted re-route) or a disqualifier answer (cannot afford); the score is still calculated and kept** | Counsellors see why; the number is there if the lead changes |
| 169 | **Override rules in priority order (lowest number first, a later one wins); close = Cold and stops; Disqualified is never overridden; scoring never changes the lead's status** | Predictable tiers; actions stay with the agent and counsellors |
| 170 | **Facts for the rules: median reply minutes (agent message -> next student reply), student questions (question / objection intent or a knowledge-base answer), average words of typed replies (buttons left out), call seconds (none yet), days since last inbound / two-way, sentiment and open objections from the latest analysis (opted out = opt_out), eligible (eligible or needs review), not interested (closed as not interested / enrolled elsewhere), each answer's option code; a missing fact never fires a rule** | Only measured facts move the score |
| 171 | **Scored after a turn that saved an answer or changed eligibility, stage, programme or close reason, after each analysis, and on demand; automatic runs are in a savepoint** | Always current; a scoring problem never breaks a chat |
| 172 | **A score_history row only when the score or tier changed, or on demand / rescore; full breakdown, version and a short reason in each; the lead's current_score / current_tier follow the newest** | Readable history without noise |
| 173 | **The active version of the lead's programme, else the default; activating a version does not rescore: "Rescore all" (`POST /scoring/rescore`, admins; `scripts\rescore.ps1 --all`)** | A new version is applied on purpose |
| 174 | **Console Score tab (breakdown, rules that changed the tier, history, Score now) and Score / Tier columns on the Leads page; score endpoints for admins and managers** | Scores can be checked before Milestone 1 |
| 175 | **Sending is claim-then-send: a message is marked `sending` and saved before the provider call, each result saved on its own; a `sending` left for 10 minutes = failed "delivery unknown", never resent (migration 0005: `sending` status, `claimed_at`)** | A crash or lost answer can never send a message twice; shared by WhatsApp and email |
| 176 | **Only a certain "not sent" is retried or cancelled (refused before the call, HTTP 4xx, 429 = queued again up to 5 times); timeout, 5xx, lost connection or an unexpected error fail closed** | No duplicate messages to students |
| 177 | **Outside production, live WhatsApp messages go only to `WHATSAPP_TEST_NUMBERS`; other numbers are refused before the network call** | Real tests from the development machine without any risk to real students |
| 178 | **A queued message older than `WHATSAPP_MAX_QUEUE_MINUTES` (10) is cancelled, not sent late** | Stale replies never arrive out of context |
| 179 | **Webhook items for another account / number are skipped and logged, the request answered 200** | Meta does not resend the batch; the good events are not held up |
| 180 | **Quick replies are sent as reply buttons (≤ 3, ≤ 20 characters), else a list (≤ 10, ≤ 24), else a numbered text where a bare number counts as that option; ids are the option texts** | Students tap instead of typing; the agent reads taps like console taps |
| 181 | **Unknown or ambiguous senders are never answered: kept for review (`GET /whatsapp/review`, retry after fixing the lead) for `WHATSAPP_REVIEW_DAYS` (7), then text and number removed; matching is by exact number** | No replies to the wrong person; personal data is not kept forever |
| 182 | **Opted-out / suppressed leads' WhatsApp messages are saved without a reply; refused messages and unreadable events fail once with a reason, only temporary problems are retried** | Respect for STOP; no pointless retries |
| 183 | **Email goes through Microsoft Graph from your work mailbox; the app's mail permissions come only from Exchange RBAC for Applications scoped to that one mailbox (none in Entra)** | The app can reach no other mailbox |
| 184 | **Email is off by default (EMAIL_ENABLED, EMAIL_LIVE_SEND_ENABLED); outside production real emails go only to EMAIL_TEST_RECIPIENTS** | Nothing reaches a student by accident |
| 185 | **Claim-then-send for email too: `sending` saved, then draft, then send; a draft failure = not sent, a send timeout / 5xx = delivery unknown, never resent** | No duplicate emails |
| 186 | **Only the EMAIL_READ_FOLDER (LQA) folder is read, from Graph's delta link; only messages with a known "[Yangpoo #REF]" subject are used, everything else is skipped and not saved; the mailbox is never changed** | Your own email stays private |
| 187 | **Unsubscribe: GET shows a Confirm page and changes nothing; only POST (Confirm) withdraws email consent and cancels queued emails; email only (no suppression list entry, WhatsApp unchanged)** | Link checkers can't unsubscribe students; other channels keep working |
| 188 | **Links are signed (HMAC with EMAIL_LINK_SECRET) and hold only the touchpoint id and link number; the target comes from the saved email (no open redirect)** | Links can't be forged or pointed elsewhere |
| 189 | **Clicks in the first minute or by link checkers are kept as not counted; counted clicks of 7 days = fact `email_clicks_7d` for a scoring rule in a new version; opens are recorded, never scored** | The score reflects the student, not scanners |
| 190 | **The lead's 6-character reference code (from the lead id and the secret) is in the subject and in the WhatsApp text the button prepares; for WhatsApp it is used only when the number matches no lead** | Replies and chats reach the right lead; existing WhatsApp matching unchanged |
| 191 | **Invitations: admins and managers, approved email templates only (variables first_name, programme, chat_link), email consent granted, the same template to a lead at most once in 24 hours, EMAIL_DAILY_LIMIT 500** | Controlled, consented sending within Microsoft's limits |
| 192 | **Migration 0006 adds only lq.email_event (unique event_key) and lq.mailbox_sync** | Nothing existing changes; downgrade drops just these two tables |
| 193 | **Background jobs run on Celery (worker in solo pool for Windows + one Beat), broker = Memurai/Redis; one task runs a registered job by name** | Uses the stack already chosen; works natively on Windows |
| 194 | **Each job takes a Redis lock (SET NX EX, released only by its owner) and records its last run in Redis (no new table); repeating messages expire before the next is due** | Never two copies at once, no backlog, status visible without a migration |
| 195 | **Job errors are stored as the error type only, except our own errors (AppError, EmailError, WhatsAppError) whose messages are safe** | No credentials or data in the status page |
| 196 | **Nightly 02:00 IST: every open lead (not merged, not enrolled/closed) is scored again with trigger "time"; a history row only when score or tier changed** | Silence and planned-start rules move tiers by themselves |
| 197 | **The manual worker scripts and the jobs call the same functions (app/jobs/rounds.py)** | One behaviour, two ways to run it |
| 198 | **Campaigns enrol leads at every minute's tick (not all at launch), up to the daily lead limit (default 1000), ordered by outreach priority** | New matching leads join automatically; the counsellors' capacity is respected |
| 199 | **Control group: a stable hash of campaign + lead; only for pilot campaigns; the enrolment is stopped with reason control_group and the lead is never contacted** | A fair comparison for the pilot report |
| 200 | **Steps run only inside their hours in India time; day_offset counts from the enrolment day in India; a WhatsApp step sends the approved template (new chat, or into the open chat for a follow-up)** | Respectful timing; follow-ups stay in one thread |
| 201 | **An enrolment stops on reply (any inbound after enrolment), opt-out, do-not-contact, suppression, assignment, closed / enrolled / excluded, or invalid phone and email; a step that can't run is skipped and audited** | The AI never chases a student who answered or a lead a counsellor owns |
| 202 | **After the last step + 2 days without a reply: enrolment completed, lead Unresponsive** | Time for a late reply before giving up |
| 203 | **Sending goes through the existing services (WhatsApp safe sending, email invitation); campaign rules (segment, control group, timing) live in a pure module** | One set of safety checks; rules tested without a database |
| 204 | **Automatic routing only for Hot leads and handed-over chats; everyone else stays with the AI and campaigns** | Counsellor time goes where a person is needed |
| 205 | **Counsellor choice: programme, then language, then fewest open leads under the maximum; away / inactive / full skipped; the reason is saved on the assignment** | Predictable, explainable, fair load |
| 206 | **First-contact deadline per assignment (default 120 min); missed -> a counsellor who hasn't had the lead; nobody free -> same counsellor, new deadline (audited)** | A Hot lead never waits silently, and is never left unassigned |
| 207 | **Assigning stops active campaign enrolments (reason assigned); the agent keeps answering inbound messages** | No automatic chasing of a lead a person owns; the student still gets replies |
| 208 | **Counsellors see and change only their own leads; managers / admins see all and can move a lead** | Least access |
| 209 | **Any outcome meets the deadline and closes pending callbacks; enrolled / fee paid -> Enrolled; not interested / elsewhere / not eligible / wrong number -> Closed with reason; revisit -> Nurture, unassigned, campaigns wait until 09:00 IST that date** | One outcome list drives the lead's status; nothing is left half-open |
| 210 | **No schema change: uses the existing assignment, disposition and callback tables** | Part 3 ships without a migration |
| 211 | **A lead goes to a counsellor when: the student asks for a person, the AI finishes and the lead is Hot or Warm, the chat hits the message limit, or the score turns Hot. Finished Cold leads stay with nurture** | Counsellor time on leads worth a call; nothing qualified is left waiting |
| 212 | **On assignment the student is told "<counsellor> from Yangpoo admissions will contact you within N hours" (inside the 24-hour window only, once per assignment, not on reassignment)** | The student knows a person is coming and who |
| 213 | **After a handover the AI says "a counsellor will contact you" at most once a day; later messages are left for the counsellor (shown as unread)** | No repeated bot replies while the student waits |
| 214 | **Counsellor mode: the counsellor takes the chat (or simply replies) and the AI stops answering; STOP and "wrong number" are still handled at once; "Hand back to AI" lets the AI continue its questions** | One voice at a time in the chat; opt-out always works |
| 215 | **Counsellor replies go through the same WhatsApp worker and checks (consent, suppression, test numbers, no duplicates); free text only inside the 24-hour window; a reply counts as first contact** | One safe sending path; the deadline reflects real contact |
| 216 | **Hand-off state (human mode, read marker, last waiting reply) lives in the conversation's agent state; no schema change** | Ships without a migration |
| 217 | **Counsellors are told by a badge, the page title and a browser alert (with permission), and by email from the LQA mailbox once email is live (at most once per assignment, saved before sending)** | They notice new leads without watching the page; no duplicate emails |
| 218 | **Deactivating a counsellor moves all their open leads at the next routing run, contacted or not** | No lead stays with someone who has left |
| 219 | **Staff and Message templates screens: admins change, managers view (and set shifts). Templates show the text in Meta's {{1}} {{2}} form; approving a WhatsApp template needs the Meta name** | No `/docs` needed to run LQA day to day |
| 220 | **A campaign cannot launch (and check_go_live fails) if an approved template uses placeholders LQA can't fill (WhatsApp: first_name, programme; email: + chat_link)** | A template that would fail on every send is caught before launch |
| 221 | **Email sign-in: GRAPH_AUTH_MODE secret / certificate (.pfx) / managed_identity (Azure VM or Arc); mailbox access only through Exchange RBAC for Applications in every mode** | Choose the safest sign-in the machine allows, without code changes |
| 222 | **Reports count what happened to the leads that arrived in the period (funnel, source, counsellor, campaign, outcomes); test and merged leads left out** | One consistent definition; read-only |
| 223 | **Privacy: admins can download a student's data and erase it (type the name to confirm). Erasure blanks personal data everywhere but keeps the phone / email on the do-not-contact list, the consent history and an audit row** | Meets access / erasure requests and still never contacts them again |
| 224 | **Retention job (03:00 IST): raw webhook bodies and email details emptied after RETENTION_RAW_DAYS (90); closed leads erased after RETENTION_LEAD_DAYS (0 = never, the organisation decides)** | Keep only what is needed, by policy |
| 225 | **Watchdog job (every 5 min): stopped or failed jobs, messages to review, many failed sends, email misconfigured, leads with nobody free; shown on System status and emailed to ALERT_EMAILS at most once per problem every ALERT_REPEAT_HOURS** | Problems are noticed within minutes, without alert floods |
| 226 | **Production: the API serves the built web app (one HTTPS address), Windows scheduled tasks run API / worker / scheduler as SYSTEM with restart, daily pg_dump backups (14 kept), check_go_live.ps1 before going live** | Runs unattended on one Windows machine with built-in tools only |
| 227 | **Saving a WhatsApp or email template accepts only the placeholders LQA fills when it sends (WhatsApp: first_name, programme; email: + chat_link), the same list as the launch check and the Templates page. SMS / voice keep the general list until they are built** | One list everywhere: a template that saves is a template that sends (fixes chat_link being refused) |
| 228 | **The backend is a uv project in backend\\: pyproject.toml, uv.lock, .python-version, alembic.ini, tests, .env and .venv all live there; build backend hatchling (no *.egg-info); dev tools in a uv dependency group; scripts\\*.ps1 use backend\\.venv** | One self-contained Python folder like the other projects; exact versions everywhere via uv.lock; the commands people type stay the same |
| 229 | **Migration 0007: score_history.trigger also allows 'import', so leads scored straight after a CSV import are saved (they were refused and silently counted as failed). Only the check constraint changes** | Imported Hot leads get their tier and reach a counsellor at once |
| 230 | **docs\\sample_leads.csv is the tests' fixed input: keep it unchanged; personal test rows go in separate CSV files. Tests must not assume a fresh database's approval states** | Tests stay meaningful on a real, worked-in database |
| 231 | **CI on GitHub Actions for every push / pull request: ruff, all backend tests including integration tests against throw-away PostgreSQL 18 + pgvector and Redis (built from sql/01-04 + migrations), API types check, frontend lint / build / tests. No real secrets or services in CI** | Nothing reaches Azure untested; the database is built the same way as a new install |
| 232 | **Git never holds .env, backups, certificates or real personal data; personal test files live in local\\ (ignored)** | A private repo still spreads every file to every clone |
| 233 | **One Docker image for every role (API + web app, worker, scheduler, migrations), chosen by the start command; built in three stages (Node builds the web app, uv installs the exact packages from uv.lock without dev tools, a slim Python 3.12 image runs it as a non-root user); no settings, secrets, tests or source maps inside** | One tested artifact runs everywhere; nothing secret or unneeded ships |
| 234 | **The image has no APP_ENV: without it the app runs as development (WhatsApp / email only to test numbers / addresses); production is set by the deployment** | A forgotten setting can never message real students |
| 235 | **.dockerignore is an allow-list (only backend app / migrations / lock files, frontend, scripts\*.py, sql)** | A new local file (.env, backup, CSV with student data) can never end up in the image |
| 236 | **CI builds the image and smoke-tests it: migrations run from the image, then the API (health, web app, page refresh, docs off, login refused), worker (ping) and scheduler (started) run from it against throw-away PostgreSQL + Redis** | The image that will be deployed is proven to start and work, not only the code |
| 237 | **Knowledge-base originals: KB_STORAGE=local (folder, default) or blob (Azure Blob Storage container, managed identity sign-in, Storage Blob Data Contributor role; no storage key). Chosen over an Azure Files mount, which needs a storage key (managed identity only in preview)** | Container disks are wiped on restart; no long-lived key in production |
| 238 | **Azure: one resource group rg-lqa-prod in Central India, everything described in Bicep (infra/) and applied by the Infrastructure workflow after approval in the GitHub environment "production"; PostgreSQL may use its own region setting** | Repeatable, reviewed changes; a refused database size does not move the rest |
| 239 | **LQA has its own PostgreSQL 18 Flexible Server (Burstable B1ms, public access with the Azure-services rule, SSL, 7-day backups); SACS keeps its own server** | Independent pause, upgrades and restores per application |
| 240 | **Azure Managed Redis (Balanced B0, no high availability, NoEviction, non-clustered endpoint, TLS); its connection string is written to Key Vault on every run** | Managed service; a Redis recreated after a pause needs no manual step; Celery needs one endpoint |
| 241 | **GitHub signs in with OIDC through a user-assigned identity created once by scripts/azure_bootstrap.ps1; it trusts both GitHub subject formats and may only hand out four roles, on rg-lqa-prod only** | No Azure password in GitHub; least privilege; the login keeps working if GitHub changes the subject format |
| 242 | **Every secret lives in Key Vault (personal data such as test numbers and alert addresses too); the apps read them with their managed identity; a feature's secrets are required only when the feature is switched on** | Nothing secret or personal in Git; the app can go live step by step |
| 243 | **Until the first app deployment the container apps run Microsoft's sample image; an Infrastructure run keeps the app image that is running** | Resources can be created before the app exists; re-running Infrastructure never rolls the app back |
| 244 | **Database pools are small in Azure (3 + 2 per process) to stay within B1ms's connection limit** | API, worker and migrations fit together on the smallest server |
