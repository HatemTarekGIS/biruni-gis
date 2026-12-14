<#
.SYNOPSIS
Deploys the Biruni statistics Worker (visit and update-check counts, stats\) to Cloudflare.

Refuses to run when stats\wrangler.toml still has the placeholder database_id "TO_FILL"
(run "npx --no-install wrangler d1 create biruni-stats" in stats\ first and put its id in) or when it contains the word TEST
(the test hooks of the Worker must never reach the live site), or (not with -DryRun) when the Worker has no secret
STATS_KEY ("npx --no-install wrangler secret put STATS_KEY" in stats\: any long random text, kept only there and in
the owner's password manager). Without that key the Worker counts nothing.

wrangler is the exact version pinned in stats\package.json and stats\package-lock.json: this script runs
"npm ci --ignore-scripts" and then "npx --no-install wrangler", so nothing is fetched at deploy time except the locked
packages. Update the pin on purpose, never by deploying.

-DryRun builds the bundle into build\stats and deploys nothing.

TWO TOKENS, ONE PER WORKER. This is the statistics token (it needs D1); the relay has its own, smaller token
(see deploy_relay.ps1). Give each token an expiry date, restrict it to the owner's IP address when possible, and delete
it in the Cloudflare dashboard after the deploy.

Required Cloudflare API token permissions (stats token):
- Account · Workers Scripts · Edit
- Account · D1 · Edit
- Zone biruni-gis.com · Workers Routes · Edit
- Zone · Zone · Read
- Account Settings · Read (quiets wrangler)
- User Details · Read (quiets wrangler)

Required environment variables:
- CLOUDFLARE_API_TOKEN
- CLOUDFLARE_ACCOUNT_ID
#>
param(
    [switch]$DryRun
)

$statsDir = Join-Path (Split-Path -Parent $PSScriptRoot) "stats"
$toml = Join-Path $statsDir "wrangler.toml"
if (-not (Test-Path -LiteralPath $toml)) {
    Write-Error "stats\wrangler.toml not found."
    exit 1
}
$text = [System.IO.File]::ReadAllText($toml)
if ($text -cmatch '\bTEST\b') {
    Write-Error "stats\wrangler.toml contains TEST: the test hooks must never be deployed. Refusing."
    exit 1
}
if ($text -match 'database_id\s*=\s*"TO_FILL"') {
    Write-Error "stats\wrangler.toml still has database_id = ""TO_FILL"": create the database first (wrangler d1 create biruni-stats). Refusing."
    exit 1
}

if ([string]::IsNullOrWhiteSpace($env:CLOUDFLARE_API_TOKEN) -or
    [string]::IsNullOrWhiteSpace($env:CLOUDFLARE_ACCOUNT_ID)) {
    Write-Error "CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID must be set."
    exit 1
}

Push-Location $statsDir
try {
    npm ci --ignore-scripts
    if ($LASTEXITCODE -ne 0) {
        Write-Error "npm ci failed: wrangler could not be installed from stats\package-lock.json."
        exit 1
    }
    if ($DryRun) {
        npx --no-install wrangler deploy --dry-run --outdir ..\build\stats
    } else {
        # only the names of the secrets are listed, never their values
        $secretNames = (npx --no-install wrangler secret list --format json) -join "`n"
        if ($LASTEXITCODE -ne 0 -or $secretNames -notmatch '"name"\s*:\s*"STATS_KEY"') {
            Write-Error "The Worker has no secret STATS_KEY (or the list could not be read). Without it nothing is counted. Run: npx --no-install wrangler secret put STATS_KEY (in stats\), then deploy again. Refusing."
            exit 1
        }
        npx --no-install wrangler deploy
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
