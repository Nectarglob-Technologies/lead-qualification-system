# Azure setup (phase D: the resources)

Everything LQA needs in Azure is described in `infra/` (Bicep) and created by the GitHub
workflow **Infrastructure**. You do steps 1-11 once (step 12 is for pausing). After that, a change to the resources is a
change to `infra/` plus a run of Infrastructure, and a new app version is a run of **Deploy to
Azure**. Every workflow that changes Azure is started by hand, from `main` only, and the
destructive ones ask you to type a word (`RESTORE`, `DEPLOY`).

| Resource (in `rg-lqa-prod`, Central India) | Purpose |
|---|---|
| `id-lqa-github` | identity GitHub deploys with (step 1); rights on this resource group only |
| `id-lqa-<suffix>` | the app's identity: pulls images, reads Key Vault, writes KB files, sends email (Exchange, phase F) |
| `psql-lqa-<suffix>` | PostgreSQL 18, Burstable B1ms, database `lead_qualification`, extensions VECTOR / PG_TRGM / CITEXT, backups 7 days |
| `redis-lqa-<suffix>` | Azure Managed Redis (job queue and locks), TLS |
| `kv-lqa-<suffix>` | Key Vault: every secret (step 4) |
| `crlqa<suffix>` | container registry (images, phase E) |
| `stlqa<suffix>` | storage: `kb-originals` (KB files), `db-backups` (nightly backups, 90 days) |
| `cae-lqa-<suffix>` + `lqa-api`, `lqa-worker`, `lqa-scheduler`, `lqa-migrate` | Container Apps. Until phase E they run Microsoft's sample page |
| `log-lqa-<suffix>` | logs of every app (30 days) |

`<suffix>` is the same 8 characters everywhere; the Infrastructure run shows the real names.

---

## Before you start: the repository name

Azure trusts the deployments of one exact repository name. The repository is currently called
`lead-qualifcation-system` (missing "i"). If you want to correct it, do it **now**, before step 1:
GitHub -> repository -> Settings -> Repository name, then on your PC:

```powershell
git remote set-url origin https://github.com/Nectarglob-Technologies/lead-qualification-system.git
```

Renaming later means running step 1 again.

## 1. Bootstrap (once, as subscription Owner)

```powershell
az login
gh auth login            # if not signed in yet
scripts\azure_bootstrap.ps1
```

It shows the subscription and repository and asks you to type `YES`, then:
- creates the resource group `rg-lqa-prod` (Central India);
- creates `id-lqa-github` with **Contributor** and a limited **Role Based Access Control
  Administrator** role (it may only hand out AcrPull, Key Vault Secrets User / Officer and
  Storage Blob Data Contributor), both on `rg-lqa-prod` only. It trusts the GitHub environment
  `production` of this repository, in both subject formats GitHub uses;
- in GitHub: creates the environment **production** (with you as required reviewer where the
  GitHub plan allows it: on Free, Pro and Team that rule exists only for public repositories), sets the
  variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`,
  `AZURE_RESOURCE_GROUP`, `ADMIN_OBJECT_ID` and generates the secret `PG_ADMIN_PASSWORD`
  (never shown; the first Infrastructure run also copies it to Key Vault as `pg-admin-password`).

Running it again is safe (it updates in place and keeps an existing `PG_ADMIN_PASSWORD`).

## 2. Check GitHub

Repository -> Settings -> Environments -> **production**: the five variables and the secret are
there. Under *Deployment branches and tags* choose **Selected branches and tags** and add `main`,
so only reviewed code can sign in to Azure. (Without the GitHub CLI: `scripts\azure_bootstrap.ps1 -SkipGitHub` prints the values to enter.)

## 3. Create the resources

GitHub -> Actions -> **Infrastructure** -> Run workflow (branch `main`, mode `deploy`). Choose
`preview` instead to only see what would change. On this subscription Azure refused PostgreSQL
B1ms in Central India although it is listed there; the database then runs in the region set by
`postgresLocation` in `infra/main.prod.bicepparam` (for example South India, where SACS runs B1ms).

The run checks the settings, checks that Azure offers PostgreSQL 18 in the chosen size and
region, shows the preview, then creates everything: about **20-30 minutes** the first time
(PostgreSQL and Redis are the slow ones). The summary at the end lists the names and the app
address; opening it shows Microsoft's sample page until phase E.

## 4. Enter the secrets in Key Vault

You have the **Key Vault Secrets Officer** role on the vault (given by step 3; allow a few
minutes). Use the vault name from the run summary:

```powershell
$kv = az deployment group show -g rg-lqa-prod -n lqa-infra --query properties.outputs.keyVaultName.value -o tsv
function New-Secret { python -c "import secrets; print(secrets.token_urlsafe(48))" }

