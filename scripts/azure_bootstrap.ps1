<#
.SYNOPSIS
  One-time Azure + GitHub setup for deploying the Lead Qualification Agent (run as Owner).

.DESCRIPTION
  1. Creates the resource group (default rg-lqa-prod in Central India).
  2. Creates the identity GitHub Actions deploys with (id-lqa-github), trusted only for this
     repository's "production" environment, with rights on that resource group only
     (infra/bootstrap/github-identity.bicep).
  3. In GitHub: creates the "production" environment with you as the required reviewer, stores
     the Azure IDs as environment variables and a generated PostgreSQL admin password as an
     environment secret (only if it is not there yet; it is never printed).

  Safe to run again: everything is created or updated in place.
  Needs: Azure CLI (az login done), GitHub CLI (gh auth login done), run from the project folder.

.EXAMPLE
  scripts\azure_bootstrap.ps1
  scripts\azure_bootstrap.ps1 -Location southindia
  scripts\azure_bootstrap.ps1 -SkipGitHub        # Azure part only; set GitHub by hand (docs\azure_setup.md)
#>
param(
  [string]$ResourceGroup = "rg-lqa-prod",
  [string]$Location = "centralindia",
  [string]$GitHubEnvironment = "production",
  [switch]$SkipGitHub
)
$ErrorActionPreference = "Continue"   # az / gh write notices to stderr; exit codes are checked
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "[FAIL] $text" -ForegroundColor Red; exit 1 }
function Ok($text)   { Write-Host "[ OK ] $text" -ForegroundColor Green }
function Check($what) { if ($LASTEXITCODE -ne 0) { Fail $what } }

function New-Password([int]$Length = 32) {
  $sets = @("ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789")
  $all = -join $sets
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $bytes = New-Object byte[] $Length
  do {
    $rng.GetBytes($bytes)
    $chars = foreach ($b in $bytes) { $all[$b % $all.Length] }
    $text = -join $chars
  } until (($text -cmatch "[A-Z]") -and ($text -cmatch "[a-z]") -and ($text -match "[0-9]") -and ($text -cmatch "^[A-Za-z]"))
  return $text
}

# ---------------------------------------------------------------------------- checks
Step "Checking the tools and the Azure sign-in"
if (-not (Get-Command az -ErrorAction SilentlyContinue)) { Fail "Azure CLI (az) is not installed" }
$account = az account show --only-show-errors -o json | ConvertFrom-Json
Check "Not signed in to Azure: run 'az login' first"
Write-Host "Subscription : $($account.name) ($($account.id))"
Write-Host "Signed in as : $($account.user.name)"
Write-Host "Creates      : resource group $ResourceGroup in $Location + identity id-lqa-github"

$remote = (git remote get-url origin) 2>$null
if ($remote -notmatch "github\.com[/:]([^/]+)/([^/]+?)(\.git)?$") { Fail "Could not read the GitHub repository from 'git remote get-url origin'" }
$owner = $Matches[1]; $repo = $Matches[2]
Write-Host "GitHub repo  : $owner/$repo (environment '$GitHubEnvironment')"
$answer = Read-Host "Continue? Type YES"
if ($answer -ne "YES") { Write-Host "Stopped, nothing changed."; exit 0 }

$haveGh = [bool](Get-Command gh -ErrorAction SilentlyContinue)
$ownerId = ""; $repoId = ""
if ($haveGh) {
  $ids = gh api "repos/$owner/$repo" --jq "[.owner.id, .id] | @tsv" 2>$null
  if ($LASTEXITCODE -eq 0 -and $ids) {
    $ownerId, $repoId = ($ids -split "`t")
    Ok "GitHub IDs: owner $ownerId, repository $repoId"
  } else {
    Write-Host "[WARN] GitHub CLI cannot see $owner/$repo; only the classic subject will be trusted" -ForegroundColor Yellow
  }
}

