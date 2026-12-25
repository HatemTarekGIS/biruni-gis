r"""Open a project at once when some of its layers live on a computer that does not answer.

Windows waits 21 seconds for a computer that is off, and the engine asks for each one in turn on the window's thread:
a project with layers on three such computers froze for a minute (qgis/QGIS #33778, #51710). The engine hands every
path it reads to ``QgsPathResolver``; here the computers named in the project are asked all at once, each for at most
``WAIT`` seconds. A path on one that is silent gets the prefix ``offline:``, so the layer is unavailable at once
instead of after the wait. Nothing is lost: the prefix goes away again when the project is written, and "Try again"
connects the layers in place, with their styles.

A computer outside the office that the user never allowed is not asked at all: its layers are kept back in the same
way until the user allows it (see ``strange_hosts``).

Only silence counts as dead. A computer that answers in any way, a shared folder Windows keeps a copy of (Offline
Files) and web folders (``\\server@SSL``) are left to the engine as before.
"""
import ctypes
import html
import os
import re
import socket
import threading
import time
import zipfile
from urllib.parse import quote, unquote

from qgis.core import Qgis, QgsDataProvider, QgsMessageLog, QgsPathResolver, QgsProject
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal
from qgis.PyQt.QtWidgets import QPushButton
from qgis.PyQt.QtXml import QDomDocument

from . import strange_hosts
from .i18n import tr
from .safe_files import UnsafeFile, read_member
from .ui_kit import safe
from .version import APP_NAME
from .safe_text import bar_text

PREFIX = "offline:"
SHUT = PREFIX + "db:"              # before a database's address, written so that no driver finds a server in it
_SHUT = re.compile(r"offline(?::|%3A)db(?::|%3A)([\w.~%-]+)")
_WRITTEN = re.compile(r"offline(?::|%3A)(?=[\\/]|%5C|%2F|[A-Za-z](?::|%3A))")      # some sources are web-encoded
WAIT = 2.6                         # seconds for all computers together while a project opens
WAIT_AGAIN = 8.0                   # "Try again" waits longer: it does not hold the window
KEEP = 120                         # seconds an answer is remembered; silence is forgotten when a project opens
MOST_HOSTS = 64                    # asked at once
_SILENT = {51, 53, 59, 64, 121, 1203, 1222, 1231, 1232}      # Windows: the network or the computer is not there
_INSIDE = ("tsclient", "vmware-host", "vboxsvr", "mac", "psf")   # drives of a remote desktop or a virtual machine
_TAIL = re.compile(r"\||\ssql=")      # after it come filters, whose text may look like a path
_NAME = r"([^\\/:*?\"'<>|\s&;]+)"
# \\host\share anywhere; //host/share only where it cannot be the middle of a web address
_UNC = re.compile(r"\\\\" + _NAME + r"\\+" + _NAME + r"|(?:(?<![:\w/\\])|(?<=file:)|(?<=file://)|(?<=file:///))//"
                  + _NAME + r"/+" + _NAME)
_SOURCE = re.compile(r"<datasource>(.*?)</datasource>", re.S)
_DRIVE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]):[\\/]")


