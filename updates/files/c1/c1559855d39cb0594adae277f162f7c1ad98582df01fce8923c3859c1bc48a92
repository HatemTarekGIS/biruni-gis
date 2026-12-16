"""«Verify a File»: one button for every check of a file that somebody sent.

A certificate, an area or totals proof, a seal, a date stamp, a copy with hidden fields, a watermark and a signed map
service each have their own check. Whoever receives a file should not need to know which one it carries, so this
window looks at the file, names what it found, and runs the check that already exists for it."""
import json
import os
import sqlite3
from contextlib import closing

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from .i18n import tr

VECTOR = (".gpkg", ".shp", ".geojson", ".json", ".kml", ".dxf", ".csv")
KINDS = {"biruni-fingerprint": "certificate", "biruni-area-proof": "area", "biruni-totals": "totals"}
JSON_LIMIT = 64 * 1024 * 1024
ORDER = ("service", "certificate", "area", "totals", "seal", "stamp", "shared", "mark")
WORDS = {
    "service": ("Signed map service", "Is it signed, and was any file changed after signing?"),
    "certificate": ("Delivery certificate", "Are the layers on the map the ones that were delivered?"),
    "area": ("Area proof", "Is what it says about the area true and complete?"),
    "totals": ("Totals proof", "Are the totals the ones of the certified data?"),
    "seal": ("Seal", "Who sealed it, and was it changed since?"),
    "stamp": ("Date stamp", "On what date did this file already exist?"),
    "shared": ("Copy with hidden fields", "Is everything it shows the original data?"),
    "mark": ("Watermark", "To whom was this copy given?"),
}


