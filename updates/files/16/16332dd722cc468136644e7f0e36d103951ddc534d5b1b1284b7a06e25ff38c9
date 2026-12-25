"""Staying in touch with users: update notices and problem reports.

* Updates: at start and every few hours Biruni reads the signed list of its newest code (update/client.py).
  That is the only thing Biruni sends to its own website by itself, and the user can turn it off: in the
  installer (its value is a default in the engine's global settings file, see ``apply_installer_choice``) and
  later from the "Check for Updates" button's menu or the Help menu. When it is off nothing is sent until the
  user presses "Check for Updates".
  A newer version is built in the user's folder from the files that changed only, and runs from the next start;
  the message bar says so, with a button to restart now. A version that needs a newer engine is the whole
  program again: then a Download button opens the release page, as before.
* Problem reports: a ZIP with what is needed to reproduce a problem - version,
  system, settings that matter, the recent message log and Python errors, and
  a description of the open project (layer names and formats, never the data).
"""
import datetime as dt
import importlib
import json
import os
import platform
import re
import threading
import time
import zipfile
from collections import deque
from urllib.parse import quote

from qgis.core import Qgis, QgsApplication, QgsMessageLog, QgsNetworkAccessManager, QgsProject, QgsSettings
from qgis.PyQt.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, QUrl, pyqtSignal, qVersion
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.PyQt.QtWidgets import (QDialog, QDialogButtonBox, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                                 QVBoxLayout)

from . import crashlog, i18n, row_count
from .i18n import tr
from .ui_kit.dialogs import run_dialog
from .version import APP_NAME, HOMEPAGE, REPO, VERSION
from .version import UPDATE_KEY, UPDATE_KEYS, UPDATE_LIST, UPDATE_URL
from .safe_text import bar_text

CHECK_KEY = "biruni/check-updates"
LAST_CHECK_KEY = "biruni/last-update-check"
LAST_CHECK_BY_KEY = "biruni/last-update-check-by"   # the version that made it: a version that has just arrived checks at once
SKIP_KEY = "biruni/skip-version"
INSTALLER_KEY = "biruni/installer-choice"          # written by the installer into the global settings file (a stamp)
INSTALLER_APPLIED_KEY = "biruni/installer-choice-applied"   # the stamp this user's profile has taken in
COUNT_DAY_KEY = "biruni/last-count-day"        # the UTC day whose first check carried the version number (privacy.html#counting)
COUNT_MONTH_KEY = "biruni/last-count-month"    # the UTC month of the last such check
CHECK_EVERY_S = 6 * 3600     # how often the list of updates is read while Biruni stays open
AGAIN_S = (300, 900, 1800, 3600)     # after an automatic download that was cut: it goes on from where it stopped


