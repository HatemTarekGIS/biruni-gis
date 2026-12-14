r"""Report redaction (support.redact, write_report, ReportDialog): what a problem report must not carry.

Run:  engine\bin\python-qgis.bat tests\test_support_redact.py
"""
import json
import os
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()

from biruni import crashlog, support  # noqa: E402
from biruni.support import redact  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


home = os.path.expanduser("~")
user = os.environ.get("USERNAME") or os.environ.get("USER") or "someone"
K43 = "Ab1-_" * 8 + "xyz"
assert len(K43) == 43

# ---- the text rules
check(redact(f"opened {home}\\Documents\\a.qgz") == "opened %USERPROFILE%\\Documents\\a.qgz", "the profile folder is replaced")
check(redact(f"opened {home.replace(chr(92), '/')}/Documents/a.qgz") == "opened %USERPROFILE%/Documents/a.qgz", "...also written with /")
check(redact("see C:\\Users\\Zed\\Desktop\\x.txt") == "see %USERPROFILE%\\Desktop\\x.txt", "another user's folder is replaced too")
check(redact(f"hello {user} and {user.upper()}") == "hello <user> and <user>", "the user name becomes <user>")
check(redact(f"{user}x and x{user}") == f"{user}x and x{user}", "a longer word that holds the name is left alone")
check(redact("GET /p?a=1&token=abc123&b=2") == "GET /p?a=1&token=***&b=2", "token=... is hidden, the rest stays")
for nm in ("key", "apikey", "api_key", "password", "access_token", "sig", "TOKEN"):
    check(redact(f"x?{nm}=S3CR3T&y=1") == f"x?{nm}=***&y=1", f"{nm}=... is hidden")
check(redact('say password="abcdef" ok') == 'say password=***" ok', "a quoted value is hidden too")
check(redact(f"https://x/#k={K43}") == "https://x/#k=***", "k=<43 characters> is hidden")
check(redact(f"https://x/#k={K43}&lang=ar") == "https://x/#k=***&lang=ar", "...and what follows stays")
check(redact("https://x/#k=short") == "https://x/#k=short", "a short k= is not a key")
check(redact("") == "" and redact(None) is None, "empty text is returned as it is")
check(redact("خطأ في الملف " + home) == "خطأ في الملف %USERPROFILE%", "Arabic text around the path is kept")

# ---- the report file
class FakeBar:
    def pushSuccess(self, *a):
        self.said = a


class FakeIface:
    def __init__(self):
        self.bar = FakeBar()

    def messageBar(self):
        return self.bar

    def mainWindow(self):
        return None


sup = support.Support.__new__(support.Support)
sup.iface = FakeIface()
sup.log = [f"1 opened {home}\\p.qgz", "2 https://h/?token=ABCDEF&k=" + K43, f"3 {user} saved"]
sup.system_info = lambda: {"app": "x", "path": home + "\\Documents", "url": "https://h/?apikey=QQQ", "who": user}
crash_folder = tempfile.mkdtemp()
with open(os.path.join(crash_folder, "handler-20261201-000000.txt"), "w", encoding="utf-8") as f:
    f.write(f"crash in {home}\\a.py token=CRASHTOKEN {user}\n")
sess = os.path.join(crash_folder, "old-session.log")
with open(sess, "w", encoding="utf-8") as f:
    f.write(f"session {home}\\b.py sig=SESSIONSIG\n")
crashlog.folder = lambda: crash_folder
crashlog.kept_logs = lambda: [sess]
out = os.path.join(tempfile.mkdtemp(), "r.zip")
sup.write_report(out, f"I opened {home}\\p.qgz and it said token=DESCTOKEN for {user}")
with zipfile.ZipFile(out) as z:
    names = sorted(z.namelist())
    blob = "\n".join(z.read(n).decode("utf-8") for n in names)
    check(names == sorted(sup.report_files()), f"the file list shown to the user is the file list written ({names})")
    check(names == ["crashes/handler-20261201-000000.txt", "crashes/old-session.log", "description.txt",
                    "messages.log", "system.json"], "the report holds the description, system, messages and crash texts")
    check(home not in blob and "ABCDEF" not in blob and "QQQ" not in blob and "CRASHTOKEN" not in blob
          and "SESSIONSIG" not in blob and "DESCTOKEN" not in blob and K43 not in blob,
          "nothing secret or personal is left in any file of the report")
    check(f" {user} " not in blob and "%USERPROFILE%" in blob and "<user>" in blob and "token=***" in blob,
          "...and the placeholders are there")
    check(json.loads(z.read("system.json").decode("utf-8"))["app"] == "x", "system.json is still valid JSON")

# ---- the dialog
from biruni.support import ReportDialog  # noqa: E402

dlg = ReportDialog(None, sup.report_files())
txt = dlg.files_label.text()
check("description.txt" in txt and "messages.log" in txt and "review before sending" in txt,
      "the dialog lists the files and says to open the folder to review before sending")
dlg2 = ReportDialog(None)
check(dlg2.files_label.text() != "", "the dialog still opens without a list")

print("ALL PASSED" if not failures else f"{len(failures)} FAILED", flush=True)
os._exit(1 if failures else 0)