# --value=... keeps a value that starts with "-" from being read as an option
az keyvault secret set --vault-name $kv -n jwt-secret-key    --value="$(New-Secret)" -o none
az keyvault secret set --vault-name $kv -n db-app-password   --value="$(New-Secret)" -o none
az keyvault secret set --vault-name $kv -n db-owner-password --value="$(New-Secret)" -o none
az keyvault secret list --vault-name $kv --query "[].name" -o tsv
```

| Secret | Needed | What |
|---|---|---|
| `redis-url`, `pg-admin-password` | - | written by the Infrastructure run, don't change them |
| `jwt-secret-key` | always | signs staff logins (at least 32 characters) |
| `db-app-password` | always | password of the database login `lq_app` (created in phase F) |
| `db-owner-password` | always | password of `lq_owner`, used only by the migrations job (phase F) |
| `azure-ai-api-key` | when `AI_PROVIDER` = `foundry` | Foundry key |
| `whatsapp-access-token`, `whatsapp-app-secret`, `whatsapp-verify-token` | when `WHATSAPP_ENABLED` = `true` | from Meta |
| `whatsapp-test-numbers` | when `WHATSAPP_ENABLED` = `true` | comma-separated test numbers |
| `email-mailbox`, `email-link-secret` | when `EMAIL_ENABLED` = `true` | LQA mailbox; a random secret like `jwt-secret-key` |
| `email-test-recipients`, `alert-emails` | when `EMAIL_ENABLED` = `true` | comma-separated addresses |

Phone numbers and email addresses are kept in Key Vault, not in Git. A feature switched on in
`infra/main.prod.bicepparam` needs its secrets **before** the next deployment, or the apps
cannot start. Secrets are never printed: `--value` reads them from the command, and `-o none`
keeps the output quiet.

## 5. Load your database (Database restore)

Run **Infrastructure** once more first (it gives you and GitHub the rights for the next steps).
Then, on your PC, with the PostgreSQL 18 tools (keep the dump outside the project folder: it holds
personal data):

```powershell
$st = az deployment group show -g rg-lqa-prod -n lqa-infra --query properties.outputs.storageAccountName.value -o tsv
pg_dump -h localhost -U postgres -d "Lead_Qualification_Db" -Fc --no-owner --no-privileges -f D:\Backups\lqa_local.dump
az storage blob upload --auth-mode login --account-name $st -c db-backups -n imports/lqa_local.dump -f D:\Backups\lqa_local.dump --overwrite
az storage blob upload-batch --auth-mode login --account-name $st -d kb-originals -s uploads\kb
```

(The last line copies the knowledge-base originals, so re-processing works in Azure; skip it if
`uploads\kb` is empty.) Then GitHub -> Actions -> **Database restore** -> Run workflow: file
`imports/lqa_local.dump`, confirm `RESTORE`. It stops the apps, creates the logins `lq_owner` and
`lq_app` with the Key Vault passwords and the extensions, replaces the schema `lq` with the dump,
gives `lq_app` the same rights as on your PC (read-only on `alembic_version`), shows the counts
and starts the apps again. The firewall is opened for that run's machine only and always closed.
Uploaded dumps are deleted automatically after 7 days.

## 6. Deploy the app (Deploy to Azure)

GitHub -> Actions -> **Deploy to Azure** -> Run workflow (branch `main`), confirm `DEPLOY`. It
checks that CI passed for that commit and that the required secrets exist, builds the image in
the container registry, switches the apps to it (through Infrastructure), runs the migrations job
`lqa-migrate`, then checks `/health/ready` and the web app. The summary shows the app address;
sign in with your existing staff account. Run it again for every new version.

## 7. Nightly backup (Database backup)

Runs by itself every night at 01:30 IST and writes `db-backups/nightly/lqa-<date>.dump` (kept 90
days). Run it once by hand to see it work: Actions -> **Database backup** -> Run workflow. The
summary shows the file name; restore one with **Database restore** (file `nightly/lqa-....dump`).
While the server is stopped (paused) the backup is skipped.

## Switching a feature on (email, WhatsApp, AI)

Always the same four steps, one feature at a time, each tested before the next:

1. **Secrets** into Key Vault (`--value=` keeps a value that starts with `-` intact):
   ```powershell
   $rg = "rg-lqa-prod"
   $o  = az deployment group show -g $rg -n lqa-infra --query properties.outputs -o json | ConvertFrom-Json
   $kv = $o.keyVaultName.value
   az keyvault secret set --vault-name $kv -n <secret-name> --value="<value>" -o none
   ```
2. **Settings**: change the feature's lines in `appSettings` in `infra/main.prod.bicepparam`.
3. **Commit and push**, wait for CI to turn green.
4. **Deploy to Azure** (`DEPLOY`). It refuses to start when a secret the feature needs is missing.

Checks run inside the worker container. Open a shell there (needs `az extension add --name containerapp`),
type the check, then `exit`:
```powershell
az containerapp exec -g $rg -n lqa-worker --command sh
```
**Who receives messages in Azure.** `APP_ENV` is `production` there, so two settings decide:

| `*_LIVE_SEND_ENABLED` | `*_RECIPIENTS` | Result |
|---|---|---|
| `'false'` | any | nothing is sent (queued messages are cancelled when they get too old) |
| `'true'` | `'test'` (default) | real messages, but **only** to the test addresses / numbers in Key Vault |
| `'true'` | `'all'` | every lead: **going live** for real students |

For the tests below use `'true'` + `'test'`. `'all'` is a separate, deliberate go-live decision.

## 8. Email (Outlook, with the app's managed identity)

The app signs in to Microsoft Graph as its own identity `id-lqa-<suffix>`: no client secret.

**a. Exchange, once** (Exchange Online PowerShell, `Connect-ExchangeOnline` as an Exchange admin).
The scope `LQA-Mailbox` already exists (docs/email_outlook.md); the IDs come from
`$o.appIdentityClientId.value` and `$o.appIdentityPrincipalId.value`:

```powershell
$appId = "<appIdentityClientId>"
$objId = "<appIdentityPrincipalId>"
New-ServicePrincipal -AppId $appId -ObjectId $objId -DisplayName "LQA App Identity"
New-ManagementRoleAssignment -App $appId -Role "Application Mail.Send"      -CustomResourceScope "LQA-Mailbox"
New-ManagementRoleAssignment -App $appId -Role "Application Mail.ReadWrite" -CustomResourceScope "LQA-Mailbox"
Test-ServicePrincipalAuthorization -Identity $appId -Resource <LQA mailbox address> | Format-Table
```

Both roles must show `InScope = True` (a mailbox outside the scope must show `False`). Exchange can
take up to an hour to apply new role assignments.

**b. Secrets**: `email-mailbox` (the LQA mailbox address), `email-link-secret` (random, like
`jwt-secret-key`), `email-test-recipients` and `alert-emails` (comma-separated addresses).

**c. Settings**: `EMAIL_ENABLED: 'true'`, `EMAIL_LIVE_SEND_ENABLED: 'true'`, `EMAIL_RECIPIENTS: 'test'`.
Then push and Deploy.

**d. Check**, in the worker shell: `python scripts/email_worker.py --check`. Then, in the app, send an invitation to a test lead whose address is in `email-test-recipients`.
Links in the email point at the Azure app address (no tunnel needed). The app registration's client
secret is no longer used in Azure; it stays only for your PC.

## 9. WhatsApp

**a. Token**: use a **permanent system-user token** (Meta Business Settings -> System users ->
Generate token, permissions `whatsapp_business_messaging` and `whatsapp_business_management`). The
temporary token in the developer page expires after 24 hours.

**b. Secrets**: `whatsapp-access-token`, `whatsapp-app-secret` (Meta app -> Settings -> Basic),
`whatsapp-verify-token` (any long random text you choose; Meta gets the same in step e),
`whatsapp-test-numbers` (comma-separated, with country code, e.g. `+9198...`).

**c. Settings**: `WHATSAPP_ENABLED: 'true'`, `WHATSAPP_LIVE_SEND_ENABLED: 'true'`,
`WHATSAPP_RECIPIENTS: 'test'`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID` (both from
the Meta app's WhatsApp -> API setup page).
Then push and Deploy: the app must be running before Meta checks the webhook.

**d. Meta webhook**: Meta app -> WhatsApp -> Configuration -> Webhook -> Edit: callback URL
`https://<app address>/webhooks/whatsapp`, verify token = `whatsapp-verify-token` -> Verify and
save; subscribe to the field `messages`. Meta has one webhook per app: from now on your PC no
longer receives WhatsApp messages.

**e. Check**: send "Hi" from a test number; within seconds the message appears on the lead in the
app and LQA answers.

## 10. AI (Azure AI Foundry)

**a. Secret**: `azure-ai-api-key`.

**b. Settings**, the same values as in your `backend\.env`: `AI_PROVIDER: 'foundry'`,
`AZURE_AI_ENDPOINT`, `AI_CHAT_API`, `AI_CHAT_DEPLOYMENT`, `AI_EMBED_DEPLOYMENT` (optional:
`AI_DAILY_BUDGET_INR`). Then push and Deploy.

**c. Check**, in the worker shell: `python scripts/ai_check.py`.

**d. Knowledge base**: upload the real documents (brochures, fees, FAQs, scholarships) in the app's
**Knowledge** page, then ask a test question in the worker shell:
`python scripts/kb_search.py "What is the MBA fee?"`. Documents uploaded while `AI_PROVIDER` was
still `fake` have words-only pieces: re-embed them once with `python scripts/kb_reindex.py`.

## 11. Go-live check

In the worker shell: `python scripts/check_go_live.py`. It lists what is ready (OK), what to look at (WARN) and what blocks going live (FAIL); while the
recipients are `'test'` it warns that only test addresses / numbers receive messages. Going live
for real students = `WHATSAPP_RECIPIENTS: 'all'` / `EMAIL_RECIPIENTS: 'all'`, push and Deploy: a
separate, deliberate decision after these checks pass.

## 12. Pause and resume (when LQA is not in use)

**Pause**: GitHub -> Actions -> **Pause** -> Run workflow (branch `main`, type `PAUSE`). It
1. takes a fresh database backup (the Database backup workflow); if that fails, nothing is paused
2. marks the resource group `lqa-state=paused`: **Deploy** and **Infrastructure** refuse from now on
3. stops `lqa-scheduler`, `lqa-worker` and `lqa-api`
4. deletes Redis and the container registry (both bill while they exist)
5. stops PostgreSQL (data and storage are kept)

Kept while paused: the database, Key Vault, storage (KB files, backups), logs and identities.
Azure starts a stopped PostgreSQL server again after 7 days; the nightly backup run sees the
`paused` mark and stops it again (so it runs at most about a day). While paused:

| | |
|---|---|
| WhatsApp messages from students | **lost**: Meta cannot reach the stopped API and gives up. Pause only when no campaign is running |
| Emails to the LQA mailbox | wait in the mailbox; read after Resume |
| Replies queued before the pause | not sent late after Resume (cancelled by the queue-age rule) |
| The app address | does not answer |

**Resume**: Actions -> **Resume** -> Run workflow (branch `main`, type `RESUME`). CI must have
passed for that commit: Resume deploys the latest `main`, like Deploy. It starts PostgreSQL,
recreates Redis and the registry (Infrastructure without the apps; the new Redis key goes to Key
Vault), builds the image, switches the apps to it, runs the migrations, starts the apps, checks
health and removes the mark. Most of the time is creating Redis. Pause and Resume are safe to
run again when a step failed.

Check that it worked: the Resume summary shows Database `true` and Redis `true`; sign in to the
app; in Cost Management the Redis and registry costs stop on the days LQA is paused.

## Changing settings later

Non-secret settings: edit `appSettings` in `infra/main.prod.bicepparam`, commit, push, run
**Infrastructure**. Secrets: `az keyvault secret set` as above, then restart the apps (phase E
adds this to the deployment). Sizes and regions: the parameters at the top of the same file.

## If something goes wrong

| Problem | What to do |
|---|---|
| Azure sign-in fails with `AADSTS700213 ... subject` | The repository was renamed or moved after step 1: run `scripts\azure_bootstrap.ps1` again |
| Pre-flight: size not offered | Change `postgresSku` or `postgresLocation` in `infra/main.prod.bicepparam` |
| `SkuNotAvailable` while creating PostgreSQL | Azure refused the size although it is listed. Delete the failed server (`az postgres flexible-server delete -g rg-lqa-prod -n psql-lqa-<suffix> --yes`), set `postgresLocation = 'southindia'` (or `postgresSku = 'Standard_B2s'`), push, run again. Resources already created are kept |
| `Forbidden` when setting a secret | The Key Vault role is still spreading: wait 5 minutes and try again |
| Settings present? fails | Step 1 has not run for this repository, or the environment is not called `production` |
| Database restore: `AuthorizationPermissionMismatch` on download | Run **Infrastructure** once after updating `infra/` (it gives GitHub read access to `db-backups`), wait 5 minutes |
| Deploy: "CI has not passed" | Wait for the CI run of that commit to turn green, then run Deploy again |
| Email round fails with `HTTP 410` | Graph forgot the saved reading position (old or expired): LQA now starts the folder again by itself; if it repeats, check the `LQA` folder still exists |
| Deploy or Infrastructure: "LQA is paused" | Run **Resume** (it also deploys the latest `main`) |
| Pause: an app "did not stop", or PostgreSQL is not Stopped | Wait a few minutes (Azure is busy, e.g. maintenance), run Pause again |
| Resume fails at "Recreate Redis and the registry" with an error about `deployApps` or the parameters | The Azure CLI on the runner did not accept the extra parameter: send the log; the apps are still stopped and the data is safe |
| Resume: an app "did not start" | Run Resume again; if it repeats, Azure portal -> the app -> Revisions and replicas -> the latest revision's Console logs |
| Deploy: migrations job failed | Azure portal -> rg-lqa-prod -> `lqa-migrate` -> Execution history -> the run -> Console logs |

## Cost

Roughly, per month while running: PostgreSQL B1ms with 32 GB, Azure Managed Redis B0, the API
and worker always on (0.5 vCPU each) plus a small scheduler, registry Basic, a few GB of logs.
Check the real figures in Cost Management after the first days. While paused (step 12) only
the database storage and its backups, Key Vault, the storage account and a little logging cost
money; the apps, the database server's compute, Redis and the registry cost nothing.
