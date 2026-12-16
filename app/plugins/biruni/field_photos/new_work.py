"""«Start new work» in Field Photos: a fresh photo folder and layer for this project, while the old ones stay whole.

Also the question before the QR code is replaced: go on with the same photos, or start new work? Phones that still
hold photos under the old code cannot send them afterwards, so the number that waits is told first."""
import os
import re
import shutil

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                                 QVBoxLayout)

from ..i18n import tr
from ..project import free_name
from .server import BLOCKED_NAME, DEVICES_NAME, SURVEYOR_KEYS_NAME

BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f\u200e\u200f\u202a-\u202e\u2066-\u2069]')


def clean_name(name):
    """A name that Windows takes as part of a folder's name."""
    return " ".join(BAD.sub(" ", str(name or "")).split())[:60].strip(" .")


def plan(old_folder, name):
    """{"name", "folder"}: where the new work goes, beside the old folder and never onto an existing one."""
    name = clean_name(name)
    parent = os.path.dirname(os.path.normpath(old_folder))
    return {"name": name, "folder": os.path.join(parent, free_name(parent, f"Field photos - {name}")) if name else ""}


def carry(old, new, codes=True, jobs=True):
    """Copy what the new work keeps from the old one; nothing is moved or deleted. -> names copied.
    A phone that was blocked stays blocked in every case."""
    os.makedirs(new, exist_ok=True)
    done = []
    for name in (BLOCKED_NAME,) + ((SURVEYOR_KEYS_NAME, DEVICES_NAME) if codes else ()):
        src = os.path.join(old, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(new, name))
            done.append(name)
    src, dst = os.path.join(old, "jobs"), os.path.join(new, "jobs")
    if jobs and os.path.isdir(src) and not os.path.exists(dst):
        shutil.copytree(src, dst)
        done.append("jobs")
    return done


def waiting(rows):
    """(photos, phones) that had not fully arrived when the phones last reported; (0, 0) when none reported any."""
    per = [sum(r["q"][:3]) for r in rows if isinstance(r.get("q"), list)]
    per = [n for n in per if n > 0]
    return sum(per), len(per)


def waiting_text(rows):
    n, k = waiting(rows)
    if n:
        return tr("Photos still waiting on phones under the old code: {n} (phones: {k}). Receive them first, or they "
                  "will not arrive.").format(n=n, k=k)
    return tr("Photos may still be waiting on phones under the old code. Receive them first, or they will not arrive.")


def _root(dialog, plugin, title):
    from ..ui_kit.qss import kit_qss
    from ..ui_kit.tokens import tokens

    t = tokens(plugin)
    dialog.setObjectName("BiruniNewWork")
    dialog.setWindowTitle(title)
    dialog.setStyleSheet(kit_qss(t, "BiruniNewWork"))
    dialog.setMinimumWidth(440)
    lay = QVBoxLayout(dialog)
    lay.setContentsMargins(18, 16, 18, 16)
    lay.setSpacing(10)
    return lay


def _label(text, name=""):
    lab = QLabel(text)
    lab.setObjectName(name)
    lab.setWordWrap(True)
    return lab


def _button(text, name, slot):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setAutoDefault(name == "Primary")
    b.clicked.connect(slot)
    return b


