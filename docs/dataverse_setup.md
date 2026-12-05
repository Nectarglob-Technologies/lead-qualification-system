# Dataverse as a test CRM (step C1)

Microsoft Dataverse stands in for a client CRM until one gives us access. The agent talks to
it through a **connector**; another CRM later (LeadSquared, Zoho, Salesforce ...) is another
connector, and nothing in the import, cleaning, priority or qualification code changes.

**C1 is read-only.** Nothing is written to our PostgreSQL database and nothing is written to
the CRM by the agent (`CRM_WRITE_BACK_ENABLED` must stay `false`). Only two sandbox scripts
write to Dataverse, and only after `--apply`: `dataverse_setup` (creates the tables) and
`dataverse_seed` (loads/removes rows marked as test data).

You need a **work or school account** (Microsoft Entra ID). About 20 minutes, once.

## 1. Developer environment

1. Sign up for the **Power Apps Developer Plan** (free) with your work account, as described in
   https://learn.microsoft.com/power-platform/developer/create-developer-environment An environment named like "Your Name's Environment" is created.
2. Open the **Power Platform admin center** (https://admin.powerplatform.microsoft.com) >
   **Manage > Environments** > your developer environment. Copy the **Environment URL**
   (e.g. `https://org1a2b3c4d.crm8.dynamics.com`).
3. Note: developer environments that are not used for a long time are switched off by
   Microsoft. Running `scripts\crm_check.ps1` now and then counts as use.

## 2. App registration (the agent's login)

1. **Microsoft Entra admin center** (https://entra.microsoft.com) > **Applications > App
   registrations > New registration**.
   - Name: `LQ Agent - Dataverse dev`
   - Supported account types: **this organizational directory only** (single tenant)
   - Redirect URI: leave empty. Click **Register**.
2. On the app's **Overview**, copy **Application (client) ID** and **Directory (tenant) ID**.
3. **Certificates & secrets > Client secrets > New client secret** (e.g. 6 months). Copy the
   **Value** column immediately (it is shown once). Not the "Secret ID".
4. No API permissions are needed: the app gets its access from a security role in the
   environment (step 4).

## 3. Solution and publisher (prefix `yp`)

1. **Power Apps** (https://make.powerapps.com), pick your developer environment (top right).
2. **Solutions > New solution**:
   - Display name `Lead Qualification Sandbox`, Name **`LeadQualificationSandbox`**
   - Publisher: **New publisher** - Display name `Yangpoo`, Name `yangpoo`,
     Prefix **`yp`** (the choice value prefix is filled in; keep it).
   - Version `1.0.0.0`. **Create**.

## 4. Application user (temporarily System Customizer)

1. Power Platform admin center > your environment > **Settings > Users + permissions >
   Application users > New app user**.
2. **Add an app**: choose `LQ Agent - Dataverse dev`. Business unit: the default one.
3. Security roles: **System Customizer** (needed only to create tables and load test data).
   **Create**.

## 5. Settings and first check

Add to `.env` (never commit `.env`):

```
CRM_PROVIDER=dataverse
CRM_WRITE_BACK_ENABLED=false
DATAVERSE_URL=https://org1a2b3c4d.crm8.dynamics.com
DATAVERSE_TENANT_ID=<Directory (tenant) ID>
DATAVERSE_CLIENT_ID=<Application (client) ID>
DATAVERSE_CLIENT_SECRET=<client secret VALUE>
DATAVERSE_SOLUTION=LeadQualificationSandbox
DATAVERSE_PREFIX=yp
DATAVERSE_TEST_DATA_ALLOWED=true
```

```powershell
scripts\setup.ps1                       # installs msal and httpx
scripts\crm_check.ps1                   # [ OK ] Login; tables not found yet (expected)
scripts\dataverse_setup.ps1             # PREVIEW: lists 3 tables + their columns
scripts\dataverse_setup.ps1 --apply     # creates them in the solution (1-3 minutes)
scripts\dataverse_setup.ps1             # again: "Nothing to create"
scripts\dataverse_seed.ps1              # PREVIEW: 3 counsellors, 54 enquiries, 6 activities
scripts\dataverse_seed.ps1 --apply      # loads them, marked Test data = Yes
```

## 6. Restrict the application user (do not skip)

1. Power Platform admin center > environment > **Settings > Users + permissions > Security
   roles > + New role**. Name `LQ Integration`, business unit: the default one.
2. Tab **Custom Entities**: for **Enquiry**, **CRM activity** and **Counsellor** set
   **Read** to **Organization** (full green circle). Leave Create, Write, Delete, Append,
   Assign, Share empty (write access comes in step C3, after your approval).
3. Tab **Customization**: set **Read** to Organization for **Entity**, **Attribute** (shown as
   Field in some views), **Relationship**, **Solution** and **Publisher** (the connector reads
   table definitions). In the newer role editor, search for these names in the table list.
   If `crm_check` later reports a security-role problem on a table definition, one of these is
   missing.
4. **Save and close**.
5. **Application users** > `LQ Agent - Dataverse dev` > **Edit security roles**: tick
   **LQ Integration**, **untick System Customizer**, Save.
6. Set `DATAVERSE_TEST_DATA_ALLOWED=false` in `.env` again.

```powershell
scripts\crm_check.ps1 --validate
```

Expected: every line `[ OK ]`; **54 leads read, 53 would be imported, 1 rejected (DV-1011:
no phone and no email)**, warnings for DV-1004 (email typo) and DV-1010 (made-up number);
6 activities, 5 linked to a lead (CRM9999 has none). The same numbers as checking
`docs\sample_leads.csv` in the import wizard. Nothing is saved.

To load or remove test data again later: give the app **System Customizer** back for a
moment, set `DATAVERSE_TEST_DATA_ALLOWED=true`, run the seed script, then undo both.

## Tables created (prefix `yp`)

| Table | What | Main columns |
|---|---|---|
| `yp_enquiry` | Leads | `yp_leadnumber` (DV-..., unique key), name, mobile, alternate mobile, email, city, state, language, source, campaign, course interested, enquiry date, status, last call outcome / date, counsellor name, remarks, next follow-up, consent, WhatsApp opt-in, **do not contact**, **DND**, assigned counsellor (lookup) |
| | written by the agent from C3 | AI qualification status (choice), AI score, BANT budget / authority / need / timeline, AI priority, AI summary, AI exclusion reason, AI updated on |
| `yp_crmactivity` | Calls and notes | enquiry (lookup), type (Call / Note / WhatsApp / Email / AI note), call outcome, notes, date, counsellor name, created by agent, agent reference |
| `yp_counsellor` | Counsellors | name, email (matched to staff users), active |

Every table also has **Test data** (Yes/No) and **Seed reference**. Status and source are
text, not choice lists, so any value a CRM sends is kept as it is.

## Safety rules of the sandbox scripts

- Both scripts only **preview** unless you add `--apply`.
- `dataverse_setup` only creates what is missing, inside `DATAVERSE_SOLUTION`, and refuses
  when the solution is missing, managed, or has another prefix than `DATAVERSE_PREFIX`.
  It never deletes or changes existing tables or columns.
- `dataverse_seed` runs only with `CRM_PROVIDER=dataverse`, `DATAVERSE_TEST_DATA_ALLOWED=true`
  and `APP_ENV` not production. Every row it creates has Test data = Yes and a seed reference;
  running it again skips rows that exist and never overwrites a record (a lead number that is
  already used is reported and left alone).
- `--cleanup` lists, then deletes **only** rows with Test data = Yes **and** a seed reference,
  only in the three `yp_` tables. Records typed by a person are never touched.
- The connector itself cannot write: its client refuses any request except GET.

## Troubleshooting

| Message | Fix |
|---|---|
| `Microsoft login failed: the client secret is wrong (AADSTS7000215)` | Use the secret **Value**, not the Secret ID |
| `... DATAVERSE_TENANT_ID does not exist (AADSTS90002)` | Copy the Directory (tenant) ID again |
| `the environment URL is wrong ... (AADSTS500011)` | Check `DATAVERSE_URL` (Environment URL) |
| `Dataverse refused the login. Is the app added as an Application user ...` | Step 4 |
| `The application user's security role does not allow this` | Step 4 (setup/seed) or step 6 (checks) |
| `Table yp_enquiry does not exist ... run scripts\dataverse_setup.ps1` | Step 5 |
| `Solution 'LeadQualificationSandbox' not found` | Step 3, or set `DATAVERSE_SOLUTION` to the solution's Name |
| `... has publisher prefix 'xx', DATAVERSE_PREFIX is 'yp'` | Set `DATAVERSE_PREFIX` to the publisher's prefix |
| `Test data refused: DATAVERSE_TEST_DATA_ALLOWED is not true` | Expected outside seeding; set it only while seeding |

Live read-only tests (optional): `scripts\test.ps1 -Live` also runs the Azure AI Foundry live
tests. Only the Dataverse ones:
`cd backend; .venv\Scripts\python -m pytest tests\live\test_crm_live.py --live -q`
