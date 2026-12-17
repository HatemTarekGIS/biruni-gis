r"""The choice to turn off the automatic update check (SignPath Foundation's terms: an installation option to disable
what is sent to systems the user did not name).

* The installer (installer/biruni.iss) writes the choice into the engine's global settings file as a default
  ([biruni] check-updates, and a stamp [biruni] installer-choice); a value in the user's own profile overrides it.
* support.py honours it: off means no automatic request (not at start, not from the 6-hour timer), "Check for
  Updates" by hand still works and carries no version numbers or mark; on means the check as it always was.
* The program's own switch (support.Support.set_auto) and the installer's newer choice (apply_installer_choice)
  stay in step.

Each scenario runs in its own process because the global settings file is read once per process.
Static checks of the installer script (names agree with the program, both languages, the silent switch) run here too.

Run:  engine\bin\python-qgis.bat tests\test_update_optout.py
"""
import json
import os
import re
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))
from biruni.version import VERSION  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


HARNESS = r"""
import json, os, sys, tempfile, types
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.pop("BIRUNI_NO_LIVE", None)
os.environ.pop("BIRUNI_NO_UPDATES", None)
cfg = json.loads(sys.argv[1])
sys.path.insert(0, cfg["plugins"]); sys.path.insert(1, cfg["python"])
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
from qgis.core import QgsApplication, QgsSettings
if cfg["global"] is not None:
    gp = os.path.join(tempfile.mkdtemp(), "global.ini")
    open(gp, "w", encoding="utf-8", newline="").write(cfg["global"])
    QgsSettings.setGlobalSettingsPath(gp)
app = QgsApplication([], True)
app.initQgis()
import time
time.sleep = lambda s: None            # the retry of a failed check waits 3 s: not here
from biruni import support
from biruni.update import client
from qgis.gui import QgsMessageBar

urls = []          # every request that would have left this PC
releases = []      # the fallback (GitHub release page) asks
def fake_fetch(url, timeout=30, limit=None):
    urls.append(url)
    raise OSError("offline")
client.fetch = fake_fetch


threads_started = 0


class SyncThread:
    def __init__(self, target=None, args=(), daemon=None):
        self.target, self.args = target, args
    def start(self):
        global threads_started
        threads_started += 1
        self.target(*self.args)
    def join(self, t=None):
        pass


support.threading = types.SimpleNamespace(Thread=SyncThread)
client.threading = types.SimpleNamespace(Thread=SyncThread)      # the counting request runs here and now
bar = QgsMessageBar()
shown = []
for _name in ("pushInfo", "pushSuccess", "pushWarning"):
    def _wrap(*a, _orig=getattr(bar, _name), **k):
        shown.append(a)
        return _orig(*a, **k)
    setattr(bar, _name, _wrap)
plugin = types.SimpleNamespace(iface=types.SimpleNamespace(messageBar=lambda: bar))
sup = support.Support(plugin)
sup.check_release = lambda manual=True: releases.append(manual)
s = QgsSettings()
out = {}
"""

OFF = "[biruni]\ncheck-updates=false\ninstaller-choice=20261213100000\n"
ON = "[biruni]\ncheck-updates=true\ninstaller-choice=20261213100000\n"