class NewWorkDialog(QDialog):
    def __init__(self, plugin, old_folder, rows=(), new_code=False, parent=None):
        super().__init__(parent)
        self.old, self.rows = old_folder, list(rows)
        lay = _root(self, plugin, tr("Start new work"))
        lay.addWidget(_label(tr("A new photo folder and a new layer are made. Nothing is deleted."), "Hint"))
        lay.addWidget(_label(tr("Name of the new work"), "Section"))
        self.name = QLineEdit()
        self.name.setMaxLength(60)
        self.name.textChanged.connect(self._named)
        lay.addWidget(self.name)
        self.where = _label("", "Hint")
        self.where.setMinimumHeight(self.where.fontMetrics().height() * 2 + 4)
        self.where.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeading)
        lay.addWidget(self.where)
        lay.addWidget(_label(tr("Keep from the previous work"), "Section"))
        self.codes = QCheckBox(tr("Field members and their personal codes"))
        self.jobs = QCheckBox(tr("Jobs"))
        self.layer = QCheckBox(tr("The previous layer stays in the map"))
        for box in (self.codes, self.jobs, self.layer):
            box.setChecked(True)
            lay.addWidget(box)
        lay.addWidget(_label(tr("Templates are available in every work."), "Hint"))
        self.fresh = QCheckBox(tr("Replace the QR code as well"))
        self.fresh.toggled.connect(self._fresh)
        lay.addWidget(self.fresh)
        from ..ui_kit.banner import Banner

        self.warn = Banner("warning", waiting_text(self.rows))
        lay.addWidget(self.warn)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(_button(tr("Cancel"), "Secondary", self.reject))
        self.go = _button(tr("Start new work"), "Primary", self.accept)
        row.addWidget(self.go)
        lay.addLayout(row)
        self.fresh.setChecked(new_code)
        self._fresh(new_code)
        self._named("")

    def _fresh(self, on):
        self.warn.setVisible(bool(on) or waiting(self.rows)[0] > 0)

    def _named(self, _text):
        p = plan(self.old, self.name.text())
        self.go.setEnabled(bool(p["name"]))
        self.where.setText("\u2066" + p["folder"].replace("\\", "\\\u200b") + "\u2069" if p["folder"] else "")

    def answer(self):
        return dict(plan(self.old, self.name.text()), codes=self.codes.isChecked(), jobs=self.jobs.isChecked(),
                    keep_layer=self.layer.isChecked(), new_code=self.fresh.isChecked())


class ReplaceCodeDialog(QDialog):
    """Before the QR code is replaced. `choice`: "", "same" or "new"."""

    def __init__(self, plugin, rows=(), extra="", parent=None):
        super().__init__(parent)
        from ..ui_kit.banner import Banner

        self.choice = ""
        lay = _root(self, plugin, tr("Replace QR code"))
        lay.addWidget(_label(tr("Phones that scanned the old code can no longer send to this computer. They scan the new "
                                "one once.")))
        lay.addWidget(Banner("warning", waiting_text(rows)))
        if extra:
            lay.addWidget(_label(extra))
        lay.addWidget(_label(tr("And the photos?"), "Section"))
        lay.addWidget(_label(tr("Continue: new photos join the same folder and layer. New work: they get their own."), "Hint"))
        row = QHBoxLayout()
        row.addWidget(_button(tr("Cancel"), "Secondary", self.reject))
        row.addStretch(1)
        row.addWidget(_button(tr("Start new work"), "Secondary", self._new))
        row.addWidget(_button(tr("Continue with the same photos"), "Primary", self._same))
        lay.addLayout(row)

    def _new(self):
        self.choice = "new"
        self.accept()

    def _same(self):
        self.choice = "same"
        self.accept()


def apply(folder, answer):
    """Make the new work's folder and layer and bind them to this project. -> the new layer."""
    from qgis.core import QgsProject

    from . import folders
    from .dock import open_layer

    old_key, project = os.path.normcase(os.path.normpath(folder)), QgsProject.instance()
    carry(folder, answer["folder"], answer["codes"], answer["jobs"])
    layer = open_layer(answer["folder"])
    layer.setName(f"{tr('Field photos')} - {answer['name']}")
    folders.set_folder(answer["folder"], project)
    if not answer["keep_layer"]:
        gone = [lid for lid, lyr in project.mapLayers().items()
                if os.path.normcase(os.path.normpath(os.path.dirname(lyr.source().split("|")[0]))) == old_key]
        project.removeMapLayers(gone)
    return layer


def start(dock, new_code=False):
    """The button of the panel. -> True when the new work was made."""
    from qgis.core import QgsSettings

    if dock.server is not None:
        return False
    old = dock._folder()
    dlg = NewWorkDialog(dock.plugin, old, dock._get_presence().rows(), new_code, dock)
    if dlg.exec() != QDialog.DialogCode.Accepted:
        return False
    answer = dlg.answer()
    try:
        dock.layer = apply(old, answer)
    except (OSError, shutil.Error) as e:
        dock._say(tr("It could not be done: {e}").format(e=e), "warn", 12)
        return False
    if answer["new_code"]:
        from .bridge import load_key

        load_key(QgsSettings(), fresh=True)
    dock.after_folder_change()
    dock._say(tr("New work started: {name}. Save the project to keep it.").format(name=answer["name"]), "ok", 10)
    return True
