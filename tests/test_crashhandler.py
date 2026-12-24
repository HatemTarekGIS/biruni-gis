"""Biruni's own crash reporter (crashhandler\\*.cs, built as engine\\apps\\qgis\\qgiscrashhandler.exe).

Nothing here ever shows a window: every run of the handler has BIRUNI_CRASH_TEST=<dir> (the window is off screen,
never activated, not on the taskbar) and is built into a COPY location (scratch\\build). The real-crash test swaps
the engine's handler for ours for a few seconds and ALWAYS puts the original back (try/finally, hash checked).

1. standalone fake arguments: real leftover info files, missing / empty / 3-line / BOM+LF files, a live process
   that is not qgis-bin (must stay alive), project / launcher / profile / language / recovery resolution,
   old reports are pruned, the user name is removed, no network code in the sources;
2. a real native crash of qgis-bin.exe (on a hidden desktop), reported by the handler;
3. dialog-ar.png and dialog-en.png in the scratch folder.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCR = r"D:\Claude Code - Online\biruni\_scratch\crashwin"
BUILD = os.path.join(SCR, "build")
EXE = os.path.join(BUILD, "qgiscrashhandler.exe")
ENG = os.path.join(ROOT, "engine")
ENG_HANDLER = os.path.join(ENG, "apps", "qgis", "qgiscrashhandler.exe")
BAK_SUFFIX = ".qgis-orig"
SYM = os.path.join(ENG, "apps", "qgis", "sym")
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
sys.path.insert(0, os.path.join(ROOT, "scripts", "dev"))
from hidden_app import HiddenApp, on_screen  # noqa: E402
POWERSHELL = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")

failures = []


def check(cond, msg):
    print(f"  [{'PASS' if cond else 'FAIL'}] {msg}", flush=True)
    if not cond:
        failures.append(msg)


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_listing(path):
    out = []
    for base, dirs, files in os.walk(path):
        for n in dirs + files:
            full = os.path.join(base, n)
            out.append((os.path.relpath(full, path), os.path.getsize(full) if os.path.isfile(full) else -1))
    return sorted(out)


def read(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read()


def pid_alive(pid):
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                       creationflags=NOWIN)
    return f'"{pid}"' in r.stdout


def kill_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)


def dead_pid():
    p = subprocess.Popen(["cmd", "/c", "exit", "0"], creationflags=NOWIN)
    p.wait()
    return p.pid


def build_exe():
    os.makedirs(BUILD, exist_ok=True)
    if os.path.exists(EXE):
        os.remove(EXE)
    r = subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                        os.path.join(ROOT, "scripts", "build.ps1"), "-CrashHandlerOnly", EXE],
                       capture_output=True, text=True, creationflags=NOWIN)
    print(r.stdout.strip()[-300:])
    if r.returncode != 0 or not os.path.exists(EXE):
        print(r.stderr[-800:])
        return False
    return True


def handler_env(out, extra=None, drop=()):
    env = os.environ.copy()
    for k in ("BIRUNI_LAUNCHER", "BIRUNI_PROFILES_PATH", "BIRUNI_CRASH_LANG", "BIRUNI_CRASH_TEST") + tuple(drop):
        env.pop(k, None)
    env["BIRUNI_CRASH_TEST"] = out
    env["BIRUNI_NO_UPDATES"] = "1"
    env["APPDATA"] = os.path.join(SCR, "appdata")
    env["BIRUNI_CRASH_TEST_ROOT"] = SCR   # the handler may only write into profiles under the scratch folder
    env.update(extra or {})
    return env


def run_handler(info_arg, out, extra=None, args=None):
    """Run our exe with fake arguments; returns (exit code, result.json as a dict, report text)."""
    shutil.rmtree(out, ignore_errors=True)
    cmd = [EXE] + ([info_arg] if info_arg is not None else [])
    r = subprocess.run(cmd, env=handler_env(out, extra), capture_output=True, timeout=90, creationflags=NOWIN)
    res, rep = {}, ""
    try:
        res = json.loads(read(os.path.join(out, "result.json")))
    except (OSError, ValueError):
        pass
    try:
        rep = read(os.path.join(out, "report.txt"))
    except OSError:
        pass
    return r.returncode, res, rep


def write_info(path, lines, bom=False, eol="\r\n"):
    data = eol.join(lines) + eol
    with open(path, "wb") as f:
        if bom:
            f.write(b"\xef\xbb\xbf")
        f.write(data.encode("utf-8"))


def info_lines(pid, reload="", fault="", tid=1234, ptr="0x0000000000000000", versions=("QGIS Version: test",)):
    return [str(pid), str(tid), ptr, "C:/x/pdb;http://msdl.microsoft.com/download/symbols", fault, reload] + list(versions)


def set_ini(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\r\n") as f:
        f.write(text)


# ---------------------------------------------------------------------------------------------------------------------
def test_static():
    print("static checks", flush=True)
    src = os.path.join(ROOT, "crashhandler")
    bad = []
    for n in sorted(os.listdir(src)):
        if n.endswith(".cs"):
            text = read(os.path.join(src, n))
            for word in ("System.Net", "http", "WebClient", "HttpClient", "Socket"):
                if word.lower() in text.lower():
                    bad.append(f"{n}: {word}")
    check(not bad, f"no network code or web addresses in crashhandler\\*.cs ({bad})")
    r = subprocess.run([POWERSHELL, "-NoProfile", "-Command",
                        f"(Get-Item -LiteralPath '{EXE}').VersionInfo.ProductName"],
                       capture_output=True, text=True, creationflags=NOWIN)
    check(r.stdout.strip() == "Biruni GIS", f"ProductName is Biruni GIS ({r.stdout.strip()!r})")
    r = subprocess.run([POWERSHELL, "-NoProfile", "-Command",
                        f"(Get-Item -LiteralPath '{EXE}').VersionInfo.Comments"],
                       capture_output=True, text=True, creationflags=NOWIN)
    check("crash reporter" in r.stdout, f"the description (Comments) says crash reporter ({r.stdout.strip()!r})")
    # the CI step and the release build must keep the same promises
    wf = read(os.path.join(ROOT, ".github", "workflows", "build-installer.yml"))
    check("qgiscrashhandler.exe" in wf and "ProductName" in wf, "the CI check looks at the staged crash reporter")
    bp = read(os.path.join(ROOT, "scripts", "build.ps1"))
    check("Install-CrashHandler (Join-Path $Stage" in bp and "CrashHandlerOnly" in bp,
          "build.ps1 builds it into the release stage and has -CrashHandlerOnly")


def test_standalone():
    print("standalone, fake arguments", flush=True)
    work = os.path.join(SCR, "fx")
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    outs = os.path.join(work, "out")
    dead = dead_pid()

    # no argument: exit 1, nothing shown
    r = subprocess.run([EXE], env=handler_env(os.path.join(outs, "noarg")), capture_output=True, timeout=30,
                       creationflags=NOWIN)
    check(r.returncode == 1, f"no argument: exit code 1 ({r.returncode})")

    # real leftover info files (their processes are long gone)
    tmpdir = tempfile.gettempdir()
    reals = sorted(n for n in os.listdir(tmpdir) if n.startswith("qgis-crash-info-"))[:3]
    if not reals:
        print("  (no leftover %TEMP%\\qgis-crash-info-* files here: that fixture is skipped)")
    for n in reals:
        copy = os.path.join(work, "real-" + n)
        shutil.copy2(os.path.join(tmpdir, n), copy)
        rc, res, rep = run_handler(copy, os.path.join(outs, "real-" + n), {"BIRUNI_CRASH_LANG": "en"})
        o = os.path.join(outs, "real-" + n)
        check(rc == 0 and res.get("error") == "" and not res.get("acting") and "Biruni GIS crash report" in rep
              and os.path.exists(os.path.join(o, "dialog.png")),
              f"real info file {n}: dialog and report without touching anything (acting={res.get('acting')}, "
              f"{res.get('acting_note')})")
        check(res.get("info_lines_version", 0) >= 4 and "QGIS Version" in rep,
              f"real info file {n}: the version lines are in the report")
        check(os.path.exists(copy), f"real info file {n}: the copy outside %TEMP% is left alone")

    # broken or odd files: the dialog still comes
    odd = {
        "missing": None,
        "empty": b"",
        "three": b"1234\r\n99\r\n0x0000000000001000\r\n",
        "bom-lf": None,
    }
    for name, data in odd.items():
        p = os.path.join(work, name + ".info")
        if name == "missing":
            p = os.path.join(work, "does-not-exist.info")
        elif name == "bom-lf":
            write_info(p, info_lines(dead), bom=True, eol="\n")
        else:
            with open(p, "wb") as f:
                f.write(data)
        o = os.path.join(outs, name)
        rc, res, rep = run_handler(p, o, {"BIRUNI_CRASH_LANG": "en"})
        check(rc == 0 and res.get("error") == "" and "Biruni GIS crash report" in rep
              and os.path.exists(os.path.join(o, "dialog.png")), f"{name} file: report and dialog are made")
        if name == "bom-lf":
            check(res.get("pid") == dead and res.get("info_lines_version") == 1,
                  f"bom-lf file: pid and version line are read ({res.get('pid')}, {res.get('info_lines_version')})")

    # a live process that is not qgis-bin: never suspended, dumped or ended
    victim = subprocess.Popen(["ping", "-n", "40", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=NOWIN)
    try:
        p = os.path.join(work, "live.info")
        write_info(p, info_lines(victim.pid, ptr="0x0000000000001000"))
        o = os.path.join(outs, "live")
        rc, res, rep = run_handler(p, o, {"BIRUNI_CRASH_LANG": "en"})
        time.sleep(0.5)
        check(rc == 0 and victim.poll() is None and pid_alive(victim.pid),
              "a live process that is not qgis-bin is still alive afterwards")
        check(res.get("acting") is False and "not this engine" in res.get("acting_note", ""),
              f"it was not acted on ({res.get('acting_note')!r})")
        check(not res.get("dump_path"), "no dump was made of it")
    finally:
        kill_tree(victim.pid)

    # --- resolution: project, launcher, profile, language, recovery -------------------------------------------------
    prof = os.path.join(work, "prof")
    proj_dir = os.path.join(work, "my projects")
    os.makedirs(proj_dir)
    proj = os.path.join(proj_dir, "Wadi Survey.qgz")
    with open(proj, "wb") as f:
        f.write(b"x")
    old = time.time() - 600
    os.utime(proj, (old, old))
    gini = os.path.join(work, "global.ini")
    set_ini(gini, "[locale]\noverrideFlag=true\nuserLocale=en_US\n")
    crash_dir = os.path.join(prof, "profiles", "default", "biruni", "crash")
    os.makedirs(os.path.join(prof, "profiles", "default"))

    def reload_line(extra="", project=proj, prof_path=prof, global_ini=gini):
        return (rf'{ENG}\bin\qgis-bin.exe --profiles-path {prof_path} --globalsettingsfile {global_ini} '
                rf'--nologo --noversioncheck{extra}' + (f' "{project}"' if project else ""))

    info = os.path.join(work, "full.info")
    write_info(info, info_lines(dead, reload_line()), bom=True)
    launcher = sys.executable
    rc, res, rep = run_handler(info, os.path.join(outs, "full-en"), {"BIRUNI_LAUNCHER": launcher})
    check(res.get("project") == proj, f"project path is taken from the reload line ({res.get('project')})")
    check(res.get("profiles_path") == prof and res.get("profile") == "default",
          f"profiles path and profile ({res.get('profiles_path')}, {res.get('profile')})")
    check(os.path.normcase(res.get("crash_dir", "")) == os.path.normcase(crash_dir),
          f"reports go to <profile>\\biruni\\crash ({res.get('crash_dir')})")
    check(res.get("language") == "en", f"language from the global file: en ({res.get('language')})")
    check(res.get("restart_visible") is True and res.get("restart_file") == launcher,
          f"launcher from BIRUNI_LAUNCHER ({res.get('restart_file')})")
    check(res.get("restart_args") == f'"{proj}"', f"restart reopens the project ({res.get('restart_args')})")
    check(res.get("restart_env_has_no_updates") is False, "BIRUNI_NO_UPDATES is not passed to the new Biruni")
    check(not res.get("recovery_definite"), "no recovery copy: the conditional wording")
    shutil.copy2(os.path.join(outs, "full-en", "dialog.png"), os.path.join(SCR, "dialog-en-conditional.png"))

    rc, res, rep = run_handler(info, os.path.join(outs, "nolauncher"))
    check(res.get("restart_visible") is False and res.get("restart_file") == "",
          "no launcher: the restart button is hidden")

    # --profile and profiles.ini
    os.makedirs(os.path.join(prof, "profiles", "work"))
    info2 = os.path.join(work, "profile.info")
    write_info(info2, info_lines(dead, reload_line(" --profile work")))
    rc, res, rep = run_handler(info2, os.path.join(outs, "profile-arg"))
    check(res.get("profile") == "work", f"--profile is honoured ({res.get('profile')})")
    set_ini(os.path.join(prof, "profiles", "profiles.ini"), "[core]\ndefaultProfile=work\n")
    rc, res, rep = run_handler(info, os.path.join(outs, "profile-ini"))
    check(res.get("profile") == "work", f"defaultProfile of profiles.ini ({res.get('profile')})")
    os.remove(os.path.join(prof, "profiles", "profiles.ini"))

    # language
    set_ini(os.path.join(prof, "profiles", "default", "QGIS", "QGIS4.ini"),
            "[locale]\noverrideFlag=true\nuserLocale=ar_EG\n")
    rc, res, rep = run_handler(info, os.path.join(outs, "lang-user-ar"))
    check(res.get("language") == "ar" and res.get("rtl") is True, f"user setting ar_EG: Arabic ({res.get('language')})")
    set_ini(os.path.join(prof, "profiles", "default", "QGIS", "QGIS4.ini"),
            "[locale]\noverrideFlag=true\nuserLocale=en_US\n")
    set_ini(gini, "[locale]\noverrideFlag=true\nuserLocale=ar\n")
    rc, res, rep = run_handler(info, os.path.join(outs, "lang-user-en"))
    check(res.get("language") == "en", f"the user setting wins over the global file ({res.get('language')})")
    os.remove(os.path.join(prof, "profiles", "default", "QGIS", "QGIS4.ini"))
    rc, res, rep = run_handler(info, os.path.join(outs, "lang-global-ar"))
    check(res.get("language") == "ar", f"global file: ar ({res.get('language')})")
    rc, res, rep = run_handler(info, os.path.join(outs, "lang-forced"), {"BIRUNI_CRASH_LANG": "en"})
    check(res.get("language") == "en", f"BIRUNI_CRASH_LANG forces the language ({res.get('language')})")
    set_ini(gini, "[locale]\noverrideFlag=true\nuserLocale=en_US\n")

    # recovery copy newer than the project by more than 2 s
    rec = os.path.join(proj_dir, "Wadi Survey.autosave.qgz")
    with open(rec, "wb") as f:
        f.write(b"y")
    os.utime(rec, (old + 1, old + 1))
    rc, res, rep = run_handler(info, os.path.join(outs, "rec-close"))
    check(not res.get("recovery_definite"), "a copy only 1 s newer than the project does not count")
    os.utime(rec, (old + 60, old + 60))
    rc, res, rep = run_handler(info, os.path.join(outs, "rec-newer"))
    check(res.get("recovery_definite") is True and len(res.get("recovery_time", "")) == 5,
          f"a copy 60 s newer counts ({res.get('recovery_time')})")
    os.remove(rec)
    tmpmap = os.path.join(SCR, "appdata", "Biruni GIS", "autosave")
    os.makedirs(tmpmap, exist_ok=True)
    with open(os.path.join(tmpmap, "temporary.0123456789ab.autosave.qgz"), "wb") as f:
        f.write(b"z")
    rc, res, rep = run_handler(info, os.path.join(outs, "rec-temp"))
    check(res.get("recovery_definite") is True, "a temporary map's copy counts")
    os.remove(os.path.join(tmpmap, "temporary.0123456789ab.autosave.qgz"))

    # two windows, one crashes: only its own temporary copy is promised, not the one of the window still open
    runs = os.path.join(tmpmap, "instances")
    os.makedirs(runs, exist_ok=True)
    open(os.path.join(runs, "aaaaaaaaaaaa1111.alive"), "wb").close()                # a window opened before
    time.sleep(1.2)
    crashed = subprocess.Popen(["ping", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL, creationflags=NOWIN)
    time.sleep(1.2)
    open(os.path.join(runs, "bbbbbbbbbbbb2222.alive"), "wb").close()                # the run that crashed
    time.sleep(1.2)
    open(os.path.join(runs, "cccccccccccc3333.alive"), "wb").close()                # a window opened after
    for other in ("aaaaaaaaaaaa", "cccccccccccc"):
        with open(os.path.join(tmpmap, f"temporary.{other}.autosave.qgz"), "wb") as f:
            f.write(b"z")
    info2 = os.path.join(outs, "two-windows.txt")
    write_info(info2, info_lines(crashed.pid))
    rc, res, rep = run_handler(info2, os.path.join(outs, "rec-other"))
    check(not res.get("recovery_definite"), "the copy of another open window is not promised")
    with open(os.path.join(tmpmap, "temporary.bbbbbbbbbbbb.autosave.qgz"), "wb") as f:
        f.write(b"z")
    write_info(info2, info_lines(crashed.pid))
    rc, res, rep = run_handler(info2, os.path.join(outs, "rec-own"))
    check(res.get("recovery_definite") is True, "the copy of the window that crashed counts")
    kill_tree(crashed.pid)
    for name in os.listdir(tmpmap):
        if name.endswith(".qgz"):
            os.remove(os.path.join(tmpmap, name))
    shutil.rmtree(runs)

    # session log: python stack, redaction; old reports pruned
    os.makedirs(crash_dir, exist_ok=True)
    for i in range(7):
        for ext in (".txt", ".dmp"):
            with open(os.path.join(crash_dir, f"handler-2020010{i}-000000{ext}"), "w") as f:
                f.write("old")
    with open(os.path.join(crash_dir, "session.log"), "w", encoding="utf-8") as f:
        f.write("Biruni GIS 9.9.9 - test session\n12:00:00 opened C:\\Users\\Zed\\Documents\\wadi.qgz\n"
                "Windows fatal exception: access violation\n\nCurrent thread 0x000011a4 (most recent call first):\n"
                '  File "C:\\Users\\Zed\\Documents\\plugin.py", line 7 in do_the_thing\n'
                f"12:00:01 GET https://x.example/p?token=SECRETVALUE1&k={'A1b2C3d4' * 5}abc&lang=ar sig=ZZZSIGZZZ\n"
                f"12:00:02 user {os.environ.get('USERNAME', 'nobody')} logged in\n")
    set_ini(gini, "[locale]\noverrideFlag=true\nuserLocale=en_US\n")
    rc, res, rep = run_handler(info, os.path.join(outs, "session"))
    check("Biruni: Biruni GIS 9.9.9" in rep, "the Biruni version comes from the first line of session.log")
    check("do_the_thing" in rep and "Windows fatal exception" in rep, "the Python stack is in the report")
    check("Zed" not in rep and "%USERPROFILE%" in rep, "the user name is replaced by %USERPROFILE%")
    check("SECRETVALUE1" not in rep and "ZZZSIGZZZ" not in rep and "token=***" in rep and "sig=***" in rep,
          "token=... and sig=... in an address are hidden")
    check("A1b2C3d4A1b2" not in rep and "k=***" in rep and "lang=ar" in rep, "k=<43 characters> is hidden, other parts stay")
    uname = os.environ.get("USERNAME", "")
    check(len(uname) < 3 or (uname.lower() not in rep.lower().replace("%userprofile%", "") and "<user>" in rep),
          "the Windows user name is replaced by <user>")
    left = sorted(n for n in os.listdir(crash_dir) if n.startswith("handler-") and n.endswith(".txt"))
    check(len(left) == 5 and any(n.startswith("handler-2026") for n in left),
          f"only the last 5 reports are kept ({len(left)}: newest kept)")
    check(res.get("report_path") and os.path.exists(res["report_path"]), "the report file is saved in the profile")
    check(os.path.dirname(res.get("report_path", "")) == crash_dir.replace("/", "\\"), "...next to session.log")

    # the two dialogs for a look: project + definite recovery + restart button
    with open(rec, "wb") as f:
        f.write(b"y")
    os.utime(rec, (old + 60, old + 60))
    for lang in ("ar", "en"):
        o = os.path.join(outs, "look-" + lang)
        rc, res, rep = run_handler(info, o, {"BIRUNI_LAUNCHER": launcher, "BIRUNI_CRASH_LANG": lang})
        for n in ("dialog", "dialog-details"):
            src = os.path.join(o, n + ".png")
            dst = os.path.join(SCR, n.replace("dialog", "dialog-" + lang) + ".png")
            if os.path.exists(src):
                shutil.copy2(src, dst)
        check(os.path.exists(os.path.join(SCR, f"dialog-{lang}.png")), f"dialog-{lang}.png saved in the scratch folder")
    os.remove(rec)


# ---------------------------------------------------------------------------------------------------------------------
STUB = '''import datetime as dt
import faulthandler
import os

from qgis.PyQt.QtCore import QTimer

CRASH = {crash!r}
os.makedirs(CRASH, exist_ok=True)
f = open(os.path.join(CRASH, "session.log"), "w", encoding="utf-8", buffering=1)
f.write("Biruni GIS 0.0.0 - crash test - started %s\\n" % dt.datetime.now())
faulthandler.enable(f, all_threads=True)


def biruni_crash_stub():
    f.write("the stub is about to crash\\n")
    faulthandler._read_null()


QTimer.singleShot(6000, biruni_crash_stub)
'''


def test_real_crash():
    print("real crash of qgis-bin.exe (hidden desktop)", flush=True)
    bak = ENG_HANDLER + BAK_SUFFIX
    if os.path.exists(bak):
        print(f"  SKIPPED: {bak} exists (a swap was left over); restore it by hand first")
        failures.append("real crash test skipped: leftover " + BAK_SUFFIX)
        return
    if not os.path.exists(ENG_HANDLER):
        print("  SKIPPED: the engine has no qgiscrashhandler.exe")
        failures.append("real crash test skipped: no engine handler")
        return
    h0, s0 = sha(ENG_HANDLER), os.path.getsize(ENG_HANDLER)
    print(f"  engine handler before: {s0} bytes, sha256 {h0}")
    work = os.path.join(SCR, "real")
    shutil.rmtree(work, ignore_errors=True)
    tmp = os.path.join(work, "tmp")
    out = os.path.join(work, "out")
    prof = os.path.join(work, "prof")
    for d in (tmp, out, prof):
        os.makedirs(d)
    crash_dir = os.path.join(prof, "profiles", "default", "biruni", "crash")
    stub = os.path.join(work, "stub.py")
    with open(stub, "w", encoding="utf-8") as f:
        f.write(STUB.format(crash=crash_dir))
    sym_before = tree_listing(SYM)

    env = os.environ.copy()
    for k in ("BIRUNI_LAUNCHER", "BIRUNI_HOME", "BIRUNI_PROFILES_PATH", "BIRUNI_CRASH_LANG", "QGIS_PLUGINPATH"):
        env.pop(k, None)
    env.update({"QT_QPA_PLATFORM": "offscreen", "QT_QPA_FONTDIR": r"C:\Windows\Fonts", "BIRUNI_CRASH_TEST": out,
                "BIRUNI_NO_UPDATES": "1", "BIRUNI_NO_LIVE": "1", "TEMP": tmp, "TMP": tmp, "BIRUNI_CRASH_LANG": "en",
                "APPDATA": os.path.join(work, "appdata"), "BIRUNI_CRASH_TEST_ROOT": SCR})
    cmd = [os.path.join(ENG, "bin", "qgis-bin.exe"), "--profiles-path", prof, "--globalsettingsfile",
           os.path.join(ROOT, "app", "config", "qgis_global_settings.ini"), "--nologo", "--noversioncheck",
           "--code", stub]
    proc = None
    swapped = False
    try:
        os.replace(ENG_HANDLER, bak)
        swapped = True
        shutil.copy2(EXE, ENG_HANDLER)
        t0 = time.time()
        proc = HiddenApp(cmd, env=env, cwd=work)
        shown, rc = [], None
        while rc is None and time.time() - t0 < 150:
            shown += on_screen(proc.pid)
            rc = proc.wait(0.1)
        check(not shown, f"no window reached the user's screen {shown[:2]}")
        print(f"  qgis-bin exit code {rc if rc is None else hex(rc & 0xFFFFFFFF)} after {time.time() - t0:.0f} s")
    finally:
        if proc is not None:
            time.sleep(3)  # close() ends the handler too: let it finish its own clean-up
            proc.close()
        if swapped:
            for attempt in range(20):
                try:
                    if os.path.exists(ENG_HANDLER):
                        os.remove(ENG_HANDLER)
                    os.replace(bak, ENG_HANDLER)
                    break
                except OSError:
                    time.sleep(0.5)
            ok = os.path.exists(ENG_HANDLER) and not os.path.exists(bak) and sha(ENG_HANDLER) == h0
            print(f"  engine handler after:  {os.path.getsize(ENG_HANDLER) if os.path.exists(ENG_HANDLER) else 'MISSING'}"
                  f" bytes, sha256 {sha(ENG_HANDLER) if os.path.exists(ENG_HANDLER) else '-'}")
            check(ok, "the engine's original qgiscrashhandler.exe is back (same size and sha256)")

    res = {}
    try:
        res = json.loads(read(os.path.join(out, "result.json")))
    except (OSError, ValueError):
        pass
    rep = ""
    try:
        rep = read(os.path.join(out, "report.txt"))
    except OSError:
        pass
    check(bool(res) and res.get("error") == "", f"the handler ran and reported no error ({res.get('error')!r})")
    check(res.get("acting") is True, f"it recognised qgis-bin.exe of this engine ({res.get('acting_note')!r})")
    check(res.get("exception_code") == "0xC0000005", f"exception code 0xC0000005 ({res.get('exception_code')})")
    check(bool(res.get("module")), f"a module name is in the report ({res.get('module')})")
    dump = res.get("dump_path", "")
    check(bool(dump) and os.path.exists(dump) and os.path.getsize(dump) > 0,
          f"the dump is on disk ({res.get('dump_size')} bytes, {dump})")
    check("biruni_crash_stub" in rep, "the Python stack names the stub function")
    check(res.get("target_gone") is True and rc is not None and (rc & 0xFFFFFFFF) == 0xC0000005,
          f"qgis-bin was ended with the exception code ({rc if rc is None else hex(rc & 0xFFFFFFFF)})")
    if res.get("pid"):
        check(not pid_alive(res["pid"]), "qgis-bin is gone afterwards")
    left = [n for n in os.listdir(tmp) if n.startswith("qgis-crash-info") or n.startswith("qgis-python-crash")]
    check(not left, f"the info files in %TEMP% are deleted ({left})")
    check(tree_listing(SYM) == sym_before, "nothing new in engine\\apps\\qgis\\sym (no symbol downloads)")
    check(os.path.dirname(res.get("report_path", "")) == crash_dir.replace("/", "\\"),
          f"the report is next to session.log in the profile ({res.get('report_path')})")
    for n in ("dialog.png",):
        if os.path.exists(os.path.join(out, n)):
            shutil.copy2(os.path.join(out, n), os.path.join(SCR, "dialog-real-crash-en.png"))
    print("  --- report (first lines) ---")
    for line in rep.splitlines()[:14]:
        print("   ", line)


# ---------------------------------------------------------------------------------------------------------------------
def main():
    os.makedirs(SCR, exist_ok=True)
    print("building the crash reporter into the scratch folder", flush=True)
    if not build_exe():
        print("FAIL the build")
        return 1
    only = os.environ.get("BIRUNI_CRASH_ONLY", "")
    real_crash_dir = os.path.join(os.environ.get("APPDATA", ""), "Biruni GIS", "profiles", "default", "biruni", "crash")

    def handler_files():
        try:
            return sorted(n for n in os.listdir(real_crash_dir) if n.startswith("handler-"))
        except OSError:
            return []

    before = handler_files()
    if only in ("", "static"):
        test_static()
    if only in ("", "standalone"):
        test_standalone()
    if only in ("", "real"):
        test_real_crash()
    check(handler_files() == before, "the tests wrote nothing into the real profile's biruni\\crash folder")
    print("ALL PASS" if not failures else f"{len(failures)} FAILED: " + "; ".join(failures), flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
