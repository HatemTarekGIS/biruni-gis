<#
.SYNOPSIS
Deploys the Biruni statistics Worker (visit and update-check counts, stats\) to Cloudflare.

Refuses to run when stats\wrangler.toml still has the placeholder database_id "TO_FILL"
(run "npx --yes wrangler@4 d1 create biruni-stats" first and put its id in) or when it contains the word TEST
(the test hooks of the Worker must never reach the live site).

-DryRun builds the bundle into build\stats and deploys nothing.

Required Cloudflare API token permissions:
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
    if ($DryRun) {
        npx --yes wrangler@4 deploy --dry-run --outdir ..\build\stats
    } else {
        npx --yes wrangler@4 deploy
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
