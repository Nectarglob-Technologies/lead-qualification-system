# Azure setup (phase D: the resources)

Everything LQA needs in Azure is described in `infra/` (Bicep) and created by the GitHub
workflow **Infrastructure**. You do steps 1-6 once. After that, a change to the resources is a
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
| Deploy: migrations job failed | Azure portal -> rg-lqa-prod -> `lqa-migrate` -> Execution history -> the run -> Console logs |

## Cost

Roughly, per month while running: PostgreSQL B1ms with 32 GB, Azure Managed Redis B0, the API
and worker always on (0.5 vCPU each) plus a small scheduler, registry Basic, a few GB of logs.
Check the real figures in Cost Management after the first days. Pause / resume (phase G) stops
the apps and the server and deletes Redis and the registry while LQA is not in use.
