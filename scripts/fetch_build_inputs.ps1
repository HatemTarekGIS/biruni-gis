<#
.SYNOPSIS
  Downloads and verifies everything scripts\build.ps1 needs that is not in the repository.

.DESCRIPTION
  Used the same way on a developer PC and in GitHub Actions (.github\workflows\build-installer.yml).
  Every file is checked against a sha256 pinned in this repository; a mismatch stops the build (nothing
  unverified is ever used). A file that is already present and matches is not downloaded again, a download goes
  to "<name>.part" first and replaces the old file only after it verified.

    1. the QGIS engine MSI                 -> _downloads\QGIS-OSGeo4W-<ver>.msi   (official QGIS download server)
    2. the command-line tools of scripts\engine-tools.txt (sha256 from that file)
                                           -> _downloads\tools\
    3. the Shapely wheel scripts\patch_engine.py puts into the engine (PyPI)
                                           -> _vendor\wheels\
    4. Inno Setup (pinned release from the Inno Setup GitHub project), installed silently into _tools\InnoSetup
       when _tools\InnoSetup\ISCC.exe is not there yet.

  To move to another QGIS release: change the $Msi block below (name, url, sha256; compute the sha256 of the
  official file once with Get-FileHash and compare it with a second mirror).
  Nothing here is secret and nothing paid: ECW/MrSID/Oracle stay excluded by scripts\engine-exclude.txt.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\fetch_build_inputs.ps1
  powershell -ExecutionPolicy Bypass -File scripts\fetch_build_inputs.ps1 -SkipInno
