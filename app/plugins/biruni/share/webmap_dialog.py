"""Dialogs: publish a web map (one .html file) and export to Google Earth (KMZ)."""
import os

from qgis.core import QgsProject, QgsReferencedRectangle, QgsSettings
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                                 QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QVBoxLayout)

from ..i18n import tr
from ..project import safe_name
from ..theme import TOKENS
from ..version import APP_NAME
from .widgets import ColumnsWarning, LayerColumns, PathEdit, default_path, exports_dir, project_name
from ..safe_text import bar_text


class _ShareDialog(QDialog):
    def __init__(self, plugin, title, intro, checked=None):
        super().__init__(plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(22, 18, 22, 16)
        self.v.setSpacing(10)
        lbl = QLabel(intro)
        lbl.setWordWrap(True)
        self.v.addWidget(lbl)
        self.notes = []
        self.layers = LayerColumns(self, checked)
        self.v.addWidget(QLabel(tr("Layers, and the columns readers see (open a layer to choose them)")))
        self.v.addWidget(self.layers, 1)
        theme = getattr(plugin, "theme", None)
        self.v.addWidget(ColumnsWarning(self.layers, (theme.tokens() if theme else TOKENS["light"])["danger"]))
        self.form = QFormLayout()
        self.form.setHorizontalSpacing(12)
        self.v.addLayout(self.form)

    def _buttons(self, ok_text):
        bb = QDialogButtonBox()
        self.ok = bb.addButton(ok_text, QDialogButtonBox.ButtonRole.AcceptRole)
        bb.addButton(QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        self.v.addWidget(bb)

    def _log(self, action, target, count, path):
        act = getattr(self.plugin, "activity", None)
        if act is not None:
            act.log("share", action, target, "", count, path)

    def _say_notes(self):
        if self.notes:
            QMessageBox.information(self, APP_NAME, "\n".join(self.notes))

    def _chosen(self):
        self.notes = []
        layers = self.layers.selected_layers()
        if not layers:
            QMessageBox.information(self, APP_NAME, tr("Choose at least one vector layer."))
        return layers


class WebMapDialog(_ShareDialog):
    """Publish the map as one .html file that opens in any browser."""

    def __init__(self, plugin):
        super().__init__(plugin, tr("Publish web map"),
                         tr("Creates one HTML file with the chosen layers, their colours, a legend and pop-ups. "
                            "It opens in any browser - on a phone too - without a server: send it by e-mail or "
                            "WhatsApp, or put it on any website."))
        self.title = QLineEdit(project_name())
        self.form.addRow(tr("Title"), self.title)
        self.basemap = QComboBox()
        for key, text in (("osm", "OpenStreetMap"), ("topo", "OpenTopoMap"), ("none", tr("No basemap"))):
            self.basemap.addItem(text, key)
        self.form.addRow(tr("Basemap"), self.basemap)
        self.labels = QCheckBox(tr("Show the layers' labels"))
        self.labels.setChecked(True)
        self.form.addRow("", self.labels)
        self.view_only = QCheckBox(tr("Only what is inside the current map view"))
        self.form.addRow("", self.view_only)
        row = QHBoxLayout()
        self.simplify = QCheckBox(tr("Simplify shapes to"))
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setRange(0.1, 1000)
        self.tolerance.setValue(1.0)
        self.tolerance.setSuffix(" " + tr("m"))
        self.tolerance.setEnabled(False)
        self.simplify.toggled.connect(self.tolerance.setEnabled)
        row.addWidget(self.simplify)
        row.addWidget(self.tolerance)
        row.addStretch(1)
        self.form.addRow("", row)
        self.out = PathEdit(default_path(self.title.text(), ".html"), "HTML (*.html)")
        self.form.addRow(tr("Save as"), self.out)
        self._buttons(tr("Publish"))

    def _run(self):
        from .webmap import SIZE_WARNING_MB, export_web_map, file_size_mb

        layers = self._chosen()
        path = self.out.path()
        if not layers or not path:
            return
        if not path.lower().endswith((".html", ".htm")):
            path += ".html"
        opts = {"labels": self.labels.isChecked(), "simplify_m": self.tolerance.value() if self.simplify.isChecked()
                else 0.0, "fields": self.layers.fields(), "notes": self.notes}
        if self.view_only.isChecked():
            canvas = self.iface.mapCanvas()
            opts["extent"] = QgsReferencedRectangle(canvas.extent(), canvas.mapSettings().destinationCrs())
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_web_map(layers, path, self.title.text().strip(), self.basemap.currentData(), opts)
        except PermissionError:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, tr("The file is open in another program. Close it and try again."))
            return
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, str(e))
            return
        QApplication.restoreOverrideCursor()
        size = file_size_mb(path)
        if size > SIZE_WARNING_MB:
            QMessageBox.warning(self, APP_NAME,
                                tr("The web map is {mb} MB - it may open slowly on phones. Simplify the shapes or "
                                   "publish fewer features to make it smaller.").format(mb=round(size)))
        self._say_notes()
        self._log("web_map", os.path.basename(path), len(layers), path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.iface.messageBar().pushSuccess(APP_NAME, bar_text(tr("Web map saved: {p}").format(p=path)))
        self.accept()


class SiteDialog(_ShareDialog):
    """The map as a website folder, ready for any web host."""

    def __init__(self, plugin, checked=None):
        super().__init__(plugin, tr("Publish as a website"),
                         tr("Writes a folder with the map as a website. Put it on any web host; README.md in the "
                            "folder has the three steps. Nothing is sent from this computer."), checked)
        from . import offline_maps

        self.title = QLineEdit(project_name())
        self.form.addRow(tr("Title"), self.title)
        self.basemap = QComboBox()
        self.packs = offline_maps.basemap_packs()
        for key, text in (("osm", "OpenStreetMap"), ("topo", "OpenTopoMap"), ("none", tr("No basemap"))):
            self.basemap.addItem(text, key)
        if self.packs:
            self.basemap.addItem(tr("The offline basemap, cut to the data (needs no internet)"), "pack")
        self.form.addRow(tr("Basemap"), self.basemap)
        name = QgsSettings().value("biruni/publish-site/dir", "") or os.path.join(
            exports_dir(), (safe_name(project_name()) or "map") + "-site")
        self.out = PathEdit(name, folder=True)
        self.form.addRow(tr("Folder"), self.out)
        self._buttons(tr("Publish"))

    def _run(self):
        from .pages_publish import publish_site

        layers, folder = self._chosen(), self.out.path()
        if not layers or not folder:
            return
        if os.path.isdir(folder) and os.listdir(folder) and QMessageBox.question(self, APP_NAME, tr(
                "The folder is not empty; files with the same names will be replaced. Continue?")
                ) != QMessageBox.StandardButton.Yes:
            return
        base = self.basemap.currentData()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            result = publish_site(layers, folder, self.title.text().strip() or tr("Map"),
                                  basemap="osm" if base == "pack" else base,
                                  basemap_pack=self.packs[0] if base == "pack" else None, fields=self.layers.fields())
        except PermissionError:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, tr("The file is open in another program. Close it and try again."))
            return
        except Exception as e:  # noqa: BLE001
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, str(e))
            return
        QApplication.restoreOverrideCursor()
        QgsSettings().setValue("biruni/publish-site/dir", folder)
        self._log("site", os.path.basename(folder), len(layers), folder)
        text = "\n".join([tr("Website written to {f}. Read README.md for the three steps to put it online.")
                          .format(f=folder)] + result.get("warnings", []))
        tiles = result.get("mode") == "tiles"       # such a site opens only from a web address
        if QMessageBox.question(self, APP_NAME, text + "\n\n" + (
                tr("Open it in the browser now (from a preview on this computer)?") if tiles else
                tr("Open it in the browser now?"))) == QMessageBox.StandardButton.Yes:
            if tiles:
                from .offline_maps_ui import preview_ui

                preview_ui(self.plugin, folder)
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(result["index"]))
        self.accept()


class KmzDialog(_ShareDialog):
    """Export the chosen layers with their colours to Google Earth."""

    def __init__(self, plugin):
        super().__init__(plugin, tr("Export to Google Earth (KMZ)"),
                         tr("Saves the chosen layers in one KMZ file with their colours. Each feature is named "
                            "after its label and shows the chosen columns when clicked."))
        self.out = PathEdit(default_path(project_name(), ".kmz"), "KMZ (*.kmz)")
        self.form.addRow(tr("Save as"), self.out)
        self._buttons(tr("Export"))

    def _run(self):
        from .kmz import export_kmz

        layers = self._chosen()
        path = self.out.path()
        if not layers or not path:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            path, written = export_kmz(layers, path, QgsProject.instance(), self.layers.fields(), self.notes)
        except PermissionError:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, APP_NAME, tr("The file is open in another program. Close it and try again."))
            return
        except Exception as e:
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, APP_NAME, str(e))
            return
        QApplication.restoreOverrideCursor()
        total = sum(written.values())
        self._say_notes()
        self._log("kmz", os.path.basename(path), total, path)
        self.iface.messageBar().pushSuccess(
            APP_NAME, bar_text(tr("{n} features exported to {p}").format(n=total, p=path)))
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
        self.accept()