SCENARIOS = {
    # the installer said no (the user never touched the switch)
    "installer_off": (OFF, r"""
out["enabled"] = sup.auto_enabled()
sup.auto_check()                      # what Biruni does at start
out["after_start"] = list(urls)
out["timer_running"] = sup._timer.isActive()
sup.check(manual=False)               # what the 6-hour timer does
out["after_timer"] = list(urls)
out["count_mark"] = support.Support.count_mark()
sup.check(manual=True)                # the user presses "Check for Updates"
out["after_manual"] = list(urls)
"""),
    # the installer said yes
    "installer_on": (ON, r"""
out["enabled"] = sup.auto_enabled()
sup.auto_check()
out["after_start"] = list(urls)
out["timer_running"] = sup._timer.isActive()
out["count_mark_kind"] = (support.Support.count_mark() or [None])[0]
"""),
    # on, and the list is read well: the counting request is a request of its own, beside the update folder
    "beacon_on": (ON, r"""
client.check = lambda *a, **k: None
sup.check(manual=False)
out["urls"] = list(urls)
out["engine"] = __import__("qgis.core", fromlist=["Qgis"]).Qgis.version()
out["mark_after"] = s.value(support.COUNT_DAY_KEY, "")
urls.clear()
sup._updating = False
sup.check(manual=False)                      # the second check of the day: nothing is counted again
out["urls_second"] = list(urls)
"""),
    # on, but the list could not be read: nothing is counted (and nothing but the list is asked)
    "beacon_failed": (ON, r"""
sup.check(manual=False)
out["urls"] = list(urls)
out["mark_after"] = s.value(support.COUNT_DAY_KEY, "")
"""),
    # off in the installer: a manual check that works counts nothing
    "beacon_off": (OFF, r"""
client.check = lambda *a, **k: None
sup.check(manual=True)
out["urls"] = list(urls)
"""),
    # no installer at all (a development copy, a profile from before): on, as it always was
    "no_global_file": (None, r"""
out["enabled"] = sup.auto_enabled()
sup.auto_check()
out["after_start"] = list(urls)
"""),
    # off in the installer, switched on inside the program, then off again
    "switch_in_program": (OFF, r"""
out["enabled_0"] = sup.auto_enabled()
sup.set_auto(True)
out["enabled_1"] = sup.auto_enabled()
out["user_value_1"] = s.value(support.CHECK_KEY, None)
out["after_on"] = list(urls)
out["timer_on"] = sup._timer.isActive()
sup.set_auto(False)
out["enabled_2"] = sup.auto_enabled()
out["timer_off"] = sup._timer.isActive()
n = len(urls)
sup.check(manual=False)
out["no_new_request"] = len(urls) == n
out["messages"] = len(shown)
"""),
    # the menu of the "Check for Updates" button and the Help menu: the switch shows the state and changes it
    "menu": (OFF, r"""
from qgis.PyQt.QtWidgets import QMenu
m = QMenu()
act = sup.fill_menu(m)
out["labels"] = [a.text() for a in m.actions()]
out["checked_before"] = act.isChecked()
act.trigger()                      # ticked: on
out["enabled_after_tick"] = sup.auto_enabled()
m2 = QMenu()
out["checked_again"] = sup.fill_menu(m2).isChecked()
m2.actions()[0].trigger()          # the first entry: check now
out["manual_asked"] = list(urls)
"""),
    # the user turned it off inside the program; the installer is run again keeping "on" (same stamp): stays off
    "upgrade_same_stamp": (ON, r"""
s.setValue(support.CHECK_KEY, False)
s.setValue(support.INSTALLER_APPLIED_KEY, "20261213100000")
sup.auto_check()
out["enabled"] = sup.auto_enabled()
out["after_start"] = list(urls)
"""),
    # the user turned it off inside the program; the installer is run again and the user ticks the box: on (new stamp)
    "installer_newer_on": (ON, r"""
s.setValue(support.CHECK_KEY, False)
s.setValue(support.INSTALLER_APPLIED_KEY, "20260101000000")
out["before"] = sup.auto_enabled()
sup.auto_check()
out["enabled"] = sup.auto_enabled()
out["after_start"] = list(urls)
out["applied"] = s.value(support.INSTALLER_APPLIED_KEY, "")
"""),
    # the user turned it on inside the program; the installer is run again and the user clears the box: off (new stamp)
    "installer_newer_off": (OFF, r"""
s.setValue(support.CHECK_KEY, True)
s.setValue(support.INSTALLER_APPLIED_KEY, "20260101000000")
sup.auto_check()
out["enabled"] = sup.auto_enabled()
out["after_start"] = list(urls)
"""),
    # B6: BIRUNI_NO_LIVE=1 / BIRUNI_NO_UPDATES=1 block automatic checks & beacons to live URLs, allow manual & loopback
    "live_blocked_remote": (ON, r"""
os.environ["BIRUNI_NO_LIVE"] = "1"
sup.auto_check()
out["threads_no_live"] = threads_started
out["urls_no_live"] = list(urls)
out["timer_no_live"] = sup._timer.isActive()
out["beacon_no_live"] = client.beacon("https://biruni-gis.com/updates", "0.5.0", "4.2", "d") is None
os.environ.pop("BIRUNI_NO_LIVE", None)
os.environ["BIRUNI_NO_UPDATES"] = "1"
sup.auto_check()
out["threads_no_updates"] = threads_started
out["beacon_no_updates"] = client.beacon("https://biruni-gis.com/updates", "0.5.0", "4.2", "d") is None
sup.check(manual=True)
out["manual_urls"] = list(urls)
"""),
    "live_blocked_loopback": (ON, r"""
os.environ["BIRUNI_NO_LIVE"] = "1"
support.UPDATE_URL = "http://127.0.0.1:8765/updates"
sup.auto_check()
out["urls_127"] = list(urls)
out["threads_127"] = threads_started
urls.clear()
t = client.beacon("http://localhost:8765/updates", "0.5.0", "4.2", "d")
out["beacon_localhost_started"] = t is not None
out["beacon_localhost_urls"] = list(urls)
"""),
}


