# Azure setup (phase D: the resources)

Everything LQA needs in Azure is described in `infra/` (Bicep) and created by the GitHub
workflow **Infrastructure**. You do steps 1-4 once. After that, a change to the resources is a
change to `infra/` plus a run of the workflow.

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
- in GitHub: creates the environment **production** with you as the required reviewer, sets the
  variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`,
  `AZURE_RESOURCE_GROUP`, `ADMIN_OBJECT_ID` and generates the secret `PG_ADMIN_PASSWORD`
  (never shown; the first Infrastructure run also copies it to Key Vault as `pg-admin-password`).

Running it again is safe (it updates in place and keeps an existing `PG_ADMIN_PASSWORD`).

## 2. Check GitHub

Repository -> Settings -> Environments -> **production**: you are the required reviewer, and the
five variables and the secret are there. (If the script could not set the reviewer, add it here.
Without the GitHub CLI: `scripts\azure_bootstrap.ps1 -SkipGitHub` prints the values to enter.)

## 3. Create the resources

GitHub -> Actions -> **Infrastructure** -> Run workflow (`deploy`) -> **Review deployments** ->
approve `production`. Choose `preview` instead to only see what would change.

The run checks the settings, checks that Azure offers PostgreSQL 18 in the chosen size and
region, shows the preview, then creates everything: about **20-30 minutes** the first time
(PostgreSQL and Redis are the slow ones). The summary at the end lists the names and the app
address; opening it shows Microsoft's sample page until phase E.

## 4. Enter the secrets in Key Vault

You have the **Key Vault Secrets Officer** role on the vault (given by step 3; allow a few
minutes). Use the vault name from the run summary:

```powershell
$kv = "kv-lqa-xxxxxxxx"
function New-Secret { python -c "import secrets; print(secrets.token_urlsafe(48))" }

az keyvault secret set --vault-name $kv -n jwt-secret-key    --value (New-Secret) -o none
az keyvault secret set --vault-name $kv -n db-app-password   --value (New-Secret) -o none
az keyvault secret set --vault-name $kv -n db-owner-password --value (New-Secret) -o none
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

## Cost

Roughly, per month while running: PostgreSQL B1ms with 32 GB, Azure Managed Redis B0, the API
and worker always on (0.5 vCPU each) plus a small scheduler, registry Basic, a few GB of logs.
Check the real figures in Cost Management after the first days. Pause / resume (phase G) stops
the apps and the server and deletes Redis and the registry while LQA is not in use.
