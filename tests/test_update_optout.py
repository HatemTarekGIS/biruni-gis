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
cfg = json.loads(sys.argv[1])
sys.path.insert(0, cfg["plugins"]); sys.path.insert(1, cfg["python"])
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
from qgis.core import QgsApplication, QgsSettings
if cfg["global"] is not None:
    gp = os.path.join(tempfile.mkdtemp(), "global.ini")
    open(gp, "w", encoding="utf-8", newline="").write(cfg["global"])
    QgsSettings.setGlobalSettingsPath(gp)
app = QgsApplication([], bool(cfg.get("gui")))
app.initQgis()
from biruni import support
from biruni.update import client

urls = []          # every request that would have left this PC
releases = []      # the fallback (GitHub release page) asks
def fake_fetch(url, timeout=30):
    urls.append(url)
    raise OSError("offline")
client.fetch = fake_fetch


class SyncThread:
    def __init__(self, target=None, args=(), daemon=None):
        self.target, self.args = target, args
    def start(self):
        self.target(*self.args)


support.threading = types.SimpleNamespace(Thread=SyncThread)
shown = []
bar = types.SimpleNamespace(pushSuccess=lambda *a: shown.append(a), pushWarning=lambda *a: shown.append(a),
                            pushInfo=lambda *a: shown.append(a))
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
}


def run(name):
    glob, body = SCENARIOS[name]
    cfg = {"plugins": os.path.join(ROOT, "app", "plugins"), "python": os.path.join(ROOT, "app", "python"), "global": glob,
           "gui": name == "menu"}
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
check(r.get("after_manual") == ["https://biruni-gis.com/updates/manifest.json"],
      f"off: 'Check for Updates' by hand asks for the list, plain (no query): {r.get('after_manual')}")

# ---- on: the check as it was ---------------------------------------------------------------------------------------
r = run("installer_on")
check(r.get("enabled") is True and r.get("timer_running") is True, f"on: the timer runs {r}")
check(len(r.get("after_start") or []) == 1 and (r["after_start"][0] or "").startswith("https://biruni-gis.com/updates/manifest.json?v=" + VERSION + "&e=")
      and r["after_start"][0].endswith("&n=dm"),
      f"on: the check at start carries the version numbers and the mark, as before: {r.get('after_start')}")
check(r.get("count_mark_kind") == "dm", "on: the first check of a day/month is marked")
r = run("no_global_file")
check(r.get("enabled") is True and len(r.get("after_start") or []) == 1, f"no installer choice at all: on, as before {r}")

# ---- the program's own switch -------------------------------------------------------------------------------------
r = run("switch_in_program")
check(r.get("enabled_0") is False and r.get("enabled_1") is True and r.get("enabled_2") is False,
      f"a value set in the program overrides the installer's default, both ways {r}")
check(r.get("user_value_1") in (True, "true"), "the program's choice is kept in the user's profile")
check(len(r.get("after_on") or []) == 1 and r.get("timer_on") is True, "switched on in the program: a check now, the timer runs")
check(r.get("timer_off") is False and r.get("no_new_request") is True, "switched off in the program: the timer stops, nothing more is sent")
check(r.get("messages", 0) >= 2, "the program says what the switch did")

r = run("menu")
check(r.get("labels") == ["Check for Updates", "Check for updates automatically"] and r.get("checked_before") is False,
      f"the button's menu: check now, and the switch showing 'off' {r}")
check(r.get("enabled_after_tick") is True and r.get("checked_again") is True, "ticking the switch turns the automatic check on")
check(r.get("manual_asked") and r["manual_asked"][-1].startswith("https://biruni-gis.com/updates/manifest.json"),
      "the menu's 'Check for Updates' asks for the list")

# ---- the installer run again --------------------------------------------------------------------------------------
r = run("upgrade_same_stamp")
check(r.get("enabled") is False and r.get("after_start") == [], f"an upgrade that keeps the choice does not undo the program's own 'off' {r}")
r = run("installer_newer_on")
check(r.get("before") is False and r.get("enabled") is True and len(r.get("after_start") or []) == 1
      and r.get("applied") == "20261213100000", f"a newer choice in the installer ('on') wins over an older one made in the program {r}")
r = run("installer_newer_off")
check(r.get("enabled") is False and r.get("after_start") == [], f"a newer choice in the installer ('off') wins over an older one made in the program {r}")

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

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
