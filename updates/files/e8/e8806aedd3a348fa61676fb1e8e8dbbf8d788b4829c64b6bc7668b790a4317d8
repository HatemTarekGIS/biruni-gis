"""The data card of one record: the name of the thing and a small drawing of its shape, its values with human names,
its photos, its measures. It is built from a plain ``records.Record`` and holds nothing of the engine. The actions
(zoom, select, table, edit) are the dock's footer, not part of the card."""
from qgis.PyQt.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPainterPath
from qgis.PyQt.QtWidgets import QAbstractButton, QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, \
    QToolButton, QToolTip, QVBoxLayout, QWidget

from .. import icons
from ..i18n import tr
from ..ui_kit import fmt, pictures
from ..ui_kit.chips import Chip
from ..ui_kit.draw import Themed, focus_ring, hairline, smooth
from ..ui_kit.flow import FlowLayout
from ..ui_kit.section import Section
from .textview import FieldRow, WrapText
from ..safe_text import shown as safe_shown

TILE = 56
THUMB = 48
PHOTO = 80
SEARCH_FROM = 60               # a card with more fields than this gets a search box
KIND_ICON = {"vector": "table", "raster": "layout-grid", "mesh": "vector-triangle", "tiles": "map", "service": "world",
             "other": "info-circle"}


def kind_word(rec):
    if rec.kind == "vector" or rec.shape:
        return {"point": tr("Point"), "line": tr("Line"), "polygon": tr("Polygon")}.get(rec.shape, tr("Table"))
    return {"raster": tr("Raster"), "mesh": tr("Mesh"), "tiles": tr("Vector tiles")}.get(rec.kind, tr("Map service"))


class PhotoTile(Themed, QAbstractButton):
    """A square picture, cropped from the middle, that opens its file on a click. Empty until its image arrives."""

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.path = path
        self._image = None
        self._kbd = False
        self.setFixedSize(PHOTO, PHOTO)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        self.setToolTip(safe_shown(name))
        self.setAccessibleName(f"{tr('Photos')}: {name}")

    def set_image(self, image):
        self._image = image if image is not None and not image.isNull() else None
        self.update()

    def has_image(self):
        return self._image is not None

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self._kbd = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        self.update()

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        p.setClipPath(path)
        p.fillRect(self.rect(), QColor(t["hover"]))
        if self._image is not None:
            side = min(self._image.width(), self._image.height())
            src = QRectF((self._image.width() - side) / 2, (self._image.height() - side) / 2, side, side)
            p.drawImage(QRectF(self.rect()), self._image, src)
        else:
            pm = icons.icon("photo", t["text_disabled"]).pixmap(QSize(24, 24), self.devicePixelRatioF())
            p.drawPixmap(int((self.width() - 24) / 2), int((self.height() - 24) / 2), pm)
        p.setClipping(False)
        hairline(p, self.rect(), QColor(t["border"]), 6)
        if self.hasFocus() and self._kbd:
            focus_ring(p, QRectF(self.rect()), t, 6)


class MeasureRow(QWidget):
    """A measure with its copy button: ``label`` at the reading start, the value, the button at the end."""

    copied = pyqtSignal(str)

    def __init__(self, label, text, t, parent=None):
        super().__init__(parent)
        self.text = text
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.row = FieldRow(label, text, bold=True, rule=True)
        lay.addWidget(self.row, 1)
        self.button = QToolButton()
        self.button.setObjectName("Flat")
        self.button.setIcon(icons.icon("copy", t["icon"]))
        self.button.setIconSize(QSize(16, 16))
        self.button.setFixedSize(28, 28)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setToolTip(tr("Copy"))
        self.button.setAccessibleName(f"{tr('Copy')}: {label}")
        self.button.clicked.connect(self._copy)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        self._t = t
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._restore)

    def _copy(self, _checked=False):
        QApplication.clipboard().setText(self.text.replace("⁦", "").replace("⁩", ""))
        self.button.setIcon(icons.icon("check", self._t["success"]))
        self.button.setToolTip(tr("Copied"))
        QToolTip.showText(self.button.mapToGlobal(self.button.rect().bottomLeft()), tr("Copied"), self.button)
        self._timer.start(1400)
        self.copied.emit(self.text)

    def _restore(self):
        self.button.setIcon(icons.icon("copy", self._t["icon"]))
        self.button.setToolTip(tr("Copy"))


