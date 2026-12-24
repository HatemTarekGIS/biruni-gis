param([string]$Out = "$PSScriptRoot\runall.txt", [string]$Only = "", [switch]$Live, [string]$Root = "", [string]$Engine = "")
# every test of <Root>\tests, off screen, one line per test: "name: exit=N", then the pass and fail count.
# (skipped: the load / outside-network / takeover / open-data tests, which need minutes or the internet)
# -Root tests another copy of the code (a git worktree) with -Engine, by default the engine of the main folder.
# The script ends with 1 when a test fails or nothing was run.
if (-not $Root) { $Root = Split-Path $PSScriptRoot -Parent }
$Root = (Resolve-Path $Root).Path
if (-not $Engine) {
    $Engine = Join-Path $Root "engine"
    if (-not (Test-Path "$Engine\bin\python-qgis.bat")) { $Engine = "D:\Biruni-GIS\engine" }
}
if (-not (Test-Path "$Engine\bin\python-qgis.bat")) { Write-Output "no engine at $Engine"; exit 1 }
$env:QT_QPA_PLATFORM = "offscreen"
$env:QT_QPA_FONTDIR = "C:\Windows\Fonts"   # the layout tests measure text: they need real fonts
# the live parts of other tests (e.g. some tests ask public servers, which can take
# longer than the 10-minute limit when they are busy) run only with -Live
if (-not $Live) { $env:BIRUNI_NO_LIVE = "1" } else { Remove-Item Env:BIRUNI_NO_LIVE -ErrorAction SilentlyContinue }
$skip = "test_team_load", "test_team_outside", "test_team_takeover", "test_opendata"
Set-Content -Path $Out -Value "" -Encoding utf8
$tests = @(Get-ChildItem "$Root\tests" -Filter "test_*.py" | Where-Object { $skip -notcontains $_.BaseName } | Sort-Object Name)
if ($Only) { $tests = @($tests | Where-Object { $_.BaseName -match $Only }) }
$passed = 0
$failed = 0
foreach ($t in $tests) {
    $log = Join-Path $env:TEMP ("biruni_" + $t.BaseName + ".log")
    $p = Start-Process -FilePath "$Engine\bin\python-qgis.bat" -ArgumentList "`"$($t.FullName)`"" -WorkingDirectory $Root `
        -NoNewWindow -PassThru -RedirectStandardOutput $log -RedirectStandardError "$log.err"
    $null = $p.Handle   # without this the exit code of a finished process is lost
    if (-not $p.WaitForExit(600000)) { try { taskkill /PID $p.Id /T /F | Out-Null } catch {}; $code = "timeout" }
    else { $p.WaitForExit(); $code = $p.ExitCode }
    $tail = ""
    if (Test-Path $log) { $tail = (Get-Content $log -Tail 4) -join " " }
    if ($code -ne 0 -and $tail -match "ALL PASS") { $code = "0 (passed; the process ended with $code while closing)" }
    if ("$code" -match "^0( |$)") { $passed++ } else { $failed++ }
    $fails = @(Select-String -Path $log -Pattern "^FAIL " -ErrorAction SilentlyContinue | Select-Object -First 5 | ForEach-Object { $_.Line })
    Add-Content -Path $Out -Value ("{0}: exit={1}" -f $t.BaseName, $code) -Encoding utf8
    foreach ($f in $fails) { Add-Content -Path $Out -Value ("    " + $f) -Encoding utf8 }
}
$summary = "passed: $passed  failed: $failed  (of $($tests.Count))"
Add-Content -Path $Out -Value $summary -Encoding utf8
Add-Content -Path $Out -Value "DONE" -Encoding utf8
Write-Output $summary
if ($failed -gt 0 -or $tests.Count -eq 0) { exit 1 }
exit 0
