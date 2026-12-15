"""The Publish My Map window: choose what is published, save the map file, share its link."""
import os

from qgis.core import QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                                 QLabel, QLineEdit, QMessageBox, QProgressDialog, QPushButton, QScrollArea, QTreeWidget,
                                 QTreeWidgetItem, QVBoxLayout, QWidget)

from ..i18n import tr
from ..version import APP_NAME
from . import build, maps, pack

ROLE = Qt.ItemDataRole.UserRole


class PublishMapDialog(QDialog):
    def __init__(self, plugin, parent=None):
        from ..share.widgets import project_name

        super().__init__(parent)
        self.plugin = plugin
        self.map = maps.load()
        self.saved_path = self.link = ""
        self.setWindowTitle(tr("Publish My Map"))
        self.resize(620, 720)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 12)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        area.setWidget(body)
        outer.addWidget(area, 1)
        v = QVBoxLayout(body)
        v.setContentsMargins(22, 18, 22, 10)
        v.setSpacing(10)
        v.addWidget(self._text(tr(
            "Makes one encrypted file of your map. Send the file and its link: the map opens in any browser, on a "
            "phone or a computer, while your computer is off. Only those who have the link can open it.")))
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        self.title = QLineEdit(self.map["title"] or project_name())
        self.title.setMaxLength(120)
        self.by = QLineEdit(self.map["by"])
        self.by.setMaxLength(80)
        self.by.setPlaceholderText(tr("Optional: your name or your office"))
        form.addRow(tr("Map title"), self.title)
        form.addRow(tr("Published by"), self.by)
        v.addLayout(form)
        v.addWidget(self._text(tr(
            "Choose the layers, and the columns readers may see. Columns that look personal are not chosen. Only what "
            "is chosen goes into the file.")))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(230)
        self.tree.setAccessibleName(tr("Layers and columns to publish"))
        v.addWidget(self.tree, 1)
        self.warn = self._text("")
        self.warn.setObjectName("PubMapWarning")
        v.addWidget(self.warn)
        self._fill()
        self.tree.itemChanged.connect(self._changed)
        self.result_box = QWidget()
        rv = QVBoxLayout(self.result_box)
        rv.setContentsMargins(0, 4, 0, 0)
        self.done = self._text("")
        rv.addWidget(self.done)
        row = QHBoxLayout()
        self.qr = QLabel()
        self.qr.setAccessibleName(tr("QR code of the link"))
        row.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignTop)
        col = QVBoxLayout()
        col.addWidget(self._text(tr(
            "Send the file and the link to each reader. The link is the key of the map: send it only to people who "
            "may see it, best through a different way than the file.")))
        self.copy_btn = QPushButton(tr("Copy the link"))
        self.folder_btn = QPushButton(tr("Show the file in its folder"))
        self.open_btn = QPushButton(tr("Open the page"))
        for b in (self.copy_btn, self.folder_btn, self.open_btn):
            col.addWidget(b)
        col.addStretch(1)
        row.addLayout(col, 1)
        rv.addLayout(row)
        self.result_box.setVisible(False)
        v.addWidget(self.result_box)
        self.copy_btn.clicked.connect(self.copy)
        self.folder_btn.clicked.connect(
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.saved_path))))
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.link)))
        bb = QDialogButtonBox()
        bb.setContentsMargins(22, 0, 22, 0)
        self.ok = bb.addButton(tr("Save the map file…"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.renew = bb.addButton(tr("Start a new link"), QDialogButtonBox.ButtonRole.ActionRole)
        self.renew.setToolTip(tr("The next file gets a new link. Files you sent before still open with the old link."))
        bb.addButton(QDialogButtonBox.StandardButton.Close)
        bb.accepted.connect(self.run)
        bb.rejected.connect(self.reject)
        self.renew.clicked.connect(self.new_link)
        outer.addWidget(bb)
        self._changed()

    def _text(self, t):
        w = QLabel(t)
        w.setWordWrap(True)
        return w

    # ---- what is published ----
    def _fill(self):
        on, off = Qt.CheckState.Checked, Qt.CheckState.Unchecked
        root, kept = QgsProject.instance().layerTreeRoot(), self.map["fields"]
        for lyr in root.layerOrder():
            if not isinstance(lyr, QgsVectorLayer) or not lyr.isValid() or not lyr.isSpatial():
                continue
            node = root.findLayer(lyr.id())
            it = QTreeWidgetItem([lyr.name()])
            it.setData(0, ROLE, lyr.id())
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            chosen = kept.get(lyr.id())
            it.setCheckState(0, on if (chosen is not None or (not kept and (node is None or node.isVisible()))) else off)
            for f in build.fields_of(lyr):
                text = f["title"] + ("  (" + tr("may hold personal data") + ")" if f["personal"] else "")
                ch = QTreeWidgetItem([text])
                ch.setData(0, ROLE, f["name"])
                ch.setData(0, ROLE + 1, f["personal"])
                ch.setFlags(ch.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                ch.setCheckState(0, on if (f["name"] in chosen if chosen is not None else not f["personal"]) else off)
                it.addChild(ch)
            self.tree.addTopLevelItem(it)
        if self.tree.topLevelItemCount() == 1:
            self.tree.topLevelItem(0).setExpanded(True)

    def chosen(self):
        """-> ([layers], {layer id: [columns]}, how many chosen columns look personal)"""
        layers, fields, personal, on = [], {}, 0, Qt.CheckState.Checked
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            lyr = QgsProject.instance().mapLayer(it.data(0, ROLE))
            if it.checkState(0) != on or lyr is None:
                continue
            cols = [it.child(k) for k in range(it.childCount()) if it.child(k).checkState(0) == on]
            personal += sum(bool(c.data(0, ROLE + 1)) for c in cols)
            layers.append(lyr)
            fields[lyr.id()] = [c.data(0, ROLE) for c in cols]
        return layers, fields, personal

    def _changed(self, *_a):
        layers, _f, personal = self.chosen()
        self.warn.setText(tr("Columns chosen that may hold personal data: {n}. Publish them only if you may.")
                          .format(n=personal) if personal else "")
        self.warn.setVisible(bool(personal))
        self.ok.setEnabled(bool(layers))

    # ---- making the file ----
    def run(self, path=None, quiet=False):
        from ..share.widgets import default_path

        if path is None:
            path, _f = QFileDialog.getSaveFileName(self, tr("Save the map file"), default_path(
                self.title.text().strip(), ".bmap"), tr("Biruni map") + " (*.bmap)")
            if not path:
                return None
        if not path.lower().endswith(".bmap"):
            path += ".bmap"
        layers, fields, _p = self.chosen()
        prog = None
        if not quiet:
            prog = QProgressDialog(tr("Making the map file…"), "", 0, 100, self)
            prog.setCancelButton(None)
            prog.setMinimumDuration(0)
            prog.setWindowTitle(tr("Publish My Map"))

        def say(pct, text=""):
            if prog is not None:
                prog.setValue(pct)
                prog.setLabelText(text or tr("Making the map file…"))
                QApplication.processEvents()

        rev = self.map["rev"] + 1
        try:
            r = build.build(layers, fields, self.title.text(), self.map["key"], self.map["id"], rev,
                            by=self.by.text(), progress=say)
            tmp = path + ".part"
            with open(tmp, "wb") as f:
                f.write(r["data"])
            os.replace(tmp, path)
        except Exception as e:  # noqa: BLE001 - shown to the user
            if prog is not None:
                prog.close()
            if not quiet:
                QMessageBox.warning(self, APP_NAME, tr("The map file was not made: {e}").format(e=e))
            return None
        if prog is not None:
            prog.close()
        self.map.update(rev=rev, fields=fields, title=self.title.text().strip(), by=self.by.text().strip())
        kept = maps.save(self.map)
        self.saved_path, self.link = path, pack.link(self.map["key"], r["pub"])
        lines = [tr("Saved: {file} ({size} MB)").format(file="\u2068" + os.path.basename(path) + "\u2069",
                                                        size=max(0.1, round(r["size"] / 1e6, 1)))]
        if not kept:
            lines.append(tr("Save the project to keep this link for the next versions of the map."))
        self.done.setText("\n".join(lines + r["warnings"]))
        self._show_qr()
        self.result_box.setVisible(True)
        act = getattr(self.plugin, "activity", None)
        if act is not None:
            try:
                act.log("share", "publish_map", self.title.text().strip(), "", len(layers), path)
            except Exception:  # noqa: BLE001 - the log never stops a publish
                pass
        return r

    def _show_qr(self):
        from ..gps.browser import qr_png
        from ..vendor import ensure_vendor

        ensure_vendor()
        pm = QPixmap()
        pm.loadFromData(qr_png(self.link, 4))
        self.qr.setPixmap(pm)
        self.qr.setMinimumSize(pm.size())

    def copy(self):
        QApplication.clipboard().setText(self.link)
        self.copy_btn.setText(tr("Copied"))

    def new_link(self):
        if QMessageBox.question(self, APP_NAME, tr(
                "The next file will have a new link. Files you sent before still open with the old link. "
                "Continue?")) != QMessageBox.StandardButton.Yes:
            return
        self.reset_link()

    def reset_link(self):
        fresh = maps.new()
        self.map.update(id=fresh["id"], key=fresh["key"], rev=0)
        maps.save(self.map)
        self.link = ""
        self.result_box.setVisible(False)
        self.copy_btn.setText(tr("Copy the link"))


def open_dialog(plugin):
    """-> the window (kept on the plugin so it is not collected)"""
    win = None
    try:
        win = getattr(plugin, "iface", plugin).mainWindow()
    except Exception:  # noqa: BLE001 - no main window (tests)
        pass
    dlg = PublishMapDialog(plugin, win)
    plugin._publish_map_dialog = dlg
    dlg.show()
    return dlg