class Card(QWidget):
    """The card of one record. ``activated(kind, target)`` is a click on a link or a file; ``photo_clicked(path)`` a
    click on a picture; the dock decides what opens. ``set_photo(path, image)`` fills a tile when its picture is ready."""

    activated = pyqtSignal(str, str)
    photo_clicked = pyqtSignal(str)
    copied = pyqtSignal(str)

    def __init__(self, rec, t, parent=None):
        super().__init__(parent)
        self.rec = rec
        self._t = t
        self.tiles = {}
        self.rows = []
        self.measure_rows = []
        self.browser = None
        self.search = None
        self.empty_labels = None
        self.empty_chip = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addLayout(self._head(rec, t))
        if rec.photos:
            col.addWidget(Section(tr("Photos")))
            col.addWidget(self._photos(rec))
        if rec.rows:
            col.addWidget(Section(tr("Values")) if rec.photos or rec.measures or rec.html else self._rule())
            if len(rec.rows) > SEARCH_FROM:
                col.addWidget(self._search_box())
            col.addWidget(self._values(rec))
        if rec.html:
            col.addWidget(self._html(rec, t))
        if rec.empty:
            col.addWidget(self._empty_toggle(rec))
            self.empty_labels = WrapText(self._join(rec.empty), "text_dim")
            self.empty_labels.hide()
            col.addWidget(self.empty_labels)
        measures_ = self._measures(rec, t)
        if measures_:
            col.addWidget(Section(tr("Measures")))
            for row in measures_:
                col.addWidget(row)
        col.addStretch(1)

    # ---- parts ---------------------------------------------------------------------------------------------
    def _rule(self):
        line = QFrame()
        line.setObjectName("Rule")
        line.setFrameShape(QFrame.Shape.NoFrame)
        line.setFixedHeight(1)
        return line

    def _head(self, rec, t):
        row = QHBoxLayout()
        row.setSpacing(12)
        tile = QFrame()
        tile.setObjectName("KitTile")
        tile.setFixedSize(TILE, TILE)
        tl = QHBoxLayout(tile)
        tl.setContentsMargins(0, 0, 0, 0)
        pic = QLabel()
        pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ratio = self.devicePixelRatioF()
        if rec.wkb:
            pic.setPixmap(pictures.shape_thumb(rec.wkb, t, THUMB, ratio))
        else:
            pic.setPixmap(icons.icon(KIND_ICON.get(rec.kind, "info-circle"), t["icon"]).pixmap(QSize(26, 26), ratio))
        tl.addWidget(pic)
        row.addWidget(tile, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = WrapText(rec.title or rec.layer_name, "text", bold=True, delta=1.5)
        self.title.setObjectName("IdentifyTitle")
        text.addWidget(self.title)
        sub = f"{rec.layer_name} · {kind_word(rec)}" if rec.layer_name else kind_word(rec)
        self.subtitle = WrapText(sub, "text_dim")
        text.addWidget(self.subtitle)
        text.addStretch(1)
        row.addLayout(text, 1)
        return row

    def _photos(self, rec):
        box = QWidget()
        flow = FlowLayout(box, hspacing=8, vspacing=8)
        flow.setContentsMargins(0, 0, 0, 0)
        for path in rec.photos:
            tile = PhotoTile(path)
            tile.clicked.connect(self._photo_clicked)
            self.tiles[path] = tile
            flow.addWidget(tile)
        return box

    def _photo_clicked(self, _checked=False):
        tile = self.sender()
        if isinstance(tile, PhotoTile):
            self.photo_clicked.emit(tile.path)

    def _search_box(self):
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search the fields…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        return self.search

    def _filter(self, text):
        q = (text or "").strip().lower()
        for row in self.rows:
            row.setVisible(not q or q in row.search_text())

    def _values(self, rec):
        box = QWidget()
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for r in rec.rows:
            row = FieldRow(r.label, r.text, r.kind, r.target)
            row.activated.connect(self._activated)
            self.rows.append(row)
            lay.addWidget(row)
        return box

    def _activated(self, kind, target):
        self.activated.emit(kind, target)

    def _html(self, rec, t):
        from .htmlview import SafeBrowser

        self.browser = SafeBrowser()
        self.browser.open_link.connect(self._link_from_html)
        self.browser.set_safe_html(rec.html, t)
        return self.browser

    def _link_from_html(self, url):
        self.activated.emit("link", url)

    def _join(self, labels):
        return ("، " if self.isRightToLeft() else ", ").join(labels)

    def _empty_toggle(self, rec):
        chip = Chip(tr("{n} empty fields").format(n=fmt.count(len(rec.empty))), checkable=True)
        chip.toggled.connect(self._show_empty)
        self.empty_chip = chip
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(chip)
        lay.addStretch(1)
        return box

    def _show_empty(self, on):
        self.empty_labels.setVisible(bool(on))

    def _measures(self, rec, t):
        m = rec.measures
        items = []
        if "area" in m:
            items.append((tr("Surface area"), fmt.area(m["area"])))
        if "perimeter" in m:
            items.append((tr("Perimeter"), fmt.length(m["perimeter"])))
        if "length" in m:
            items.append((tr("Length"), fmt.length(m["length"])))
        if "lonlat" in m:
            items.append((tr("Coordinates"), fmt.coord(m["lonlat"][0], m["lonlat"][1])))
        rows = []
        for label, text in items:
            row = MeasureRow(label, text, t)
            row.copied.connect(self._copied)
            self.measure_rows.append(row)
            rows.append(row)
        return rows

    def _copied(self, text):
        self.copied.emit(text)

    # ---- the dock's calls ----------------------------------------------------------------------------------
    def set_photo(self, path, image):
        tile = self.tiles.get(path)
        if tile is not None:
            tile.set_image(image)
