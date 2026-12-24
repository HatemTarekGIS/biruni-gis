r"""The crash report names Windows 11 as Windows 11 (the registry's ProductName still says 10).

The reporter is compiled to a temporary file and only its naming rule is called: nothing is run or installed.

Run:  engine\bin\python-qgis.bat tests\test_sweep_crash_name.py
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
POWERSHELL = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                          "powershell.exe")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
exe = os.path.join(tempfile.mkdtemp(), "handler.exe")

SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$fw = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$src = '{src}'
& "$fw\csc.exe" /nologo /target:winexe /platform:x64 /codepage:65001 "/out:{exe}" /r:System.Windows.Forms.dll `
    /r:System.Drawing.dll "$src\CrashHandler.cs" "$src\CrashForm.cs" "$src\Native.cs" | Out-Host
$asm = [Reflection.Assembly]::LoadFile('{exe}')
$m = $asm.GetTypes() | ForEach-Object {{ $_.GetMethod('ProductName', [Reflection.BindingFlags]'NonPublic,Public,Static') }} |
    Where-Object {{ $_ }} | Select-Object -First 1
if (-not $m) {{ throw 'no naming rule' }}
foreach ($case in @(@('Windows 10 Pro', '26300'), @('Windows 10 Pro', '19045'), @('Windows Server 2022', '20348'),
                    @('Windows 10 Home', ''))) {{
    'NAME ' + $m.Invoke($null, [object[]]$case)
}}
"""
out = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                      SCRIPT.format(src=os.path.join(ROOT, "crashhandler"), exe=exe)],
                     capture_output=True, text=True, timeout=180, creationflags=NOWIN)
names = [line[5:].strip() for line in out.stdout.splitlines() if line.startswith("NAME ")]
want = ["Windows 11 Pro", "Windows 10 Pro", "Windows Server 2022", "Windows 10 Home"]
ok = names == want
print(("PASS " if ok else "FAIL ") + f"product names by build: {names}")
if not ok:
    print(out.stdout[-2000:], out.stderr[-2000:])
print("ALL PASS" if ok else "1 FAILED")
sys.exit(0 if ok else 1)
