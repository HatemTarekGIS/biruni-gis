<#
.SYNOPSIS
  Builds Biruni GIS.

.DESCRIPTION
  -Dev      : compile the launcher into build\ and point it at the working tree
              (engine\ + app\) for development runs. Fast.
  (default) : full release - fresh engine from the QGIS MSI (minus components we
              may not redistribute), app payload, launcher, then the Inno Setup
              installer in dist\.

  -StageOnly : make the release stage (<OutDir>\stage) and stop before Inno Setup, to try a new engine.
              -OutDir and -Downloads put the stage and take the inputs elsewhere than the repository.

  -CrashHandlerOnly <exe> : build only the crash reporter to that path and stop (used by
              tests\test_crashhandler.py; touches nothing in engine\).

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -Dev
  powershell -ExecutionPolicy Bypass -File scripts\build.ps1
#>
param(
    [switch]$Dev,
    [switch]$StageOnly,
    [string]$OutDir = "",
    [string]$Downloads = "",
    [string]$Msi = "",
    [string]$Iscc = "",
    [string]$CrashHandlerOnly = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$App = Join-Path $Root "app"
if (-not $Downloads) { $Downloads = Join-Path $Root "_downloads" }
$Icon = Join-Path $App "plugins\biruni\resources\branding\biruni.ico"

# ---- version (single source: app\plugins\biruni\version.py) ----------------
$verLine = Select-String -Path (Join-Path $App "plugins\biruni\version.py") -Pattern '^VERSION\s*=\s*"([^"]+)"'
$Version = $verLine.Matches[0].Groups[1].Value
Write-Host "Biruni GIS $Version"

$FrameworkDir = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319"

# the version-info source shared by the launcher and the crash reporter (same product name and version)
function New-VersionInfo([string]$Description) {
    $parts = $Version.Split(".") + @("0", "0", "0")
    $v4 = ($parts[0..3] -join ".")
    $info = @"
[assembly: System.Reflection.AssemblyTitle("Biruni GIS")]
[assembly: System.Reflection.AssemblyProduct("Biruni GIS")]
[assembly: System.Reflection.AssemblyDescription("$Description")]
[assembly: System.Reflection.AssemblyCompany("Biruni GIS contributors")]
[assembly: System.Reflection.AssemblyCopyright("GNU GPL v2 or later")]
[assembly: System.Reflection.AssemblyVersion("$v4")]
[assembly: System.Reflection.AssemblyFileVersion("$v4")]
[assembly: System.Reflection.AssemblyInformationalVersion("$Version")]
"@
    $tmp = Join-Path $env:TEMP ("biruni-versioninfo-" + [guid]::NewGuid().ToString("N") + ".cs")
    [System.IO.File]::WriteAllText($tmp, $info)
    return $tmp
}

function Build-Launcher([string]$OutExe, [switch]$DevBuild) {
    $fw = $FrameworkDir
    $tmp = New-VersionInfo "Biruni GIS - free and open-source desktop GIS"
    New-Item -ItemType Directory -Force (Split-Path $OutExe) | Out-Null
    # only the development launcher (-Dev) reads biruni-dev.ini and keeps the developer environment variables
    $define = @(); if ($DevBuild) { $define = @("/define:DEBUG") }
    & "$fw\csc.exe" /nologo /target:winexe /optimize+ @define "/out:$OutExe" "/win32icon:$Icon" `
        "/win32manifest:$Root\launcher\app.manifest" "/r:$fw\System.Windows.Forms.dll" "/r:$fw\System.Drawing.dll" `
        "$Root\launcher\Launcher.cs" $tmp
    $code = $LASTEXITCODE
    Remove-Item $tmp -ErrorAction SilentlyContinue
    if ($code -ne 0) { throw "launcher compilation failed" }
}

# Biruni's own crash reporter (crashhandler\*.cs). QGIS runs <prefix>\qgiscrashhandler.exe when the program dies
# from a native error; the name and place are fixed in qgis_app.dll, so ours takes its place there. It has no
# network code (the original asks Microsoft's and OSGeo's symbol servers). x64, like the engine.
function Build-CrashHandler([string]$OutExe) {
    $fw = $FrameworkDir
    $src = Join-Path $Root "crashhandler"
    $logo = Join-Path $App "plugins\biruni\resources\branding\logo-256.png"
    foreach ($f in @($Icon, $logo, "$src\CrashHandler.cs", "$src\CrashForm.cs", "$src\Native.cs", "$src\app.manifest")) {
        if (-not (Test-Path $f)) { throw "crash reporter input not found: $f" }
    }
    $tmp = New-VersionInfo "Biruni GIS crash reporter"
    New-Item -ItemType Directory -Force (Split-Path $OutExe) | Out-Null
    & "$fw\csc.exe" /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/out:$OutExe" "/win32icon:$Icon" `
        "/win32manifest:$src\app.manifest" "/resource:$logo,Biruni.logo.png" `
        "/r:$fw\System.Windows.Forms.dll" "/r:$fw\System.Drawing.dll" `
        "$src\CrashHandler.cs" "$src\CrashForm.cs" "$src\Native.cs" $tmp
    $code = $LASTEXITCODE
    Remove-Item $tmp -ErrorAction SilentlyContinue
    if ($code -ne 0) { throw "crash reporter compilation failed" }
}

# the reporter goes over the engine's own qgiscrashhandler.exe, which must be there (the engine is what names it)
function Install-CrashHandler($engine) {
    $target = Join-Path $engine "apps\qgis\qgiscrashhandler.exe"
    if (-not (Test-Path $target)) { throw "the engine has no apps\qgis\qgiscrashhandler.exe to replace: $target" }
    Build-CrashHandler $target
}

function Repair-Translations($engine) {
    # QGIS translations have %1 placeholders written as "1%" or "% 1" (179 in Arabic, 2215 in Tamil, a few dozen
    # in most others): repair them in every language (safe to repeat)
    $qm = Get-ChildItem (Join-Path $engine "apps\qgis\i18n") -Filter "qgis_*.qm" -ErrorAction SilentlyContinue
    if (-not $qm) { return }
    python -I (Join-Path $PSScriptRoot "fix_qm.py") @($qm.FullName)
    if ($LASTEXITCODE -ne 0) { throw "fix_qm.py failed" }
}

function Patch-Engine($engine) {
    # lighter start: geopandas/pandas load only when QgsVectorLayer.as_geopandas() is called (safe to repeat)
    python -I (Join-Path $PSScriptRoot "patch_engine.py") $engine
    if ($LASTEXITCODE -ne 0) { throw "patch_engine.py failed" }
}

function Add-Tools($engine) {
    # the command-line tools of engine-tools.txt (WhiteboxTools core, LibreDWG) into engine\tools (safe to repeat)
    python -I (Join-Path $PSScriptRoot "add_tools.py") $engine (Join-Path $Downloads "tools")
    if ($LASTEXITCODE -ne 0) { throw "add_tools.py failed" }
}

function Trim-Engine($engine) {
    # debug files, test suites, developer files, the GRASS manual and languages Biruni does not offer (release only)
    python -I (Join-Path $PSScriptRoot "trim_engine.py") $engine
    if ($LASTEXITCODE -ne 0) { throw "trim_engine.py failed" }
}

if ($CrashHandlerOnly) {
    Build-CrashHandler $CrashHandlerOnly
    Write-Host "crash reporter: $CrashHandlerOnly"
    return
}

if ($Dev) {
    $exe = Join-Path $Root "build\Biruni GIS.exe"
    Repair-Translations (Join-Path $Root "engine")
    Patch-Engine (Join-Path $Root "engine")
    Add-Tools (Join-Path $Root "engine")
    Build-Launcher $exe -DevBuild
    Install-CrashHandler (Join-Path $Root "engine")
    "engine=$Root\engine`r`napp=$App" | Set-Content -Encoding ascii (Join-Path $Root "build\biruni-dev.ini")
    Write-Host "dev launcher: $exe"
    return
}

# ---- release ----------------------------------------------------------------
$Dist = if ($OutDir) { $OutDir } else { Join-Path $Root "dist" }
$Stage = Join-Path $Dist "stage"
if (-not $Msi) {
    $Msi = Get-ChildItem $Downloads -Filter "QGIS-OSGeo4W-*.msi" |
        Sort-Object Name | Select-Object -Last 1 -ExpandProperty FullName
}
if (-not $Msi -or -not (Test-Path $Msi)) { throw "QGIS MSI not found (use -Msi)" }
if (-not $Iscc) { $Iscc = Join-Path $Root "_tools\InnoSetup\ISCC.exe" }
if (-not $StageOnly -and -not (Test-Path $Iscc)) { throw "Inno Setup compiler not found: $Iscc" }

if (Test-Path $Stage) { Remove-Item $Stage -Recurse -Force }
New-Item -ItemType Directory -Force $Stage | Out-Null

Write-Host "1/5 extracting engine from $(Split-Path -Leaf $Msi)"
$msiOut = Join-Path $Dist "_msi"
if (Test-Path $msiOut) { Remove-Item $msiOut -Recurse -Force }
$p = Start-Process msiexec.exe -ArgumentList "/a", "`"$Msi`"", "/qn", "TARGETDIR=`"$msiOut`"" -Wait -PassThru
if ($p.ExitCode -ne 0) { throw "MSI extraction failed ($($p.ExitCode))" }
$engineSrc = Get-ChildItem $msiOut -Directory | Where-Object Name -like "QGIS*" | Select-Object -First 1
Move-Item $engineSrc.FullName (Join-Path $Stage "engine")
Remove-Item $msiOut -Recurse -Force

# packages with a security fix newer than the MSI (engine-packages.txt); before the exclusions and the trimming
python -I (Join-Path $PSScriptRoot "upgrade_engine.py") (Join-Path $Stage "engine") (Join-Path $Downloads "osgeo4w")
if ($LASTEXITCODE -ne 0) { throw "upgrade_engine.py failed" }

Write-Host "2/5 removing components that may not be redistributed"
Get-Content (Join-Path $PSScriptRoot "engine-exclude.txt") | Where-Object { $_ -and -not $_.StartsWith("#") } | ForEach-Object {
    $f = Join-Path $Stage ("engine\" + ($_ -replace "/", "\"))
    if (Test-Path $f) { Remove-Item $f -Force } else { Write-Warning "not found: $_" }
}
Remove-Item (Join-Path $Stage "engine\include") -Recurse -Force -ErrorAction SilentlyContinue
Repair-Translations (Join-Path $Stage "engine")
Patch-Engine (Join-Path $Stage "engine")
Add-Tools (Join-Path $Stage "engine")
Trim-Engine (Join-Path $Stage "engine")

Write-Host "3/5 copying the Biruni app payload"
robocopy $App (Join-Path $Stage "app") /E /XD __pycache__ /XF *.pyc /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE)" }
# the sea level grid also beside the engine's own: tools that run as separate programs look only there
Copy-Item (Join-Path $Stage "app\plugins\biruni\resources\proj\us_nga_egm96_15.tif") (Join-Path $Stage "engine\share\proj")
Copy-Item (Join-Path $Root "LICENSE") (Join-Path $Stage "LICENSE.txt")
Copy-Item (Join-Path $Root "NOTICE.txt") (Join-Path $Stage "NOTICE.txt")

Write-Host "4/5 building the launcher and the crash reporter"
Build-Launcher (Join-Path $Stage "Biruni GIS.exe")
Install-CrashHandler (Join-Path $Stage "engine")
if ($StageOnly) {
    Write-Host "stage: $Stage (no installer)"
    return
}

Write-Host "5/5 building the installer (this takes a while)"
& $Iscc /Q "/DAppVersion=$Version" "/DStageDir=$Stage" "/DOutDir=$Dist" (Join-Path $Root "installer\biruni.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC failed ($LASTEXITCODE)" }
$setup = Join-Path $Dist "Biruni-GIS-$Version-Setup.exe"

# ---- optional code signing --------------------------------------------------
# Set BIRUNI_SIGN_CMD to a command that signs one file passed as {file}, e.g.
#   signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a "{file}"
# (SignPath Foundation signs open-source releases in CI instead; see docs\RELEASING.md.)
if ($env:BIRUNI_SIGN_CMD) {
    Write-Host "signing the installer"
    $cmd = $env:BIRUNI_SIGN_CMD.Replace("{file}", $setup)
    cmd /c $cmd
    if ($LASTEXITCODE -ne 0) { throw "signing failed ($LASTEXITCODE)" }
}
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash
Set-Content -Encoding ascii -Path "$setup.sha256" -Value "$hash  $(Split-Path -Leaf $setup)"
Write-Host ("done: {0} ({1:N0} MB)  SHA256 {2}" -f $setup, ((Get-Item $setup).Length / 1MB), $hash)