def _mapped(letter):
    r"""``\\host\share`` behind a drive letter, or "". Reads what Windows remembers, never the network."""
    try:
        if ctypes.windll.kernel32.GetDriveTypeW(letter + ":\\") not in (1, 4):      # not connected, or remote
            return ""
        size = ctypes.c_ulong(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ctypes.windll.mpr.WNetGetConnectionW(letter + ":", buf, ctypes.byref(size))
        if buf.value.startswith("\\\\"):
            return buf.value
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Network\\" + letter) as key:
            return str(winreg.QueryValueEx(key, "RemotePath")[0])
    except (OSError, AttributeError):
        return ""


def _local(host):
    return host in ("localhost", "127.0.0.1", ".", "?", "::1", os.environ.get("COMPUTERNAME", "").lower()) \
        or "@" in host or host.startswith("wsl") or host in _INSIDE


def places(text, mapped=_mapped):
    r"""{host: ``\\host\share``} for every other computer named in ``text`` (a path, or a whole project)."""
    out = {}
    text = "\n".join(_TAIL.split(line, maxsplit=1)[0] for line in text.split("\n"))
    if "%5C%5C" in text or "%5c%5c" in text:
        text = unquote(text)

    def add(host, share):
        host = host.lower()
        if not _local(host):
            out.setdefault(host, f"\\\\{host}\\{share}")

    for m in _UNC.finditer(text):
        add(m.group(1) or m.group(3), m.group(2) or m.group(4))
    for letter in {m.group(1).upper() for m in _DRIVE.finditer(text)}:
        m = _UNC.match(mapped(letter))
        if m:
            add(m.group(1) or m.group(3), m.group(2) or m.group(4))
    return out


def _ask(host, share, answer):
    """Two questions at once; ``answer(alive)`` is called by whichever knows. Runs in threads that may be left behind."""
    def door():
        try:
            socket.create_connection((host, 445), timeout=WAIT_AGAIN).close()
            answer(True)
        except ConnectionRefusedError:
            answer(True)                    # it is there
        except (OSError, UnicodeError):
            pass                            # silence: the folder may still open from Windows' own copy

    def folder():
        try:
            os.stat(share + "\\")
            answer(True)
        except OSError as e:
            answer(getattr(e, "winerror", None) not in _SILENT)

    for fn in (door, folder):
        threading.Thread(target=fn, daemon=True, name="biruni-place").start()


class Places:
    """What is known about other computers. Used from any thread."""

    def __init__(self, ask=_ask, wait=WAIT):
        self.ask, self.wait = ask, wait
        self.lock = threading.Lock()
        self.known = {}                     # host -> (alive, until)
        self.late = None                    # called from a thread when a slow computer answers after the wait

    def state(self, host):
        with self.lock:
            alive, until = self.known.get(host, (None, 0))
            return alive if time.monotonic() < until else None

    def put(self, host, alive):
        with self.lock:
            self.known[host] = (alive, time.monotonic() + KEEP)

    def forget(self, hosts):
        with self.lock:
            for h in hosts:
                self.known.pop(h, None)

    def forget_silent(self):
        with self.lock:
            self.known = {h: v for h, v in self.known.items() if v[0]}

    def check(self, found, wait=None):
        """Ask every computer in ``found`` that is not known yet, all together. The set of the silent ones."""
        new = [h for h in found if self.state(h) is None]
        for k in range(0, len(new), MOST_HOSTS):
            self._round({h: found[h] for h in new[k:k + MOST_HOSTS]}, self.wait if wait is None else wait)
        return {h for h in found if self.state(h) is False}

    def _round(self, found, wait):
        got, cond, over = {}, threading.Condition(), []

        def answer_for(host):
            def answer(alive):
                with cond:
                    slow = alive and bool(over) and self.state(host) is False
                    if alive or host not in got:
                        got[host] = alive
                    cond.notify_all()
                if slow:
                    self.put(host, True)
                    if self.late is not None:
                        self.late()
            return answer

        for host, share in found.items():
            self.ask(host, share, answer_for(host))
        with cond:
            cond.wait_for(lambda: len(got) == len(found), wait)
            for host in found:
                self.put(host, got.get(host, False))
            over.append(True)


def project_text(path):
    """The sources of the project's layers, one a line; "" when it is not a plain project file. Only these: another
    address written somewhere in the project is never asked."""
    return "\n".join(_SOURCE.findall(_xml(path)))


PROJECT_LIMIT = 256 * 1024 * 1024     # a project's XML; more than this is not read for addresses


def _xml(path):
    try:
        if path.lower().endswith(".qgz"):
            with zipfile.ZipFile(path) as z:
                name = next((n for n in z.namelist() if n.lower().endswith(".qgs")), "")
                return read_member(z, name, PROJECT_LIMIT, 0).decode("utf-8", "replace") if name else ""
        if path.lower().endswith(".qgs"):
            with open(path, "rb") as f:
                return f.read(PROJECT_LIMIT).decode("utf-8", "replace")
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError, UnsafeFile):
        pass
    return ""


def real(source):
    """A layer's source as it is in the project file."""
    return _WRITTEN.sub("", _SHUT.sub(lambda m: unquote(m.group(1)), source))


_EMPTIED = ("delimitedtext", "postgres", "mssql", "oracle", "hana", "postgresraster")


def held_source(layer):
    """The source of a layer that was kept back, "" for any other layer."""
    if _WRITTEN.search(layer.source()) or _SHUT.search(layer.source()):
        return real(layer.source())
    if not layer.isValid() and layer.providerType() in _EMPTIED:     # these empty an address they cannot read
        m = _SOURCE.search(layer.originalXmlProperties())
        src = real(html.unescape(m.group(1))) if m else ""
        return src if places(src) or strange_hosts.strange(src, layer.project().fileName() if layer.project() else "") \
            else ""
    return ""


