"""What happened when Biruni closed by itself.

A crash of the program's native code (a bad pointer, a broken heap) ends the process at once: no Python
error, no message, nothing on disk. So while Biruni runs:

* ``<settings>/biruni/crash/session.log`` gets the time, the version and every logged message as it comes
  (written through, so the last lines before a crash are there), and Python's ``faulthandler`` writes the
  stack of every thread into the same file when the process is killed by a fatal error;
* ``running-<session>`` marks a session in progress and is held open for as long as it lives; a normal exit
  removes it. Two windows may be open at once: the second one writes its own ``session-<session>.log``.

At the next start a mark that is still there and that nobody holds means that session did not end normally: its
log is kept as ``crash-<time>.log`` (the last 10 are kept), and a message offers to open it. Problem reports
include the kept logs. Nothing is sent anywhere.
"""
import datetime as dt
import faulthandler
import os
import shutil

from qgis.core import Qgis, QgsApplication

from . import instances
from .edit_journal import SESSION
from .i18n import tr
from .version import APP_NAME, VERSION

KEEP = 10
MAX_LOG = 2 * 2**20     # a session log over this size starts again (a long session with many messages)
SHARED_LOG = "session.log"   # the crash reporter (crashhandler\\CrashHandler.cs) reads this name
_state = {"file": None, "mark": None}


def folder():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", "crash")


def kept_logs(where=None):
    """Paths of the logs of sessions that did not end normally, newest first."""
    where = where or folder()
    try:
        names = sorted((n for n in os.listdir(where) if n.startswith("crash-") and n.endswith(".log")),
                       reverse=True)
    except OSError:
        return []
    return [os.path.join(where, n) for n in names]


def _keep(where, log):
    """Put the log of a session that did not end normally aside; returns where, or None."""
    source = os.path.join(where, log)
    try:
        stamp = f"{dt.datetime.fromtimestamp(os.path.getmtime(source)):%Y%m%d-%H%M%S}"
        kept, n = os.path.join(where, f"crash-{stamp}.log"), 1
        while os.path.exists(kept):
            n += 1
            kept = os.path.join(where, f"crash-{stamp}-{n}.log")
        shutil.copy2(source, kept)
        return kept
    except OSError:
        return None


def _look_back(where):
    """(kept logs of the sessions that died, names of the logs that live sessions are writing)."""
    died, busy = [], set()
    try:
        names = os.listdir(where)
    except OSError:
        return died, busy
    for name in names:
        if name != "running" and not name.startswith("running-"):   # "running": the mark of older versions
            continue
        mark, log = os.path.join(where, name), SHARED_LOG
        if name != "running":
            try:
                with open(mark, encoding="utf-8") as m:
                    log = os.path.basename(m.read().strip()) or SHARED_LOG
            except OSError:
                pass
        if instances._is_alive(mark):    # a mark nobody holds is removed by this
            busy.add(log)
        else:
            kept = _keep(where, log)
            if kept:
                died.append(kept)
    for name in names:   # second windows' logs that no session is writing any more
        if name.startswith("session-") and name.endswith(".log") and name not in busy:
            try:
                os.remove(os.path.join(where, name))
            except OSError:
                pass
    return died, busy


def start(where=None):
    """Begin this session's log; returns the kept log of the last session when it did not end normally."""
    where = where or folder()
    os.makedirs(where, exist_ok=True)
    died, busy = _look_back(where)
    for old in kept_logs(where)[KEEP:]:
        try:
            os.remove(old)
        except OSError:
            pass
    name = SHARED_LOG if SHARED_LOG not in busy else f"session-{SESSION[:12]}.log"
    f = open(os.path.join(where, name), "w", encoding="utf-8", buffering=1)  # line-buffered: reaches the disk
    f.write(f"{APP_NAME} {VERSION} · engine {Qgis.version()} · started {dt.datetime.now():%Y-%m-%d %H:%M:%S}\n")
    faulthandler.enable(f, all_threads=True)
    mark = open(os.path.join(where, f"running-{SESSION[:12]}"), "w", encoding="utf-8")   # held until stop()
    mark.write(name)
    mark.flush()
    _state.update(file=f, mark=mark)
    return max(died, key=os.path.getmtime) if died else None


def note(line):
    """Add a line to this session's log."""
    f = _state["file"]
    if f is None:
        return
    try:
        if f.tell() > MAX_LOG:
            f.seek(0)
            f.truncate()
            f.write(f"{APP_NAME} {VERSION} · (log started again: it was long)\n")
        f.write(f"{dt.datetime.now():%H:%M:%S} {line}\n")
    except (OSError, ValueError):
        pass


def stop():
    """A normal exit: the session log stays (it is replaced at the next start) and the mark goes."""
    f = _state["file"]
    if f is None:
        return
    note("ended normally")
    try:
        faulthandler.disable()
    except Exception:  # noqa: BLE001
        pass
    try:
        f.close()
    except OSError:
        pass
    try:
        _state["mark"].close()
        os.remove(_state["mark"].name)
    except OSError:
        pass
    _state.update(file=None, mark=None)


def offer(iface, path):
    """Tell the user that the last session ended by itself, with a button to see what was logged."""
    if iface is None or not path:
        return
    from qgis.PyQt.QtCore import QUrl
    from qgis.PyQt.QtGui import QDesktopServices
    from qgis.PyQt.QtWidgets import QPushButton

    bar = iface.messageBar()
    item = bar.createMessage(APP_NAME, tr("The program closed unexpectedly last time. What happened before it "
                                          "closed was saved; it is added to problem reports."))
    btn = QPushButton(tr("Show the log"))
    btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
    item.layout().addWidget(btn)
    bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)