def run(name):
    glob, body = SCENARIOS[name]
    cfg = {"plugins": os.path.join(ROOT, "app", "plugins"), "python": os.path.join(ROOT, "app", "python"), "global": glob,
           "gui": True}
    code = HARNESS + body + '\nprint("RESULT " + json.dumps(out), flush=True)\nos._exit(0)\n'
    r = subprocess.run([sys.executable, "-c", code, json.dumps(cfg)], capture_output=True, text=True, timeout=240)
    line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT ")), "")
    if not line:
        print((r.stdout + r.stderr)[-800:])
    return json.loads(line[7:]) if line else {}


# ---- off in the installer: nothing by itself, a manual check still works and carries no count -----------------------
r = run("installer_off")
check(r.get("enabled") is False, f"the installer's 'off' is read from the global settings file: {r}")
check(r.get("after_start") == [], "off: no request at start")
check(r.get("timer_running") is False, "off: the 6-hour timer is not started")
check(r.get("after_timer") == [], "off: the timer's check does nothing by itself")
check(r.get("count_mark") is None, "off: no version numbers or mark are ever prepared")
LIST = "https://biruni-gis.com/updates/latest.json"
check(r.get("after_manual") == [LIST, LIST],
      f"off: 'Check for Updates' by hand asks for the list, plain (no query; asked twice because the first try failed): {r.get('after_manual')}")

# ---- on: the check as it was ---------------------------------------------------------------------------------------
r = run("installer_on")
check(r.get("enabled") is True and r.get("timer_running") is True, f"on: the timer runs {r}")
check(r.get("after_start") == [LIST, LIST], f"on: the check at start asks for the list with no query at all: {r.get('after_start')}")
check(r.get("count_mark_kind") == "dm", "on: the first check of a day/month is marked")
r = run("beacon_on")
eng = ".".join((r.get("engine") or "").split(".")[:2])
check(r.get("urls") == [f"https://biruni-gis.com/api/check?v={VERSION}&e={eng}&n=dm"],
      f"on, the list read well: one request of its own to /api/check with v, e and n only, none for the list: {r.get('urls')}")