def keep_originals(project):
    """A database layer that was kept back has an empty address, and a save writes the project from the copy of the
    layer the engine kept. From a project another tool wrote it can keep none, and gives the layer a new id: that copy
    is then taken from the project file, or a save would lose the address."""
    bare = [lyr for lyr in project.mapLayers().values() if not lyr.isValid() and lyr.providerType() in _EMPTIED
            and not lyr.originalXmlProperties()]
    if not bare:
        return
    doc = QDomDocument()
    if not doc.setContent(_xml(project.fileName())):
        return
    nodes, by_id, by_name = doc.elementsByTagName("maplayer"), {}, {}
    for k in range(nodes.count()):
        node = nodes.at(k)
        text = [node.firstChildElement(t).text() for t in ("id", "layername", "provider")]
        by_id[text[0]] = node
        by_name.setdefault(tuple(text[1:]), []).append(node)
    for lyr in bare:
        node = by_id.get(lyr.id())
        if node is None:
            same = by_name.get((lyr.name(), lyr.providerType()), [])
            node = same.pop(0) if same else None
        if node is None:
            continue
        one = QDomDocument()
        top = one.appendChild(one.importNode(node, True))
        name = top.firstChildElement("id").firstChild()
        if not name.isNull():
            name.setNodeValue(lyr.id())
        lyr.setOriginalXmlProperties(one.toString())