# ---------------------------------------------------------------------------- Azure
Step "Resource group"
az group create -n $ResourceGroup -l $Location --tags project=lead-qualification environment=production managedBy=bicep --only-show-errors -o none
Check "Could not create the resource group"
Ok "$ResourceGroup ($Location)"

Step "Deployment identity for GitHub (Bicep)"
$out = az deployment group create -g $ResourceGroup -n lqa-github-identity `
  -f infra/bootstrap/github-identity.bicep `
  -p githubOwner=$owner githubRepo=$repo githubOwnerId=$ownerId githubRepoId=$repoId githubEnvironment=$GitHubEnvironment `
  --only-show-errors --query properties.outputs -o json | ConvertFrom-Json
Check "The identity deployment failed (see the error above)"
$clientId = $out.clientId.value
$tenantId = $out.tenantId.value
Ok "id-lqa-github, client ID $clientId"
$out.subjects.value | ForEach-Object { Write-Host "   trusted subject: $_" }

$adminObjectId = az ad signed-in-user show --query id -o tsv --only-show-errors
Check "Could not read your user object ID"

$vars = [ordered]@{
  AZURE_CLIENT_ID       = $clientId
  AZURE_TENANT_ID       = $tenantId
  AZURE_SUBSCRIPTION_ID = $account.id
  AZURE_RESOURCE_GROUP  = $ResourceGroup
  ADMIN_OBJECT_ID       = $adminObjectId
}

# ---------------------------------------------------------------------------- GitHub
if ($SkipGitHub -or -not $haveGh) {
  Step "GitHub (do by hand: docs\azure_setup.md, step 2)"
  Write-Host "Environment '$GitHubEnvironment' with you as required reviewer, these variables:"
  $vars.GetEnumerator() | ForEach-Object { Write-Host ("   {0,-22} {1}" -f $_.Key, $_.Value) }
  Write-Host "and the secret PG_ADMIN_PASSWORD (a strong password, 12+ characters)."
  exit 0
}

Step "GitHub environment '$GitHubEnvironment' (you approve every deployment)"
$me = gh api user --jq ".id"
Check "GitHub CLI is not signed in: run 'gh auth login'"
$body = @{ reviewers = @(@{ type = "User"; id = [int64]$me }) } | ConvertTo-Json -Depth 4 -Compress
$tmp = (New-TemporaryFile).FullName
Set-Content -Path $tmp -Value $body -Encoding ascii
gh api -X PUT "repos/$owner/$repo/environments/$GitHubEnvironment" --input $tmp | Out-Null
$putOk = $LASTEXITCODE -eq 0
Remove-Item $tmp
if ($putOk) { Ok "environment ready, required reviewer: you" }
else { Write-Host "[WARN] Could not set the required reviewer (your GitHub plan may not allow it for private repos). Add it in Settings -> Environments." -ForegroundColor Yellow
       gh api -X PUT "repos/$owner/$repo/environments/$GitHubEnvironment" | Out-Null; Check "Could not create the environment" }

foreach ($v in $vars.GetEnumerator()) {
  gh variable set $v.Key --env $GitHubEnvironment -R "$owner/$repo" --body $v.Value | Out-Null
  Check "Could not set variable $($v.Key)"
}
Ok "variables: $($vars.Keys -join ', ')"

$existing = gh secret list --env $GitHubEnvironment -R "$owner/$repo" --json name --jq ".[].name"
if ($existing -contains "PG_ADMIN_PASSWORD") {
  Ok "secret PG_ADMIN_PASSWORD already set (kept)"
} else {
  gh secret set PG_ADMIN_PASSWORD --env $GitHubEnvironment -R "$owner/$repo" --body (New-Password) | Out-Null
  Check "Could not set secret PG_ADMIN_PASSWORD"
  Ok "secret PG_ADMIN_PASSWORD generated and stored (also copied to Key Vault by the first Infrastructure run)"
}

Step "Done"
Write-Host "Next: GitHub -> Actions -> Infrastructure -> Run workflow (docs\azure_setup.md, step 3)."