check(r.get("mark_after") and r.get("urls_second") == [], "… and the next check of that day counts nothing")
r = run("beacon_failed")
check(r.get("urls") == [LIST, LIST] and not r.get("mark_after"), f"on, the list not read: no counting request, the day is not marked: {r.get('urls')}")
r = run("beacon_off")
check(r.get("urls") == [], f"off: a manual check that works sends no counting request: {r.get('urls')}")
r = run("no_global_file")
check(r.get("enabled") is True and r.get("after_start") == [LIST, LIST], f"no installer choice at all: on, as before {r}")

# ---- the program's own switch -------------------------------------------------------------------------------------
r = run("switch_in_program")
check(r.get("enabled_0") is False and r.get("enabled_1") is True and r.get("enabled_2") is False,
      f"a value set in the program overrides the installer's default, both ways {r}")
check(r.get("user_value_1") in (True, "true"), "the program's choice is kept in the user's profile")
check(r.get("after_on") == [LIST, LIST] and r.get("timer_on") is True, "switched on in the program: a check now, the timer runs")
check(r.get("timer_off") is False and r.get("no_new_request") is True, "switched off in the program: the timer stops, nothing more is sent")
check(r.get("messages", 0) >= 2, "the program says what the switch did")

r = run("menu")
check(r.get("labels") == ["Check for Updates", "Check for updates automatically"] and r.get("checked_before") is False,
      f"the button's menu: check now, and the switch showing 'off' {r}")
check(r.get("enabled_after_tick") is True and r.get("checked_again") is True, "ticking the switch turns the automatic check on")
check(r.get("manual_asked") and r["manual_asked"][-1] == LIST,
      "the menu's 'Check for Updates' asks for the list")

# ---- the installer run again --------------------------------------------------------------------------------------
r = run("upgrade_same_stamp")
check(r.get("enabled") is False and r.get("after_start") == [], f"an upgrade that keeps the choice does not undo the program's own 'off' {r}")
r = run("installer_newer_on")
check(r.get("before") is False and r.get("enabled") is True and r.get("after_start") == [LIST, LIST]
      and r.get("applied") == "20261213100000", f"a newer choice in the installer ('on') wins over an older one made in the program {r}")
r = run("installer_newer_off")
check(r.get("enabled") is False and r.get("after_start") == [], f"a newer choice in the installer ('off') wins over an older one made in the program {r}")

# ---- B6: BIRUNI_NO_LIVE / BIRUNI_NO_UPDATES block automatic checks & beacons to live URLs, allow loopback -----------
r = run("live_blocked_remote")
check(r.get("threads_no_live") == 0 and r.get("urls_no_live") == [] and r.get("timer_no_live") is False,
      f"BIRUNI_NO_LIVE=1: no thread starts for live URL in auto_check: {r}")
check(r.get("beacon_no_live") is True and r.get("beacon_no_updates") is True and r.get("threads_no_updates") == 0,
      f"BIRUNI_NO_LIVE / BIRUNI_NO_UPDATES: beacon returns None and auto_check starts no thread: {r}")
check(r.get("manual_urls") == [LIST, LIST],
      f"BIRUNI_NO_UPDATES: manual check is not blocked: {r.get('manual_urls')}")
r = run("live_blocked_loopback")
check(r.get("threads_127", 0) >= 1 and r.get("urls_127") == ["http://127.0.0.1:8765/updates/latest.json"] * 2,
      f"BIRUNI_NO_LIVE=1: loopback 127.0.0.1 auto_check still runs: {r}")
check(r.get("beacon_localhost_started") is True
      and r.get("beacon_localhost_urls") == ["http://localhost:8765/api/check?v=0.5.0&e=4.2&n=d"],
      f"BIRUNI_NO_LIVE=1: loopback localhost beacon still runs: {r}")

# ---- the release page that the Download button opens is on GitHub ----------------------------------------------------
from biruni.support import Support  # noqa: E402
from biruni.version import HOMEPAGE  # noqa: E402

check(Support.release_url({"html_url": "https://github.com/HatemTarekGIS/biruni-gis/releases/tag/v1"}).startswith("https://github.com/"),
      "a release page on github.com is opened")