def parse_version(text):
    """'v0.12.3-beta' -> (0, 12, 3); unknown parts are 0."""
    nums = [int(n) for n in re.findall(r"\d+", text or "")[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(remote, local=VERSION):
    return parse_version(remote) > parse_version(local)


QUIET = "BIRUNI_NO_UPDATES"
_quiet = {"set": False}


# An update of Biruni's own code cannot replace the engine: a copy installed long ago keeps its old libraries and
# their known holes until the user installs the new installer over it.
MIN_QT, MIN_PILLOW = "6.11.3", "13.0.0"
ENGINE_NOTICE_KEY = "biruni/last-engine-notice"
UNSANDBOXED_KEY = "biruni/browser-without-sandbox"     # written by field_photos/bridge.py at its last start
NOTICE_EVERY_S = 7 * 86400


def old_engine(qt=None, pillow=None):
    if pillow is None:
        try:
            from PIL import __version__ as pillow
        except ImportError:
            pillow = ""
    return parse_version(qt or qVersion()) < parse_version(MIN_QT) or \
        bool(pillow) and parse_version(pillow) < parse_version(MIN_PILLOW)


def quiet_updates():
    """Biruni is closing: from now on this process leaves the updates alone. While it closes, the engine drops
    Biruni's modules, and a late import ran biruni/__init__.py again - its boot.pick() then put the staged copy on
    trial in the dying process, so the next start took that copy for broken and went back (the update came back
    at every start)."""
    if not os.environ.get(QUIET):
        os.environ[QUIET] = "1"
        _quiet["set"] = True


def start_launcher(launcher):
    """Open Biruni again, detached, without the closing process's QUIET mark."""
    p = QProcess()
    p.setProgram(launcher)
    p.setArguments([])
    env = QProcessEnvironment.systemEnvironment()
    if _quiet["set"]:
        env.remove(QUIET)
    p.setProcessEnvironment(env)
    r = p.startDetached()
    return r[0] if isinstance(r, tuple) else bool(r)


_USER_PATH = re.compile(r"[A-Za-z]:[\\/]Users[\\/][^\\/\r\n\"<>|]+", re.I)
_SECRET = re.compile(r"(token|key|apikey|api_key|password|access_token|sig)=[\"']?[^&\s\"']+", re.I)
_PAGE_KEY = re.compile(r"(?<![A-Za-z0-9_])k=[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")
_URL = re.compile(r"https?://[^\s\"'<>()\[\]]+", re.I)
_TOKEN_SEG = re.compile(r"^[A-Za-z0-9_-]{16,}$")
_SHA64 = re.compile(r"^[0-9a-fA-F]{64}$")
_BDC1 = re.compile(r"BDC1\.[A-Za-z0-9_.\-]+")
_FRAG_SECRETS = frozenset({
    "c", "s", "m", "j", "t", "st", "state", "i",
    "token", "key", "apikey", "api_key", "password", "access_token", "sig",
})


def _redact_url(match):
    url = match.group(0)
    trail = ""
    while url and url[-1] in ".,;:":
        trail = url[-1] + trail
        url = url[:-1]
    body, hash_sep, frag = url.partition("#")
    base, q_sep, query = body.partition("?")
    m = re.match(r"^(https?://[^/]+)(/.*)$", base, re.I)
    if m:
        segs = m.group(2).split("/")
        segs = ["***" if (_TOKEN_SEG.match(s) and not _SHA64.match(s)) else s for s in segs]
        base = m.group(1) + "/".join(segs)
    if hash_sep:
        frag = _BDC1.sub("BDC1.***", frag)
        if "=" in frag:
            parts = []
            for p in frag.split("&"):
                if "=" in p:
                    k, v = p.split("=", 1)
                    if v in ("***", "BDC1.***"):
                        parts.append(p)
                    elif k.lower() in _FRAG_SECRETS or len(v) >= 16:
                        parts.append(f"{k}=***")
                    else:
                        parts.append(p)
                else:
                    parts.append("***")
            frag = "&".join(parts)
        elif frag:
            frag = "***"
    return base + q_sep + query + hash_sep + frag + trail


def redact(text):
    """A report may be sent to other people: the user's folder, the user's name and anything that looks like a
    secret in an address (token=..., key=..., k=<43 characters>, password=..., sig=..., path tokens, BDC1 cards) are replaced."""
    if not text:
        return text
    text = str(text)
    home = os.path.expanduser("~")
    if home and home != "~" and len(home) > 3:
        for form in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
            text = re.sub(re.escape(form), lambda _m: "%USERPROFILE%", text, flags=re.I)
    text = _USER_PATH.sub("%USERPROFILE%", text)
    names = {n for n in (os.environ.get("USERNAME"), os.environ.get("USER"), _login()) if n and len(n) >= 3}
    for n in sorted(names, key=len, reverse=True):
        text = re.sub(r"(?<![A-Za-z0-9_])" + re.escape(n) + r"(?![A-Za-z0-9_])", lambda _m: "<user>", text, flags=re.I)
    text = _URL.sub(_redact_url, text)
    text = _BDC1.sub("BDC1.***", text)
    text = _SECRET.sub(lambda m: m.group(1) + "=***", text)
    return _PAGE_KEY.sub("k=***", text)


def _preview_sandbox():
    """'on' / 'OFF - reinstall Biruni' / 'not started': the browser sandbox of the phone preview page."""
    try:
        from .field_photos.phone_preview import SANDBOX

        state = SANDBOX["sandboxed"]
    except Exception:  # noqa: BLE001 - a report is written even when this part is missing
        return "unknown"
    return "not started" if state is None else "on" if state else "OFF - reinstall Biruni"


def _login():
    try:
        import getpass

        return getpass.getuser()
    except Exception:  # noqa: BLE001 - no login name here: nothing more to hide
        return ""


class Support(QObject):
    updateEvent = pyqtSignal(object)   # from the update thread to the window

    def __init__(self, plugin):
        super().__init__()
        self.plugin = plugin
        self.iface = plugin.iface
        self.log = deque(maxlen=800)
        self._reply = None
        self._updating = False
        self._ready_shown = None
        self._cut = 0                # automatic downloads cut one after another
        self.updateEvent.connect(self._on_update)
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_EVERY_S * 1000)
        self._timer.timeout.connect(lambda: self.check(manual=False))   # check() does nothing by itself when it is off

    @staticmethod
    def _signal():
        """The engine emits messageReceivedWithFormat for logged messages; the three-argument
        messageReceived stays silent (the report's log was always empty)."""
        log = QgsApplication.messageLog()
        if hasattr(log, "messageReceivedWithFormat"):
            return log.messageReceivedWithFormat
        return log.messageReceived[str, str, Qgis.MessageLevel]

    def install(self):
        self._signal().connect(self._on_message)
        from .update import boot

        self._boot = boot     # held: while Biruni closes, an import would run it afresh
        QgsApplication.instance().aboutToQuit.connect(self._closing)
        # a copy that an update started on trial: it is kept as soon as the start-up is over (the timer: when this
        # plugin was loaded after it)
        self.iface.initializationCompleted.connect(self._started)
        QTimer.singleShot(20000, self._healthy)

    def _started(self):
        QTimer.singleShot(0, self._healthy)     # after everything else that waits for the start-up

    def _healthy(self):
        try:
            from . import instances

            self._boot.healthy(others=instances.others_alive())
        except Exception:  # noqa: BLE001
            pass

    def _closing(self):
        if getattr(self, "_boot", None) is not None:
            self._boot.ended()     # a clean exit is not a failed start
        quiet_updates()

    def unload(self):
        self._closing()
        try:
            self.iface.initializationCompleted.disconnect(self._started)
        except (AttributeError, TypeError):
            pass
        try:
            self._signal().disconnect(self._on_message)
        except TypeError:
            pass

    def _on_message(self, message, tag, level, *_format):
        stamp = dt.datetime.now().strftime("%H:%M:%S")
        names = {Qgis.MessageLevel.Info: "info", Qgis.MessageLevel.Warning: "warning",
                 Qgis.MessageLevel.Critical: "critical", Qgis.MessageLevel.Success: "success"}
        line = f"[{tag or '-'}] {names.get(level, '?')}: {message}"
        self.log.append(f"{stamp} {line}")
        crashlog.note(line)

    # ---- updates ---------------------------------------------------------
    @staticmethod
    def auto_enabled():
        """True when Biruni may check for updates by itself (the default). The value of the user's profile wins; when
        the profile has none, the installer's choice (global settings file) or True."""
        return QgsSettings().value(CHECK_KEY, True, type=bool)

    @staticmethod
    def apply_installer_choice():
        """The installer's choice is a default in the engine's global settings file ([biruni] check-updates), which
        a value in the user's profile overrides. When the installer is run again with a different choice it also
        writes a new stamp ([biruni] installer-choice); the first start after that drops the profile's own value, so
        the newer choice of the installer is not hidden behind an older one made inside the program."""
        s = QgsSettings()
        stamp = str(s.value(INSTALLER_KEY, "") or "")
        if stamp and stamp != str(s.value(INSTALLER_APPLIED_KEY, "") or ""):
            s.remove(CHECK_KEY)
            s.setValue(INSTALLER_APPLIED_KEY, stamp)

    def set_auto(self, on):
        """The user's choice inside the program (the menu of "Check for Updates", the Help menu)."""
        self.apply_installer_choice()    # an older choice of the installer must not drop this one later
        QgsSettings().setValue(CHECK_KEY, bool(on))
        if on:
            self.auto_check()
        else:
            self._timer.stop()
        self.iface.messageBar().pushInfo(APP_NAME, tr("Automatic update checks are on.") if on else
                                         tr("Automatic update checks are off. Nothing is sent to Biruni's website "
                                            "until you choose Check for Updates."))

    def _manual_check(self):
        self.check(manual=True)

    def fill_menu(self, menu):
        """The menu of the "Check for Updates" button: check now, and the switch for the automatic checks."""
        menu.addAction(tr("Check for Updates")).triggered.connect(self._manual_check)
        act = menu.addAction(tr("Check for updates automatically"))
        act.setCheckable(True)
        act.setChecked(self.auto_enabled())
        act.triggered.connect(self.set_auto)
        return act

    def engine_notice(self, now=None):
        """At most once a week, never at the first start: say that the engine or the hidden browser is not safe."""
        s = QgsSettings()
        old, open_browser = old_engine(), s.value(UNSANDBOXED_KEY, False, type=bool)
        if not (old or open_browser) or not HOMEPAGE or not s.value("biruni/first-run-done", False, type=bool):
            return False
        now = time.time() if now is None else now
        try:
            last = float(s.value(ENGINE_NOTICE_KEY, 0) or 0)
        except (TypeError, ValueError):
            last = 0
        if 0 <= now - last < NOTICE_EVERY_S:
            return False
        s.setValue(ENGINE_NOTICE_KEY, now)
        words = []
        if old:
            words.append(tr("This copy runs on an old engine with known security faults, and updates cannot replace "
                            "it. Download the new installer and install it over this copy."))
        if open_browser:
            words.append(tr("The hidden browser that receives phone data had to start without its protection "
                            "(sandbox). Installing the new installer over this copy restores it."))
        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(" ".join(words)))
        get = QPushButton(tr("Download"))
        get.clicked.connect(lambda: (QDesktopServices.openUrl(QUrl(f"{HOMEPAGE}/releases/latest")),
                                     bar.popWidget(item)))
        item.layout().addWidget(get)
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)
        return True

    def auto_check(self):
        self.engine_notice()          # local: shown also when the update checks are off
        self.apply_installer_choice()
        from .update import client

        if client.live_blocked(UPDATE_URL):
            return
        s = QgsSettings()
        if not UPDATE_URL or not s.value(CHECK_KEY, True, type=bool):
            return
        self._timer.start()
        try:
            last = float(s.value(LAST_CHECK_KEY, 0) or 0)
        except (TypeError, ValueError):
            last = 0
        if time.time() - last < 600 and str(s.value(LAST_CHECK_BY_KEY, "") or "") == VERSION:
            return
        s.setValue(LAST_CHECK_KEY, time.time())
        s.setValue(LAST_CHECK_BY_KEY, VERSION)
        self.check(manual=False)

    def _check_again(self):
        self.check(manual=False)

    def check(self, manual=True):
        """Read the list of updates in the background; a newer version is built from the files that changed.
        An automatic check (``manual`` False) does nothing when the user turned automatic checks off."""
        if not manual:
            from .update import client

            if not self.auto_enabled() or client.live_blocked(UPDATE_URL):
                return
        if UPDATE_URL and UPDATE_KEY:
            if self._updating:
                if manual:
                    self.iface.messageBar().pushInfo(APP_NAME, tr("An update is being prepared…"))
                return
            self._updating = True
            threading.Thread(target=self._update_work, args=(manual, self.count_mark()), daemon=True).start()
            return
        self.check_release(manual)

    @staticmethod
    def count_mark(now=None):
        """(kind, UTC day) when this check is the first of the UTC day, else None. kind is "dm" when it is also the
        first of the UTC month, else "d": a request of its own then carries the version numbers to the site's counting
        address (update/client.py beacon) so the copies in use can be counted. Nothing at all when "Check for updates" is off."""
        s = QgsSettings()
        if not s.value(CHECK_KEY, True, type=bool):
            return None
        day = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d")
        if str(s.value(COUNT_DAY_KEY, "") or "") == day:
            return None
        return ("dm" if str(s.value(COUNT_MONTH_KEY, "") or "") != day[:7] else "d", day)

    @staticmethod
    def running_folder():
        """The folder of the copy of Biruni that runs (the installed one, or an update in the user's folder)."""
        return importlib.import_module(__package__).__path__[0]

    def _update_work(self, manual, count=None):
        from .update import client

        try:
            m = None
            for attempt in (1, 2):   # a slow or dropped line once (a read timeout) is tried again before failing
                try:
                    m = client.check(UPDATE_URL, list(UPDATE_KEYS) or [UPDATE_KEY], VERSION, Qgis.version(),
                                     name=UPDATE_LIST)
                    break
                except (OSError, ConnectionError) as e:   # timeouts and URLError are OSError; a bad signature is not
                    if attempt == 2:
                        raise
                    time.sleep(3)
            if m is None:
                ev = {"kind": "none"}
            elif m.get("installer"):
                ev = {"kind": "installer", "manifest": m}
            elif client.is_bad(m["version"]) and not manual:
                ev = {"kind": "bad", "manifest": m}
            elif client.staged_version() == m["version"]:
                ev = {"kind": "ready", "manifest": m}
            else:
                if manual:
                    self.updateEvent.emit({"kind": "preparing"})
                r = client.stage(m, UPDATE_URL, self.running_folder())
                ev = {"kind": "ready", "manifest": m, "result": r}
        except Exception as e:  # noqa: BLE001 - no network, the list refused, the disk full
            ev = {"kind": "error", "error": str(e)[:200], "net": isinstance(e, (OSError, ConnectionError))}
        ev["manual"] = manual
        ev["count"] = count
        if count and ev["kind"] != "error":
            # the list was read well: say so to the site's counting address, in a request of its own (the list and its
            # files are never asked for with a query). Nothing waits for it, and an error is ignored.
            client.beacon(UPDATE_URL, VERSION, Qgis.version(), count[0], timeout=5)
        self.updateEvent.emit(ev)

    def _on_update(self, ev):
        if ev["kind"] == "preparing":
            self.iface.messageBar().pushInfo(APP_NAME, tr("An update is being prepared…"))
            return
        self._updating = False
        if ev.get("count") and ev["kind"] != "error":   # counted: the next check today carries nothing
            s = QgsSettings()
            s.setValue(COUNT_DAY_KEY, ev["count"][1])
            if ev["count"][0] == "dm":
                s.setValue(COUNT_MONTH_KEY, ev["count"][1][:7])
        if ev["kind"] != "error":
            self._cut = 0
        bar, manual = self.iface.messageBar(), ev.get("manual")
        kind, m = ev["kind"], ev.get("manifest") or {}
        if kind == "none":
            if manual:
                bar.pushSuccess(APP_NAME, tr("{app} is up to date ({v}).").format(app=APP_NAME, v=VERSION))
        elif kind == "error":
            if ev.get("net") and not manual and self._cut < len(AGAIN_S):
                QTimer.singleShot(AGAIN_S[self._cut] * 1000, self._check_again)
                self._cut += 1
            # the technical reason goes to the log (of an automatic check too: it fails without a word otherwise)
            QgsMessageLog.logMessage("update check: " + str(ev.get("error", "")), APP_NAME, Qgis.MessageLevel.Warning)
            if manual:
                # the user reads what to do; one tap tries again
                text = (tr("Could not reach the update server just now. Check the internet connection and try again.")
                        if ev.get("net") else tr("Could not check for updates.") + " " + ev["error"])
                item = bar.createMessage(APP_NAME, bar_text(text))
                b = QPushButton(tr("Try again"))
                b.clicked.connect(lambda: QTimer.singleShot(0, lambda: (bar.popWidget(item), self.check(manual=True))))
                item.layout().addWidget(b)
                bar.pushWidget(item, Qgis.MessageLevel.Warning, 15)
        elif kind == "installer":
            self.check_release(manual)
        elif kind == "bad":
            pass   # it did not start well here: not offered again by itself
        elif kind == "ready" and self._ready_shown != m.get("version"):
            self._ready_shown = m.get("version")
            notes = m.get("notes") or {}
            note = notes.get(i18n.lang()) or notes.get("en") or ""
            text = tr("Biruni {v} is ready: it opens with the next start.").format(v=m.get("version"))
            r = ev.get("result")
            if r and manual:
                text += " " + tr("{n} files changed ({kb} KB downloaded).").format(
                    n=r["downloaded"], kb=max(1, round(r["bytes"] / 1024)))
            if note:
                text += " " + note
            item = bar.createMessage(APP_NAME, bar_text(text))
            if os.environ.get("BIRUNI_LAUNCHER"):
                b = QPushButton(tr("Restart now"))
                b.clicked.connect(lambda: QTimer.singleShot(0, lambda: (bar.popWidget(item), self.restart())))
                item.layout().addWidget(b)
            # nobody asked: it says so once and goes; the update opens with the next start either way
            bar.pushWidget(item, Qgis.MessageLevel.Success, 0 if manual else 12)

    def restart(self):
        """Close Biruni (it asks to save as always) and open it again: the update runs. Nothing opens again if
        closing is cancelled."""
        launcher = os.environ.get("BIRUNI_LAUNCHER")
        if not launcher or not os.path.isfile(launcher):
            return False
        self._restart_with = launcher
        if not getattr(self, "_restart_hooked", False):   # pressed again after a cancelled close: one start only
            self._restart_hooked = True
            QgsApplication.instance().aboutToQuit.connect(self._start_again)
        self.iface.actionExit().trigger()
        # runs only when the program is still there, so when closing was cancelled: a later normal exit must not
        # open Biruni again
        QTimer.singleShot(2000, self._restart_cancelled)
        return True

    def _start_again(self):
        if getattr(self, "_restart_with", None):
            start_launcher(self._restart_with)

    def _restart_cancelled(self):
        self._restart_with = None

    def check_release(self, manual=True):
        """A version that needs the whole program again: the release page on GitHub."""
        if not REPO:
            if manual:
                QMessageBox.information(self.iface.mainWindow(), APP_NAME,
                                        tr("You are using {app} {v}.").format(app=APP_NAME, v=VERSION))
            return
        req = QNetworkRequest(QUrl(f"https://api.github.com/repos/{REPO}/releases/latest"))
        req.setRawHeader(b"Accept", b"application/vnd.github+json")
        req.setRawHeader(b"User-Agent", f"BiruniGIS/{VERSION}".encode())
        self._reply = QgsNetworkAccessManager.instance().get(req)
        self._reply.finished.connect(lambda r=self._reply, m=manual: self._on_release(r, m))

    def _on_release(self, reply, manual):
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                if manual:
                    self.iface.messageBar().pushWarning(APP_NAME, tr("Could not check for updates."))
                return
            info = json.loads(bytes(reply.readAll()).decode("utf-8"))
        except ValueError:
            return
        finally:
            reply.deleteLater()
        self.handle_release(info, manual)

    @staticmethod
    def release_url(info):
        """The page the Download button opens: the release's own address when it is on GitHub, else the project page
        (an address that arrived from the web is never opened as it is)."""
        url = str((info or {}).get("html_url") or "")
        return url if url.startswith("https://github.com/") else HOMEPAGE

    def handle_release(self, info, manual=True):
        tag = info.get("tag_name") or ""
        url = self.release_url(info)
        if not is_newer(tag):
            if manual:
                self.iface.messageBar().pushSuccess(APP_NAME, tr("{app} is up to date ({v}).").format(
                    app=APP_NAME, v=VERSION))
            return False
        if not manual and QgsSettings().value(SKIP_KEY, "") == tag:
            return False
        bar = self.iface.messageBar()
        item = bar.createMessage(APP_NAME, bar_text(tr("A new version is available: {v}").format(v=tag.lstrip("v"))))
        get = QPushButton(tr("Download"))
        get.clicked.connect(lambda: (QDesktopServices.openUrl(QUrl(url)), bar.popWidget(item)))
        skip = QPushButton(tr("Skip this version"))
        skip.clicked.connect(lambda: (QgsSettings().setValue(SKIP_KEY, tag), bar.popWidget(item)))
        item.layout().addWidget(get)
        item.layout().addWidget(skip)
        bar.pushWidget(item, Qgis.MessageLevel.Info, 0)
        return True

    # ---- problem reports ---------------------------------------------------
    def system_info(self):
        prj = QgsProject.instance()
        import qgis.utils

        return {
            "app": f"{APP_NAME} {VERSION}",
            "engine": f"QGIS {Qgis.version()}",
            "python": platform.python_version(),
            "os": f"{platform.system()} {platform.release()} ({platform.version()})",
            "machine": platform.machine(),
            "language": i18n.current_code(),
            "theme": QgsSettings().value("biruni/theme", "system"),
            "preview_sandbox": _preview_sandbox(),
            "plugins": sorted(qgis.utils.active_plugins),
            "project_saved": bool(prj.fileName()),
            "project_crs": prj.crs().authid(),
            "layers": [{"name": lyr.name(), "provider": lyr.providerType(), "valid": lyr.isValid(),
                        "crs": lyr.crs().authid(),
                        "features": row_count.shown(lyr) if hasattr(lyr, "featureCount") else None}
                       for lyr in prj.mapLayers().values()],
        }

    @staticmethod
    def _text_of(path):
        with open(path, "rb") as f:
            return redact(f.read(4_000_000).decode("utf-8", errors="replace"))

    def report_files(self):
        """The names inside the report file, for the dialog and for the check before sending."""
        names = ["description.txt", "system.json", "messages.log"]
        names += ["crashes/" + os.path.basename(p) for p in crashlog.kept_logs()[:3]]
        try:
            where = crashlog.folder()
            names += ["crashes/" + n for n in sorted((n for n in os.listdir(where) if n.startswith("handler-")
                                                      and n.endswith(".txt")), reverse=True)[:3]]
        except OSError:
            pass
        return names

    def write_report(self, path, description=""):
        info = self.system_info()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("description.txt", redact(description or ""))
            z.writestr("system.json", redact(json.dumps(info, ensure_ascii=False, indent=1)))
            z.writestr("messages.log", redact("\n".join(self.log)))
            for p in crashlog.kept_logs()[:3]:  # the sessions that closed by themselves
                try:
                    z.writestr("crashes/" + os.path.basename(p), self._text_of(p))
                except OSError:
                    pass
            # the reports of Biruni's own crash reporter (text only: the memory dumps stay on this computer)
            try:
                where = crashlog.folder()
                names = sorted((n for n in os.listdir(where) if n.startswith("handler-") and n.endswith(".txt")),
                               reverse=True)[:3]
            except OSError:
                names = []
            for n in names:
                try:
                    z.writestr("crashes/" + n, self._text_of(os.path.join(where, n)))
                except OSError:
                    pass
        return path

    def report_problem(self):
        dlg = ReportDialog(self.iface.mainWindow(), self.report_files())
        if run_dialog(dlg) != QDialog.DialogCode.Accepted:
            return None
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        folder = desktop if os.path.isdir(desktop) else os.path.expanduser("~")
        path = os.path.join(folder, f"Biruni-GIS-report-{dt.datetime.now():%Y%m%d-%H%M}.zip")
        self.write_report(path, dlg.text())
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))
        if REPO:
            body = (f"{redact(dlg.text())}\n\n---\n{APP_NAME} {VERSION} · QGIS {Qgis.version()} · {platform.system()} "
                    f"{platform.release()}\n\n" + tr("Please attach the report file: {f}").format(
                        f=os.path.basename(path)))
            title = (redact(dlg.text()).splitlines() or ["Problem report"])[0][:80]
            QDesktopServices.openUrl(QUrl(f"https://github.com/{REPO}/issues/new?title={quote(title)}"
                                          f"&body={quote(body)}"))
        self.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("The report was saved: {p}").format(p=path) + " " +
                                            tr("Open the folder to review before sending.")))
        return path


class ReportDialog(QDialog):
    def __init__(self, parent, files=()):
        super().__init__(parent)
        self.setWindowTitle(tr("Report a problem"))
        self.setMinimumWidth(520)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 14)
        intro = QLabel(tr("Describe what you did and what went wrong. Biruni GIS will save a report file with "
                          "your description, the program version, system details and the recent messages. "
                          "Your data is not included."))
        intro.setWordWrap(True)
        v.addWidget(intro)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText(tr("For example: I clicked Export and nothing happened…"))
        self.edit.setMinimumHeight(140)
        v.addWidget(self.edit)
        self.files_label = QLabel(tr("The report holds these files: {files}. Your name and folder, and anything that "
                                     "looks like a password or key in an address, are hidden in them. Open the folder "
                                     "to review before sending.").format(files=", ".join(files) or "-"))
        self.files_label.setWordWrap(True)
        v.addWidget(self.files_label)
        bb = QDialogButtonBox()
        bb.addButton(tr("Save report"), QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def text(self):
        return self.edit.toPlainText().strip()
