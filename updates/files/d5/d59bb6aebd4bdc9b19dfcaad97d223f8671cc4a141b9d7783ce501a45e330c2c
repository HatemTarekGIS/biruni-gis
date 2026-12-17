"""The Identify dock: the data card of what was clicked, a way through overlapping things, and the next actions.

It keeps records (plain data), never a layer: every action looks the layer up by its id at the moment of the click."""
import os

from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject, \
    QgsRectangle
from qgis.PyQt.QtCore import QByteArray, Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from ..i18n import tr
from ..ui_kit import fmt, safe
from ..ui_kit import tokens as tk
from ..ui_kit.banner import Banner
from ..ui_kit.dock import KitDock
from ..ui_kit.flow import FlowLayout
from ..ui_kit.jobs import JobRunner
from ..ui_kit.preview import Preview
from ..ui_kit.states import StateStack
from . import links, photos, records
from .card import Card
from .pager import Pager


class IdentifyDock(KitDock):
    detailed = pyqtSignal()                 # the user wants the engine's own results window for the next click

    def __init__(self, plugin):
        super().__init__(plugin, "BiruniIdentify", tr("Identify"), glyph="info-circle", subtitle="")
        self.records = []
        self.refs = []
        self.index = 0
        self.click = ()
        self.click_crs = ""
        self.card = None
        self._pending = {}                  # cache key -> path of the pictures being decoded
        self._canvas = plugin.iface.mapCanvas()
        self._cache = photos.Cache()
        self._jobs = JobRunner(self, debounce_ms=0)
        self._conns.connect(self._jobs.done, self._on_photos)
        self.preview = Preview(self._canvas)
        proj = QgsProject.instance()
        self._conns.connect(proj.layersWillBeRemoved, self._layers_removed)
        self._conns.connect(proj.cleared, self._project_cleared)
        self._conns.connect(self.visibilityChanged, self._visibility)

        self.banner = Banner("info", "")
        self.banner.hide()
        self._banner_cb = None
        self._conns.connect(self.banner.action, self._banner_action)
        self.add(self.banner)
        self.stack = StateStack()
        self.stack.setMinimumHeight(220)
        self.page = QWidget()
        pv = QVBoxLayout(self.page)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(10)
        self.pager = Pager()
        self.pager.previous.connect(self.previous)
        self.pager.next.connect(self.next)
        pv.addWidget(self.pager)
        self.holder = QVBoxLayout()
        self.holder.setContentsMargins(0, 0, 0, 0)
        pv.addLayout(self.holder)
        self.more_button = QPushButton()
        self.more_button.setObjectName("Secondary")
        self.more_button.clicked.connect(self._more_clicked)
        pv.addWidget(self.more_button)
        self.stack.set_content(self.page)
        self.add(self.stack, 1)
        self._footer()
        self.show_empty()

    # ---- the footer ----------------------------------------------------------------------------------------
    def _footer(self):
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        flow_host = QWidget()
        flow = FlowLayout(flow_host, hspacing=8, vspacing=8)
        flow.setContentsMargins(0, 0, 0, 0)
        self.buttons = {}
        for key, text, slot in (("zoom", tr("Zoom"), self._zoom), ("select", tr("Select"), self._select),
                                ("table", tr("Table"), self._table), ("edit", tr("Edit"), self._edit)):
            b = QPushButton(text)
            b.setObjectName("Secondary")
            b.clicked.connect(slot)
            self.buttons[key] = b
            flow.addWidget(b)
        col.addWidget(flow_host)
        row = QHBoxLayout()
        self.detailed_button = QPushButton(tr("Detailed results"))
        self.detailed_button.setObjectName("Secondary")
        self.detailed_button.clicked.connect(self._detailed)
        row.addWidget(self.detailed_button)
        row.addStretch(1)
        col.addLayout(row)
        self.add_footer(box)
        self.footer_frame.hide()

    # ---- states --------------------------------------------------------------------------------------------
    def _clear_card(self):
        card, self.card = self.card, None
        if card is not None:
            self.holder.removeWidget(card)
            card.hide()
            card.deleteLater()

    def _reset(self):
        self._jobs.cancel()
        self._pending = {}
        self._clear_card()
        self.preview.clear()
        self.records, self.refs, self.index = [], [], 0
        self.footer_frame.hide()
        self.header.set_text(subtitle="")

    def show_empty(self):
        self._reset()
        self.banner.hide()
        self.stack.show_empty("pointer", tr("Click the map to identify"))

    def show_nothing(self):
        self._reset()
        self.banner.hide()
        self.stack.show_empty("pointer", tr("Nothing here. Click a feature on the map."))

    def show_asking(self):
        """One paint before the identify call blocks: the card says the map service is being asked."""
        self.banner.hide()
        self.stack.show_loading(tr("Asking the map service…"), cancelable=False)
        self.root.repaint()

    def show_error(self, text=""):
        self._reset()
        self._banner("danger", text or tr("The service did not answer"), tr("Detailed results"))
        self.stack.show_empty("pointer", tr("Click the map to identify"))

    def _banner(self, kind, text, action="", on_action=None):
        self._banner_cb = on_action
        self.banner.set_kind(kind)
        self.banner.set_text(text)
        self.banner.set_action(action)
        self.banner.show()

    def _banner_action(self):
        if self._banner_cb is not None:
            self._banner_cb()
        else:
            self._detailed()

    def show_results(self, payload):
        """The records of one click (the tool's payload). Nothing found gives the "nothing here" page."""
        self._reset()
        self.banner.hide()
        self.records = list(payload.get("records", []))
        self.refs = list(payload.get("refs", []))
        self.click = tuple(payload.get("click", ()))
        self.click_crs = payload.get("crs", "")
        if not self.records and not self.refs:
            self.show_nothing()
            return
        self.show_record(0)

    def show_feature(self, layer_id, fid):
        """One feature, by ids. Gone layer or feature: the "nothing here" page."""
        crs = self._canvas.mapSettings().destinationCrs()
        rec = records.one(layer_id, fid, (), records.crs_key(crs))
        if rec is None:
            self.show_nothing()
            return False
        self.show_results({"records": [rec], "refs": [], "click": (), "crs": records.crs_key(crs)})
        return True

    # ---- the card ------------------------------------------------------------------------------------------
    def count(self):
        return len(self.records) + len(self.refs)

    def current(self):
        return self.records[self.index] if 0 <= self.index < len(self.records) else None

    def show_record(self, index):
        if not self.records:
            return
        self.index = max(0, min(index, len(self.records) - 1))
        rec = self.records[self.index]
        t = tk.tokens(self.plugin)
        self._clear_card()
        card = Card(rec, t)
        card.activated.connect(self._activated)
        card.photo_clicked.connect(self._photo_clicked)
        self.card = card
        self.holder.addWidget(card)
        self.stack.show_content()
        n = self.count()
        self.pager.setVisible(n > 1)
        self.pager.set_position(self.index, n)
        self.more_button.setVisible(bool(self.refs))
        if self.refs:
            self.more_button.setText(tr("{n} more").format(n=fmt.count(len(self.refs))))
        self._actions(rec)
        self._show_outline(rec)
        self._pictures(rec, card)
        self.scroll_to_top()

    def _actions(self, rec):
        feature_like = rec.kind == "vector" and rec.fid >= 0
        layer = safe.layer(rec.layer_id) if feature_like else None
        have = layer is not None
        for key in ("zoom", "select", "table"):
            self.buttons[key].setVisible(feature_like)
            self.buttons[key].setEnabled(have)
        can_edit = False
        if have:
            try:
                can_edit = bool(layer.supportsEditing()) and not layer.readOnly()
            except (AttributeError, RuntimeError):
                can_edit = False
        layer = None
        self.buttons["edit"].setVisible(feature_like)
        self.buttons["edit"].setEnabled(can_edit)
        self.buttons["edit"].setToolTip("" if can_edit else tr("This layer cannot be edited"))
        self.footer_frame.show()

    def previous(self):
        if self.index > 0:
            self.show_record(self.index - 1)

    def next(self):
        if self.index + 1 >= len(self.records) and self.refs:
            self._load_more()
        if self.index + 1 < len(self.records):
            self.show_record(self.index + 1)

    def _more_clicked(self, _checked=False):
        self._load_more()
        self.show_record(self.index)

    def _load_more(self):
        more, self.refs = records.more(self.refs, self.click, self.click_crs)
        self.records.extend(more)

    # ---- the outline on the map ----------------------------------------------------------------------------
    def _show_outline(self, rec):
        if not rec.wkb or not self.isVisible():
            self.preview.clear()
            return
        geom = QgsGeometry()
        geom.fromWkb(QByteArray(bytes(rec.wkb)))
        try:
            dest = self._canvas.mapSettings().destinationCrs()
            src = QgsCoordinateReferenceSystem(rec.crs)
            if src.isValid() and src != dest:
                geom.transform(QgsCoordinateTransform(src, dest, QgsProject.instance()))
        except Exception:  # noqa: BLE001 - a bad transform means no outline, not an error
            self.preview.clear()
            return
        self.preview.show([geom], "current", rec.layer_id)

    def _visibility(self, visible):
        if self._closed:
            return
        if visible:
            rec = self.current()
            if rec is not None:
                self._show_outline(rec)
        else:
            self.preview.clear()

    # ---- pictures ------------------------------------------------------------------------------------------
    def _pictures(self, rec, card):
        missing = []
        for path in rec.photos:
            key = photos.key_of(path)
            image = self._cache.get(key) if key else None
            if image is not None:
                card.set_photo(path, image)
            elif key:
                missing.append((key, path))
        self._pending = dict(missing)
        if missing:
            self._jobs.submit(photos.decode_work, tuple(missing))

    def _on_photos(self, _gen, result):
        if self._closed:
            return
        for key, image in result or ():
            if not image.isNull():
                self._cache.put(key, image)
        rec = self.current()
        if rec is None or self.card is None:
            return
        for path in rec.photos:
            image = self._cache.get(photos.key_of(path))
            if image is not None:
                self.card.set_photo(path, image)

    # ---- clicks on the card --------------------------------------------------------------------------------
    @staticmethod
    def _open_folder(folder):
        if folder and os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _cannot_open(self, path):
        try:
            exists = bool(path) and len(path) <= links.MAX_PATH and os.path.isfile(path)
        except (OSError, ValueError):
            exists = False
        if exists:
            parent = os.path.dirname(os.path.abspath(path))
            self._banner("warning", tr("This type of file is not opened from here"), tr("Show in folder"),
                         lambda p=parent: self._open_folder(p))
        else:
            self._banner("warning", tr("This cannot be opened from here"))

    def _activated(self, kind, target):
        if kind == "link":
            if not links.open_url(target):
                self._banner("warning", tr("This cannot be opened from here"))
        elif not links.open_path(target):
            self._cannot_open(target)

    def _photo_clicked(self, path):
        if not links.open_path(path):
            self._cannot_open(path)

    # ---- the actions ---------------------------------------------------------------------------------------
    def _layer_for_action(self):
        rec = self.current()
        if rec is None or rec.fid < 0:
            return None, None
        layer = safe.layer(rec.layer_id)
        if layer is None:
            self._layers_removed([rec.layer_id])
        return rec, layer

    def _zoom(self, _checked=False):
        rec, layer = self._layer_for_action()
        if layer is None:
            return
        canvas = self._canvas
        dest = canvas.mapSettings().destinationCrs()
        geom = QgsGeometry()
        if rec.wkb:
            geom.fromWkb(QByteArray(bytes(rec.wkb)))
        else:
            feature = layer.getFeature(rec.fid)
            geom = QgsGeometry(feature.geometry()) if feature.isValid() else QgsGeometry()
        src = layer.crs()
        if geom.isNull() or geom.isEmpty():
            return
        box = geom.boundingBox()
        if src != dest:
            box = QgsCoordinateTransform(src, dest, QgsProject.instance()).transformBoundingBox(box)
        if box.width() <= 0 and box.height() <= 0:
            canvas.setCenter(QgsPointXY(box.center()))
            canvas.zoomScale(min(canvas.scale(), 2500.0))
        else:
            box = QgsRectangle(box)
            box.scale(1.3)
            canvas.setExtent(box)
        canvas.refresh()
        try:
            canvas.flashFeatureIds(layer, [rec.fid])
        except (AttributeError, TypeError):
            pass
        layer = None

    def _select(self, _checked=False):
        rec, layer = self._layer_for_action()
        if layer is not None:
            layer.selectByIds([rec.fid])
        layer = None

    def _table(self, _checked=False):
        rec, layer = self._layer_for_action()
        if layer is None:
            return
        iface = self.plugin.iface
        if hasattr(iface, "showAttributeTable"):
            iface.showAttributeTable(layer, f"$id = {int(rec.fid)}")
        layer = None

    def _edit(self, _checked=False):
        rec, layer = self._layer_for_action()
        if layer is None:
            return
        iface = self.plugin.iface
        feature = layer.getFeature(rec.fid)
        if feature.isValid() and hasattr(iface, "openFeatureForm"):
            if not layer.isEditable():
                layer.startEditing()
            iface.openFeatureForm(layer, feature, True)
        feature = layer = None

    def _detailed(self, _checked=False):
        self.detailed.emit()

    # ---- layers that go ------------------------------------------------------------------------------------
    def _layers_removed(self, ids):
        ids = set(ids)
        if not self.records and not self.refs:
            return
        gone_here = self.current() is not None and self.current().layer_id in ids
        self.records = [r for r in self.records if r.layer_id not in ids]
        self.refs = [r for r in self.refs if r[0] not in ids]
        if not self.records and not self.refs:
            self.show_empty()
            self._banner("info", tr("The layer is no longer in the map"))
            return
        if gone_here:
            self.show_record(min(self.index, len(self.records) - 1) if self.records else 0)
            self._banner("info", tr("The layer is no longer in the map"))
        else:
            self.show_record(min(self.index, len(self.records) - 1))

    def _project_cleared(self):
        if not self._closed:
            self.show_empty()

    # ---- theme and teardown --------------------------------------------------------------------------------
    def refresh_theme(self):
        super().refresh_theme()
        if self._closed or not safe.alive(self.root) or not getattr(self, "records", None):
            return
        self.show_record(self.index)

    def shutdown(self):
        if self._closed:
            return
        self._jobs.teardown()
        self.preview.teardown()
        self._cache.clear()
        self.records, self.refs = [], []
        super().shutdown()
