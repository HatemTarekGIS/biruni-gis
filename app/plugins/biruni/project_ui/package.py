"""Package project: what the ZIP will hold before it is made, and the window that shows it being made."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QApplication, QCheckBox, QProgressBar, QVBoxLayout, QWidget

from .. import project_package as pkg
from ..i18n import tr
from ..ui_kit.banner import Banner
from ..ui_kit.draw import ElidedLabel
from .base import Finding, KitDialog, button, label, names_text
from .when import size_text


class PackageDialog(KitDialog):
    """``PackageDialog(parent, scan, layers, folder, dirty, editing, plugin)``. ``lines()`` is what the summary says,
    ``include_photos()`` and ``save_first()`` are the two choices."""

    def __init__(self, parent, sc, layers, folder, dirty=False, editing=0, plugin=None):
        super().__init__(plugin, "BiruniPackage", tr("Package project"), "file-zip", "", parent, width=580)
        self.sc, self.layers, self.folder = sc, layers, folder
        self.hint(tr("The ZIP is made from a temporary copy of the project: the project that is open is not "
                     "changed. This is what it will contain."))
        self.section(tr("What goes into the ZIP"))
        self.rows_box = QWidget()
        self.rows_box.setObjectName("PlainBody")
        self.rows = QVBoxLayout(self.rows_box)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(0)
        self.body.addWidget(self.rows_box)
        self.photos = None
        if sc.field:
            self.section(tr("Field photos"))
            self.photos = QCheckBox(tr("Include the field photos ({n} photos, {size})").format(
                n=sc.field_photo_count(), size=size_text(sc.field_bytes)))
            self.body.addWidget(self.photos)
            self.body.addWidget(label(tr("Only the photos, their layer and their log. The team's keys, consent "
                                         "records and device lists are never included."), "Hint"))
            self.photos.toggled.connect(self.refresh)
        self.save = None
        if dirty:
            self.save = QCheckBox(tr("Save the project first, so that the ZIP has my latest changes"))
            self.save.setChecked(True)
            self.body.addWidget(self.save)
        if editing:
            self.body.addWidget(Banner("warning", tr("{n} layers are being edited: save their edits first, or the "
                                                     "ZIP will not have them.").format(n=editing)))
        self.go = button(tr("Create the ZIP"), "Primary", self.accept)
        self.foot(end=[button(tr("Cancel"), "Secondary", self.reject), self.go])
        self.refresh()
        self.finish()

    def include_photos(self):
        return bool(self.photos is not None and self.photos.isChecked())

    def save_first(self):
        return bool(self.save is not None and self.save.isChecked())

    def items(self):
        """[(level, text)] of the summary: what travels, and what does not."""
        include = self.include_photos()
        sc = self.sc
        plans = pkg.plan_layers(self.layers, self.folder, sc.excluded(include))
        files = sc.files(include)
        out = [("ok", tr("Project files: {n} ({size})").format(
            n=len(files), size=size_text(sum(e.size for e in files))))]
        copy = [p for p in plans if p.action.startswith("copy")]
        if copy:
            out.append(("info", tr("Data copied in from outside the project: {names} ({size})").format(
                names=names_text([p.name for p in copy], 99), size=size_text(sum(p.size() for p in copy)))))
        stay = [p for p in plans if p.action in ("external", "live")]
        if stay:
            out.append(("warn", tr("Stay where they are and will not open on another computer: {names}").format(
                names=names_text([p.name for p in stay], 99))))
        dropped = [p for p in plans if p.action == "drop"]
        if dropped:
            out.append(("warn", tr("Left out, because their data is not in the package: {names}").format(
                names=names_text([p.name for p in dropped], 99))))
        out.append(("info", tr("Never included: the field team's keys, consent records and device lists, and the "
                               "project's version history.")))
        return out

    def lines(self):
        return [text for _level, text in self.items()]

    def refresh(self, *_):
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        for level, text in self.items():
            self.rows.addWidget(Finding("", level, text, bold=False))
        if self.isVisible():
            self.fit()


class _PackingDialog(KitDialog):
    """Escape and the close button stop the packaging: a hidden window would let it go on unseen."""

    on_stop = None

    def reject(self):
        if self.on_stop is not None:
            self.on_stop()      # the window stays until the work has stopped
        else:
            super().reject()


class ProgressWindow(pkg.Progress):
    """The window of a ZIP being made, with a Cancel button. It follows ``pkg.Progress``: ``update``, ``cancelled``."""

    def __init__(self, parent, plugin=None):
        self._cancel = False
        self._text = None
        self.dlg = _PackingDialog(plugin, "BiruniPackaging", tr("Package project"), "file-zip", "", parent, width=460)
        dlg = self.dlg
        dlg.setWindowModality(Qt.WindowModality.WindowModal)
        self.line = ElidedLabel(tr("Preparing the package…"))
        dlg.body.addWidget(self.line)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        dlg.body.addWidget(self.bar)
        self.stop = button(tr("Cancel"), "Secondary", self._on_cancel)
        dlg.foot(end=[self.stop])
        dlg.finish()
        dlg.on_stop = self._on_cancel
        dlg.show()

    def _on_cancel(self, _checked=False):
        self._cancel = True
        self.stop.setEnabled(False)
        self.line.set_full_text(tr("Cancelling…"))

    def update(self, done, total, text=""):
        if text and text != self._text and not self._cancel:
            self._text = text
            self.line.set_full_text(text)
        self.bar.setValue(min(99, int(100 * done / max(total, 1))))
        QApplication.processEvents()

    def cancelled(self):
        return self._cancel

    def close(self):
        self.dlg.on_stop = None
        self.dlg.release()
        self.dlg.close()
        self.dlg.deleteLater()