def _document(path):
    """The JSON object in the file, or None. Big layers are not read whole just to look at their first key."""
    try:
        if os.path.getsize(path) > JSON_LIMIT:
            return None
        with open(path, "rb") as f:
            d = json.loads(f.read().decode("utf-8-sig"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError, RecursionError):
        return None


def _is_shared(path):
    try:
        with closing(sqlite3.connect("file:" + os.path.abspath(path).replace("\\", "/").replace("%", "%25")
                                     .replace("#", "%23").replace("?", "%3f") + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT 1 FROM sqlite_master WHERE name='biruni_shared'").fetchone() is not None
    except sqlite3.Error:
        return False


def detect(where):
    """The checks that fit a file, a folder or an address, the most telling first. Nothing is opened on the network."""
    from .fingerprint.stamp import SUFFIX
    from .seal.core import SEAL_EXT

    where = str(where or "").strip()
    if where.lower().startswith(("http://", "https://")):
        return ["service"]
    if os.path.isdir(where):
        return ["service"] if os.path.isfile(os.path.join(where, "manifest.json")) else []
    if not os.path.isfile(where):
        return []
    low, found = where.lower(), set()
    if low.endswith(SUFFIX.lower()) or os.path.isfile(where + SUFFIX):
        found.add("stamp")
    if low.endswith(SEAL_EXT.lower()) or os.path.isfile(where + SEAL_EXT):
        found.add("seal")
    if os.path.basename(low) in ("manifest.json", "manifest.sig") and \
            os.path.isfile(os.path.join(os.path.dirname(where), "manifest.sig")):
        return ["service"]
    proof = False
    if low.endswith(".json") and "seal" not in found:
        kind = KINDS.get(str((_document(where) or {}).get("kind")))
        if kind:
            found.add(kind)
            proof = True
    if low.endswith(".gpkg") and _is_shared(where):
        found.add("shared")
    if low.endswith(VECTOR) and not proof and not low.endswith(SEAL_EXT.lower()):
        found.add("mark")
    return [k for k in ORDER if k in found]


def seal_words(path):
    """(text, good) of the seal beside a file; `path` may be the file or its seal."""
    import datetime as dt

    from .seal import core

    if path.lower().endswith(core.SEAL_EXT.lower()):
        path = path[:-len(core.SEAL_EXT)]
    if not os.path.isfile(path):
        return tr("The sealed file itself is not beside its seal: put the two together and try again."), False
    status, d = core.check_file(path)
    if status == core.BAD_SEAL:
        return tr("No readable Biruni seal for this file."), False
    when = dt.datetime.fromtimestamp(d["t"]).strftime("%Y-%m-%d %H:%M")
    office = d["office"] or tr("(no name given)")
    key = tr("Key fingerprint: {fp}").format(fp="⁦" + d["fingerprint"] + "⁩")
    if status == core.UNCHANGED:
        return (tr("Unchanged: the file is byte-for-byte the one sealed on {date} by {office}.").format(
            date=when, office=office) + "\n" + key, True)
    if status == core.CHANGED:
        return (tr("Changed: this is not the file that was sealed (it was changed after sealing, or it is another "
                   "file).") + "\n" + key, False)
    return tr("Signature invalid: the seal was altered or is not genuine. Do not rely on this file."), False


def run_check(plugin, kind, where):
    """Run one check with its own window. -> (text, good) for the seal, which is told in this window; else None."""
    if kind == "seal":
        return seal_words(where)
    if kind == "service":
        from .mapservice.dialog import check_ui
        if os.path.isfile(where):
            where = os.path.dirname(where)
        check_ui(plugin, where)
    elif kind == "certificate":
        from .fingerprint.ui import check_ui
        check_ui(plugin, where)
    elif kind == "area":
        from .fingerprint.proof_ui import verify_ui
        verify_ui(plugin, where)
    elif kind == "totals":
        from .fingerprint.totals_ui import verify_ui
        verify_ui(plugin, where)
    elif kind == "stamp":
        from .fingerprint.stamp_ui import check_ui
        check_ui(plugin, where)
    elif kind == "shared":
        from .fingerprint.disclose_ui import verify_ui
        verify_ui(plugin, where)
    elif kind == "mark":
        from .watermark.ui import who_ui
        dlg = who_ui(plugin)
        if dlg.open_file(where) is not None:
            dlg.find()
    return None


class _Check(QPushButton):
    """One check that fits the file: its name and the question it answers."""

    def __init__(self, kind, slot):
        name, ask = WORDS[kind]
        super().__init__(tr(name))
        self.kind = kind
        self.ask = tr(ask)
        self.setObjectName("Secondary")
        self.setAccessibleDescription(self.ask)
        self.clicked.connect(slot)


class VerifyDialog(QDialog):
    def __init__(self, plugin, parent=None):
        super().__init__(parent)
        self.plugin = plugin
        self.where = ""
        self.setObjectName("BiruniVerify")
        self.setWindowTitle(tr("Verify a File"))
        self.setMinimumWidth(480)
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        lay.addWidget(self._label(tr("Choose the file you received, or drop it here. Biruni finds what it carries: a "
                                     "certificate, a proof, a seal, a date stamp or a watermark."), "Hint"))
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(tr("A file, a folder or the address of a map service"))
        self.edit.returnPressed.connect(self._typed)
        row.addWidget(self.edit, 1)
        row.addWidget(self._button(tr("Choose a File…"), "Primary", self._choose))
        lay.addLayout(row)
        self.box = QFrame()
        self.checks = QVBoxLayout(self.box)
        self.checks.setContentsMargins(0, 0, 0, 0)
        self.checks.setSpacing(8)
        lay.addWidget(self.box)
        self.out = self._label("", "")
        self.out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.out.hide()
        lay.addWidget(self.out)
        lay.addStretch(1)
        foot = QHBoxLayout()
        foot.addWidget(self._button(tr("Number on a Dashboard…"), "Secondary", self._number))
        foot.addStretch(1)
        foot.addWidget(self._button(tr("Close"), "Secondary", self.reject))
        lay.addLayout(foot)
        self.refresh_theme()

    @staticmethod
    def _label(text, name):
        lab = QLabel(text)
        lab.setObjectName(name)
        lab.setWordWrap(True)
        return lab

    @staticmethod
    def _button(text, name, slot):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setAutoDefault(False)
        b.clicked.connect(slot)
        return b

    def refresh_theme(self):
        from .ui_kit.qss import kit_qss
        from .ui_kit.tokens import tokens
        self.setStyleSheet(kit_qss(tokens(self.plugin), "BiruniVerify"))

    def dragEnterEvent(self, ev):  # noqa: N802
        if ev.mimeData().hasUrls() and ev.mimeData().urls()[0].isLocalFile():
            ev.acceptProposedAction()

    def dropEvent(self, ev):  # noqa: N802
        self.look(ev.mimeData().urls()[0].toLocalFile())
        ev.acceptProposedAction()

    def _choose(self):
        from .fingerprint.ui import _dir
        path, _f = QFileDialog.getOpenFileName(self, self.windowTitle(), _dir())
        if path:
            self.look(path)

    def _typed(self):
        self.look(self.edit.text())

    def look(self, where):
        """Name what the file carries; the only check that fits is run at once. -> the kinds found"""
        self.where = str(where or "").strip().strip('"')
        self.edit.setText(self.where)
        while self.checks.count():
            row = self.checks.takeAt(0).widget()
            row.hide()
            row.deleteLater()
        kinds = detect(self.where)
        if not kinds:
            exists = os.path.exists(self.where)
            self.say(tr("This file carries nothing that Biruni can check. If it came with a seal or a stamp, keep both "
                        "files in the same folder.") if exists else tr("This file or folder does not exist."))
            return kinds
        self.say("")
        for kind in kinds:
            row = QFrame()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(12)
            b = _Check(kind, self._run)
            b.setMinimumWidth(170)
            h.addWidget(b)
            h.addWidget(self._label(b.ask, "Hint"), 1)
            self.checks.addWidget(row)
        self._fit()
        if len(kinds) == 1:
            self.run(kinds[0])
        return kinds

    def _run(self):
        self.run(self.sender().kind)

    def run(self, kind):
        self.say("")
        try:
            told = run_check(self.plugin, kind, self.where)
        except Exception as e:  # noqa: BLE001 - a damaged file must not end in an error window
            told = (tr("This file cannot be read.") + f" ({e})", False)
        if told:
            self.say(*told)

    def say(self, text, good=None):
        from .ui_kit.tokens import tokens
        t = tokens(self.plugin)
        self.out.setText(text)
        self.out.setStyleSheet("" if good is None else f"color: {t['success' if good else 'danger']}; font-weight: 600;")
        self.out.setVisible(bool(text))
        self._fit()

    def _fit(self):
        """Grow to what the window holds now; Qt does not do it by itself for texts that wrap."""
        self.box.setVisible(self.checks.count() > 0)
        self.layout().activate()
        self.resize(self.width(), max(self.minimumSizeHint().height(), self.layout().totalHeightForWidth(self.width())))

    def _number(self):
        from .dashboard.dock import seal_check_ui
        seal_check_ui(self.plugin)


def open_ui(plugin, where=None):
    dlg = getattr(plugin, "_verify_dialog", None)
    if dlg is None:
        dlg = plugin._verify_dialog = VerifyDialog(plugin, plugin.iface.mainWindow())
    dlg.refresh_theme()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    if where:
        dlg.look(where)
    return dlg


def close_ui(plugin):
    dlg = getattr(plugin, "_verify_dialog", None)
    if dlg is not None:
        plugin._verify_dialog = None
        dlg.close()
        dlg.deleteLater()