for evil in ("http://github.com/x", "https://github.com.evil.example/x", "https://evil.example/", "file:///C:/Windows/System32/calc.exe",
             "javascript:alert(1)", "", None):
    check(Support.release_url({"html_url": evil}) == HOMEPAGE, f"{evil!r} is not opened: the project page instead")

# ---- the installer script: the names agree with the program; both languages; the silent switch --------------------
from biruni import support  # noqa: E402

iss = open(os.path.join(ROOT, "installer", "biruni.iss"), encoding="utf-8-sig").read()
sec, key = support.CHECK_KEY.split("/")
isec, ikey = support.INSTALLER_KEY.split("/")
check(re.search(r'\[INI\][^\[]*Filename: "\{app\}\\app\\config\\qgis_global_settings\.ini"; Section: "%s"; Key: "%s"; String: "\{code:UpdateCheckValue\}"'
                % (re.escape(sec), re.escape(key)), iss) is not None,
      "installer: writes [biruni] check-updates into the global settings file the launcher passes")
check(re.search(r'Section: "%s"; Key: "%s"; String: "\{code:UpdateCheckStamp\}"' % (re.escape(isec), re.escape(ikey)), iss) is not None,
      "installer: writes the stamp the program compares")
check(os.path.isfile(os.path.join(ROOT, "app", "config", "qgis_global_settings.ini")), "the global settings file the installer edits exists")
rules = [l for l in iss.splitlines() if "advfirewall firewall add rule" in l]
check(len(rules) == 3 and all("profile=private,domain" in l for l in rules),
      "installer: the phone-GPS firewall rules apply to private and domain networks only (not public)")
launcher = open(os.path.join(ROOT, "launcher", "Launcher.cs"), encoding="utf-8-sig").read()
check('"--globalsettingsfile", Path.Combine(app, "config", "qgis_global_settings.ini")' in launcher,
      "the launcher passes that same file to the engine")
check("'/NOUPDATECHECK'" in iss and "CheckBox" in iss and "Checked := InitialUpdateCheck" in iss,
      "installer: a checkbox, on by default, and /NOUPDATECHECK for silent installs")
check("https://biruni-gis.com/privacy.html" in iss, "installer: the page links to the privacy policy")
names = set(re.findall(r"^english\.(\w+)=", iss, re.M))
check({"PrivacyTitle", "PrivacyDesc", "PrivacyText1", "PrivacyText2", "PrivacyLink", "PrivacyUrl", "UpdateCheckBox"} <= names,
      "installer: the privacy page's texts exist")
check(names == set(re.findall(r"^arabic\.(\w+)=", iss, re.M)), "installer: every message exists in English and in Arabic")
used = set(re.findall(r"CustomMessage\('(\w+)'\)", iss))
check(used <= names, f"installer: every message the code uses is defined (missing: {sorted(used - names)})")

# ---- the released launcher: no developer file, no developer environment (PC-F18) -------------------------------
dev_block = re.search(r"#if DEBUG\n(.*?)#endif", launcher, re.S)
check(dev_block is not None and "biruni-dev.ini" in dev_block.group(1) and launcher.count("biruni-dev.ini") == 2,
      "launcher: biruni-dev.ini is read only inside #if DEBUG")
check("#if !DEBUG\n            StripDeveloperSettings(psi.EnvironmentVariables);\n#endif" in launcher,
      "launcher: the release build strips developer settings from the engine's environment")
check('psi.EnvironmentVariables["NoDefaultCurrentDirectoryInExePath"] = "1"' in launcher,
      "launcher: the engine never looks for programs in its working folder")
for nm in ("BIRUNI_UPDATES", "BIRUNI_TOOLS", "BIRUNI_TEAM_NTFY", "BIRUNI_CF_API", "BIRUNI_SELFTEST",
           "BIRUNI_PROFILE_START", "BIRUNI_MB_BASE", "BIRUNI_BRIDGE_", "BIRUNI_DRIVE_"):
    check(f'"{nm}"' in launcher, f"launcher: {nm} is on the list that is not passed on")