#>
param(
    [string]$Root = "",       # repository root (default: the folder above scripts\)
    [switch]$SkipMsi,
    [switch]$SkipInno
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
if (-not $Root) { $Root = Split-Path -Parent $PSScriptRoot }

# ---- pinned inputs --------------------------------------------------------------------------------------------
# QGIS 4.2.3-2 (OSGeo4W MSI). Mirrors are tried in order; the sha256 decides, not the mirror.
$Msi = @{
    Name = "QGIS-OSGeo4W-4.2.3-2.msi"
    Sha  = "c9b4b837350d00eecb77ae5c965219b3f74776e1921f7460b3859c898f38b1cf"
    Urls = @(
        "https://download.qgis.org/downloads/QGIS-OSGeo4W-4.2.3-2.msi",
        "https://qgis.org/downloads/QGIS-OSGeo4W-4.2.3-2.msi",
        "https://download.osgeo.org/qgis/windows/QGIS-OSGeo4W-4.2.3-2.msi"
    )
}
# Where each archive of scripts\engine-tools.txt comes from (the file itself carries the sha256).
$ToolUrls = @{
    "WhiteboxTools_win_amd64.zip"      = "https://www.whiteboxgeo.com/WBT_Windows/WhiteboxTools_win_amd64.zip"
    "libredwg-0.15-win64.zip"          = "https://github.com/LibreDWG/libredwg/releases/download/0.15/libredwg-0.15-win64.zip"
    "restic_0.20.0_windows_amd64.zip"  = "https://github.com/restic/restic/releases/download/v0.20.0/restic_0.20.0_windows_amd64.zip"
    "RTKLIB_EX_2.5.1.zip"              = "https://github.com/rtklibexplorer/RTKLIB/releases/download/v2.5.1/RTKLIB_EX_2.5.1.zip"
}
# Shapely wheel that scripts\patch_engine.py installs into the engine (it silently skips it if the file is missing)
$Wheel = @{
    Name = "shapely-2.2.0-cp312-cp312-win_amd64.whl"
    Sha  = "90895df6542ae039fc6557dec6194e3509e883fbd6f5788e3c3e7a38fe46b257"
    Urls = @("https://files.pythonhosted.org/packages/f6/26/ba9192f0a72c830aa8cc1c61e207ada57cc54b7de81668b1836f575ee717/shapely-2.2.0-cp312-cp312-win_amd64.whl")
}
# Inno Setup 6.7.3 (the release the installers so far were built with)
$Inno = @{
    Name = "innosetup-6.7.3.exe"
    Sha  = "9c73c3bae7ed48d44112a0f48e66742c00090bdb5bef71d9d3c056c66e97b732"
    Urls = @("https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/innosetup-6.7.3.exe")
}

# ---- helpers ----------------------------------------------------------------------------------------------------
function Get-Sha([string]$path) { (Get-FileHash -Algorithm SHA256 -Path $path).Hash.ToLower() }

function Get-Verified([string]$dir, [string]$name, [string]$sha, [string[]]$urls) {
    $sha = $sha.ToLower()
    $dest = Join-Path $dir $name
    New-Item -ItemType Directory -Force $dir | Out-Null
    if (Test-Path $dest) {
        if ((Get-Sha $dest) -eq $sha) { Write-Host "ok (already here, sha256 verified): $name"; return $dest }
        Write-Warning "$name is here but its sha256 differs; downloading it again"
    }
    $part = "$dest.part"
    foreach ($url in $urls) {
        Write-Host "downloading $name from $url"
        if (Test-Path $part) { Remove-Item $part -Force }
        & curl.exe -fsSL --retry 5 --retry-delay 10 --connect-timeout 30 -o $part $url
        if ($LASTEXITCODE -ne 0) { Write-Warning "download failed ($LASTEXITCODE): $url"; continue }
        $got = Get-Sha $part
        if ($got -eq $sha) {
            Move-Item $part $dest -Force
            Write-Host ("ok (downloaded, sha256 verified): {0} ({1:N1} MB)" -f $name, ((Get-Item $dest).Length / 1MB))
            return $dest
        }
        Write-Warning "sha256 mismatch for $url`n  got      $got`n  expected $sha"
        Remove-Item $part -Force
    }
    throw "could not get a verified copy of $name"
}

# ---- 1. the QGIS engine ---------------------------------------------------------------------------------------
if (-not $SkipMsi) {
    Get-Verified (Join-Path $Root "_downloads") $Msi.Name $Msi.Sha $Msi.Urls | Out-Null
}

# ---- 2. command-line tools (engine-tools.txt: name | archive | sha256 | files) -----------------------------
$toolsDir = Join-Path $Root "_downloads\tools"
Get-Content (Join-Path $PSScriptRoot "engine-tools.txt") | Where-Object { $_.Trim() -and -not $_.TrimStart().StartsWith("#") } | ForEach-Object {
    $f = $_.Split("|") | ForEach-Object { $_.Trim() }
    $archive = $f[1]; $sha = $f[2]
    if (-not $ToolUrls.ContainsKey($archive)) { throw "engine-tools.txt lists $archive but fetch_build_inputs.ps1 has no download URL for it" }
    Get-Verified $toolsDir $archive $sha @($ToolUrls[$archive]) | Out-Null
}

# ---- 2b. newer engine packages (engine-packages.txt: name | version | sha256 | folder on the OSGeo4W server) ------
Get-Content (Join-Path $PSScriptRoot "engine-packages.txt") | Where-Object { $_.Trim() -and -not $_.TrimStart().StartsWith("#") } | ForEach-Object {
    $f = $_.Split("|") | ForEach-Object { $_.Trim() }
    $archive = "$($f[0])-$($f[1]).tar.bz2"
    Get-Verified (Join-Path $Root "_downloads\osgeo4w") $archive $f[2] @("https://download.osgeo.org/osgeo4w/v2/x86_64/release/$($f[3])/$archive") | Out-Null
}

# ---- 3. Shapely wheel -----------------------------------------------------------------------------------------
Get-Verified (Join-Path $Root "_vendor\wheels") $Wheel.Name $Wheel.Sha $Wheel.Urls | Out-Null

# ---- 4. Inno Setup ----------------------------------------------------------------------------------------------
if (-not $SkipInno) {
    $innoHome = Join-Path $Root "_tools\InnoSetup"
    if (Test-Path (Join-Path $innoHome "ISCC.exe")) {
        Write-Host "ok (already installed): $innoHome\ISCC.exe"
    } else {
        $setup = Get-Verified (Join-Path $Root "_tools") $Inno.Name $Inno.Sha $Inno.Urls
        Write-Host "installing Inno Setup into $innoHome"
        $p = Start-Process $setup -Wait -PassThru -ArgumentList "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/NOICONS", "/DIR=`"$innoHome`""
        if ($p.ExitCode -ne 0 -or -not (Test-Path (Join-Path $innoHome "ISCC.exe"))) { throw "Inno Setup install failed ($($p.ExitCode))" }
        Write-Host "ok (installed): $innoHome\ISCC.exe"
    }
}
Write-Host "build inputs are ready"
