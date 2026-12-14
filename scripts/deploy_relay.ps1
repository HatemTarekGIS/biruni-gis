<#
.SYNOPSIS
Deploys the Biruni Cloudflare Worker relay from relay\.

wrangler is the exact version pinned in relay\package.json and relay\package-lock.json: this script runs
"npm ci --ignore-scripts" (the lock file decides, no install scripts) and then "npx --no-install wrangler", so nothing
is fetched at deploy time except the locked packages. Update the pin on purpose (npm install wrangler@<x.y.z>
--save-exact, review the lock file diff), never by deploying.

TWO TOKENS, ONE PER WORKER. Use the token below for this script only; the statistics Worker has its own token
(see deploy_stats.ps1) because it also needs D1. Give each token an expiry date, restrict it to the owner's IP address
when possible, and delete it in the Cloudflare dashboard after the deploy.

Required Cloudflare API token permissions (relay token):
- Account · Workers Scripts · Edit
- Zone biruni-gis.com · Workers Routes · Edit
- Zone · Zone · Read
- Account Settings · Read (quiets wrangler)
- User Details · Read (quiets wrangler)
(no D1, no R2)

Required environment variables:
- CLOUDFLARE_API_TOKEN
- CLOUDFLARE_ACCOUNT_ID
#>
param(
    [switch]$DryRun
)

if ([string]::IsNullOrWhiteSpace($env:CLOUDFLARE_API_TOKEN) -or
    [string]::IsNullOrWhiteSpace($env:CLOUDFLARE_ACCOUNT_ID)) {
    Write-Error "CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID must be set."
    exit 1
}

$relayDir = Join-Path (Split-Path -Parent $PSScriptRoot) "relay"
Push-Location $relayDir
try {
    npm ci --ignore-scripts
    if ($LASTEXITCODE -ne 0) {
        Write-Error "npm ci failed: wrangler could not be installed from relay\package-lock.json."
        exit 1
    }
    if ($DryRun) {
        npx --no-install wrangler deploy --dry-run --outdir ..\build\relay
    } else {
        npx --no-install wrangler deploy
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