class DeadPlaces(QObject):
    answered = pyqtSignal()                 # from a thread: a slow computer is there after all

    def __init__(self, iface=None, project=None, known=None):
        super().__init__()
        self.iface = iface
        self.project = project or QgsProject.instance()
        self.known = known or Places()
        self.read_for = None                # the project file whose computers were asked
        self.ids = None
        self.said = []                      # what was shown, for the tests
        self._again = None
        self._shown = {}                    # the messages that are out now, by kind
        self.strangers = set()              # computers kept back since the project began to open
        self.known.late = self.answered.emit
        self.answered.connect(self._connect_slow)

    def install(self):
        self.ids = (QgsPathResolver.setPathPreprocessor(self.on_read), QgsPathResolver.setPathWriter(self.on_write))
        self.project.readProject.connect(self._read)
        self.project.cleared.connect(self._cleared)

    def uninstall(self):
        self.known.late = None
        if self.ids:
            QgsPathResolver.removePathPreprocessor(self.ids[0])
            QgsPathResolver.removePathWriter(self.ids[1])
            self.ids = None
        for sig, slot in ((self.project.readProject, self._read), (self.project.cleared, self._cleared)):
            try:
                sig.disconnect(slot)
            except TypeError:
                pass

    # ---- called by the engine for every path ---------------------------------------------------------------------
    def on_read(self, path):
        try:
            if _WRITTEN.match(path) or _SHUT.match(path):     # saved by a copy of Biruni that stopped half way
                path = real(path)
            strangers = strange_hosts.strange(path, self.project.fileName()) if len(path) > 3 else ()
            if strangers:                       # not contacted in any way, not even to see whether they are on
                self.strangers |= strangers
                return SHUT + quote(path, safe="") if strange_hosts.database(path) else PREFIX + path
            found = places(path) if len(path) > 3 else None
            if not found:
                return path
            if any(self.known.state(h) is None for h in found):
                every = dict(found)
                name = self.project.fileName()
                if name and name != self.read_for:       # the others in the same project: one wait for all of them
                    self.read_for = name
                    every = {**{h: s for h, s in places(project_text(name)).items()
                                if not strange_hosts.strange(s, name)}, **found}
                self.known.check(every)
            return PREFIX + path if any(self.known.state(h) is False for h in found) else path
        except Exception:  # noqa: BLE001 - the engine calls this: an error would stop the project from opening
            return path

    def on_write(self, path):
        return real(path)

    # ---- after a project is open -----------------------------------------------------------------------------------
    def waiting(self):
        return [lyr for lyr in self.project.mapLayers().values() if held_source(lyr)]

    def _cleared(self):
        self.read_for = None
        self.strangers.clear()
        self.known.forget_silent()

    def _read(self, *_):
        try:
            self.read_for = None
            QTimer.singleShot(0, self._tell)
            keep_originals(self.project)
        except Exception:  # noqa: BLE001 - a slot that raises takes the program down
            pass

    def _strange(self, layer):
        return strange_hosts.strange(held_source(layer), self.project.fileName())

    def _ask_about_strangers(self):
        """Computers outside the office that this file names: say so, and let the user allow them."""
        hosts = sorted(self.strangers - strange_hosts.allowed())
        if not hosts:
            return
        names = ", ".join("\u2066" + h + "\u2069" for h in hosts[:3]) + (" …" if len(hosts) > 3 else "")
        self._show(tr("This file uses data on a computer outside your network: {h}. Biruni did not contact it, because "
                      "Windows may send it your sign-in. Allow it only if you know it.").format(h=names),
                   Qgis.MessageLevel.Warning, [(tr("Allow"), lambda *_: self.allow(hosts))], kind="strangers")

    def _ask_now(self):
        try:
            self._ask_about_strangers()
        except Exception:  # noqa: BLE001 - a slot that raises takes the program down
            self._log()

    def allow(self, hosts):
        """The user knows these computers: remembered, and their layers are connected."""
        try:
            mine = [(lyr, held_source(lyr)) for lyr in self.waiting() if self._strange(lyr) & set(hosts)]
            others = self.strangers & set(hosts) - {h for _l, src in mine for h in strange_hosts.named(src)}
            strange_hosts.allow(hosts)
            self.strangers -= set(hosts)
            for lyr, src in mine:
                if strange_hosts.database(src):         # a database has no shared folder to ask for first
                    self._connect(lyr, src)
            if others:      # a picture, a symbol, a layer of an imported file: read once, while the file opens
                self._show(tr("Allowed. Open or import the file again to load what it keeps on {h}.").format(
                    h=", ".join("\u2066" + h + "\u2069" for h in sorted(others)[:3])), Qgis.MessageLevel.Info, [],
                    kind="strangers")
            if self.waiting():
                self.try_again()
        except Exception:  # noqa: BLE001 - a slot that raises takes the program down
            self._log()

    def _connect(self, lyr, src):
        options = QgsDataProvider.ProviderOptions()
        options.transformContext = self.project.transformContext()
        lyr.setDataSource(src, lyr.name(), lyr.providerType(), options)
        lyr.triggerRepaint()

    def _tell(self, again=False):
        try:
            if not again:
                self._ask_about_strangers()
            layers = [lyr for lyr in self.waiting() if not self._strange(lyr)]
            if not layers:
                return
            hosts = sorted({h for lyr in layers for h in places(held_source(lyr))})
            names = ", ".join(hosts[:3]) + (" …" if len(hosts) > 3 else "")
            text = tr("{n} layer(s) are not available: {h} did not answer. The project keeps their places and styles.")
            if again:
                text = tr("Still no answer from {h}: {n} layer(s) are not available. Check the network or the VPN.")
            self._show(text.format(n=len(layers), h=names), Qgis.MessageLevel.Warning,
                       [(tr("Try again"), self.try_again)])
        except Exception:  # noqa: BLE001
            self._log()

    def try_again(self, *_checked):
        """Ask once more, off the window's thread, then connect the layers whose computer answers."""
        if self._again is not None:
            return
        found = {}
        for lyr in self.waiting():
            if not self._strange(lyr):
                found.update(places(held_source(lyr)))
        self.known.forget(found)
        done = threading.Event()

        def work():
            try:
                self.known.check(found, WAIT_AGAIN)
            finally:
                done.set()

        threading.Thread(target=work, daemon=True, name="biruni-places").start()
        self._again = timer = QTimer(self)

        def look():
            if done.is_set():
                timer.stop()
                timer.deleteLater()
                self._again = None
                self._connect_again()

        timer.timeout.connect(look)
        timer.start(100)

    def _connect_slow(self):
        self._connect_again(quiet=True)

    def _connect_again(self, quiet=False):
        try:
            n = 0
            for lyr in self.waiting():
                src = held_source(lyr)
                if self._strange(lyr) or any(self.known.state(h) is not True for h in places(src)):
                    continue
                self._connect(lyr, src)
                n += 1
            if any(not self._strange(lyr) for lyr in self.waiting()):
                if n or not quiet:
                    self._tell(again=True)
            elif n:
                self._show(tr("{n} layer(s) are connected again.").format(n=n), Qgis.MessageLevel.Success, [], 6)
        except Exception:  # noqa: BLE001
            self._log()

    def _show(self, text, level, buttons, seconds=0, kind="silent"):
        self.said.append(text)
        if self.iface is None:
            return
        bar = self.iface.messageBar()
        old = self._shown.get(kind)
        if old is not None and safe.alive(old):
            bar.popWidget(old)
        item = self._shown[kind] = bar.createMessage(APP_NAME, bar_text(text))
        for label, slot in buttons:
            b = QPushButton(label)
            b.clicked.connect(slot)
            b.clicked.connect(item.dismiss)
            item.layout().addWidget(b)
        bar.pushWidget(item, level, seconds)

    @staticmethod
    def _log():
        import traceback

        QgsMessageLog.logMessage(traceback.format_exc(), APP_NAME, Qgis.MessageLevel.Critical)


_instance = None


def install(plugin):
    global _instance
    if _instance is None:
        _instance = DeadPlaces(plugin.iface)
        _instance.install()


def kept_back(hosts):
    """Another reader of received files (ArcGIS projects) left these computers alone: the user is asked as for a
    project."""
    if _instance is not None:
        _instance.strangers |= set(hosts)
        QTimer.singleShot(0, _instance._ask_now)


def uninstall():
    global _instance
    if _instance is not None:
        _instance.uninstall()
        _instance = None