check('"BIRUNI_NO_UPDATES"' not in launcher.split("DeveloperNames")[1].split("};")[0], "launcher: BIRUNI_NO_UPDATES is kept")
build = open(os.path.join(ROOT, "scripts", "build.ps1"), encoding="utf-8-sig").read()
check("Build-Launcher $exe -DevBuild" in build and "/define:DEBUG" in build and "Build-Launcher (Join-Path $Stage" in build
      and "-DevBuild" not in build.split("Build-Launcher (Join-Path $Stage")[1].split("\n")[0],
      "build.ps1: only the -Dev launcher is a DEBUG build")
csc = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe")
if os.path.isfile(csc):
    import subprocess
    import tempfile

    fw = os.path.dirname(csc)
    tmp = tempfile.mkdtemp()
    harness = os.path.join(tmp, "h.cs")
    with open(harness, "w") as f:
        f.write("using System;using System.Collections.Specialized;using System.Reflection;"
                "class H{static int Main(string[] a){var m=Assembly.LoadFrom(a[0]).GetType(\"Biruni.Launcher\").GetMethod("
                "\"StripDeveloperSettings\",BindingFlags.Static|BindingFlags.NonPublic|BindingFlags.Public);"
                "var d=new StringDictionary();for(int i=1;i<a.Length;i++)d[a[i]]=\"1\";m.Invoke(null,new object[]{d});"
                "var l=new System.Collections.Generic.List<string>();foreach(string k in d.Keys)l.Add(k.ToUpperInvariant());"
                "l.Sort();Console.WriteLine(string.Join(\",\",l));return 0;}}")
    out = os.path.join(tmp, "L.exe")
    r = subprocess.run([csc, "/nologo", "/target:winexe", "/optimize+", f"/out:{out}", f"/r:{fw}\\System.Windows.Forms.dll",
                        f"/r:{fw}\\System.Drawing.dll", os.path.join(ROOT, "launcher", "Launcher.cs")],
                       capture_output=True, text=True)
    check(r.returncode == 0, "launcher: the release build compiles " + r.stdout[:200])
    r2 = subprocess.run([csc, "/nologo", "/target:winexe", "/define:DEBUG", f"/out:{os.path.join(tmp, 'D.exe')}",
                         f"/r:{fw}\\System.Windows.Forms.dll", f"/r:{fw}\\System.Drawing.dll",
                         os.path.join(ROOT, "launcher", "Launcher.cs")], capture_output=True, text=True)
    check(r2.returncode == 0, "launcher: the development build compiles " + r2.stdout[:200])
    hexe = os.path.join(tmp, "h.exe")
    subprocess.run([csc, "/nologo", f"/out:{hexe}", harness], capture_output=True, text=True)
    keep = ["BIRUNI_NO_UPDATES", "BIRUNI_NO_SPLASH", "BIRUNI_PROFILES_PATH", "PATH", "BIRUNI_DRIVEX"]
    drop = ["BIRUNI_UPDATES", "BIRUNI_TOOLS", "BIRUNI_TEAM_NTFY", "BIRUNI_CF_API", "BIRUNI_SELFTEST",
            "BIRUNI_PROFILE_START", "BIRUNI_MB_BASE", "BIRUNI_BRIDGE_URL", "BIRUNI_BRIDGE_MQTT", "BIRUNI_DRIVE_API",
            "birunI_drive_x"]
    o = subprocess.run([hexe, out] + keep + drop, capture_output=True, text=True).stdout.strip()
    check(sorted(o.split(",")) == sorted(k.upper() for k in keep), f"launcher: only the developer settings are removed ({o})")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
else:
    print("SKIP the C# compiler is not on this machine: launcher not compiled")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
