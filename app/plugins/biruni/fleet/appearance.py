"""How the office sees each vehicle: its type and its colour (stored next to the certificate, per computer), the small
"Type and colour" dialog, the chip in the table, and the trail controls of the Vehicles panel.

The store is a JSON file `<settings>/biruni/fleet_vehicles.json`, {"v": 1, "veh": {device: {"type", "color"}}}. A file from
anywhere is read with a size cap, tolerantly: a bad id, an unknown type or a colour that is not exactly #RRGGBB is dropped,
and at most MAX_ENTRIES vehicles are kept. Nothing in it is ever evaluated.
"""
import json
import os

from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject
from qgis.PyQt.QtCore import QSize, Qt
from qgis.PyQt.QtGui import QColor, QIcon, QPixmap
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QFrame, QGridLayout,
                                 QHBoxLayout, QLabel, QMenu, QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr
from . import trail
from .layer import icon_path
from .vehicle_types import DEV_RE, LABELS, PALETTE, TYPES, clean_color, clean_type, default_color

FILE_NAME = "fleet_vehicles.json"
MAX_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 5000
CHIP = 20                       # px, the type glyph in the table
_CHIPS = {}


# ---- the store
def store_path():
    return os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", FILE_NAME)


def sanitize(data):
    """{dev: {"type", "color"}} from whatever was read: only valid ids, known types and #RRGGBB colours, at most
    MAX_ENTRIES, an entry that says nothing is left out."""
    veh = data.get("veh") if isinstance(data, dict) else None
    out = {}
    if not isinstance(veh, dict):
        return out
    for dev, e in veh.items():
        if len(out) >= MAX_ENTRIES:
            break
        if not isinstance(dev, str) or not DEV_RE.match(dev) or not isinstance(e, dict):
            continue
        t, c = clean_type(e.get("type")), clean_color(e.get("color"))
        if t or c:
            out[dev] = {"type": t, "color": c}
    return out


def load_vehicles(path=None):
    path = path or store_path()
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return {}
        with open(path, "rb") as f:
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return {}
        return sanitize(json.loads(raw.decode("utf-8")))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return {}


def save_vehicles(vehicles, path=None):
    """Write the map (cleaned first) all at once. Returns what was written; OSError when it cannot be written."""
    path = path or store_path()
    clean = sanitize({"veh": vehicles})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"v": 1, "veh": clean}, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    return clean


# ---- icons for the table and the dialog
def glyph(vtype, color, size=CHIP):
    """The type's icon in this colour as an image."""
    res = QgsApplication.svgCache().svgAsImage(icon_path(clean_type(vtype)), size, QColor(color), QColor("#FFFFFF"), 1.0, 1.0)
    return res[0] if isinstance(res, tuple) else res


def chip_icon(vtype, color):
    key = (clean_type(vtype), clean_color(color))
    ic = _CHIPS.get(key)
    if ic is None:
        ic = QIcon(QPixmap.fromImage(glyph(key[0], key[1] or "#8A949D")))
        if len(_CHIPS) < 1024:
            _CHIPS[key] = ic
    return ic


def type_text(t):
    return tr(LABELS.get(t, LABELS[""]))


# ---- the dialog
class LookDialog(QDialog):
    """Type and colour of one vehicle or several: a type, one of 16 colours (or any other, or the automatic one), and
    optionally every vehicle now shown in the table."""

    def __init__(self, tokens, title_text, vtype="", color="", auto_color="#1F77B4", n_shown=0, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Type and colour"))
        self.setMinimumWidth(360)
        self._t = tokens
        self._auto = auto_color
        self._color = clean_color(color)           # "" is the automatic colour
        self._custom = ""
        v = QVBoxLayout(self)
        v.setSpacing(10)
        self.heading = QLabel(title_text)
        self.heading.setWordWrap(True)
        f = self.heading.font()
        f.setBold(True)
        self.heading.setFont(f)
        v.addWidget(self.heading)

        top = QHBoxLayout()
        top.setSpacing(12)
        self.preview = QLabel()
        self.preview.setFixedSize(56, 56)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setStyleSheet(f"background: {tokens['alt_base']}; border: 1px solid {tokens['border']}; border-radius: 8px;")
        top.addWidget(self.preview)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(QLabel(tr("Vehicle type")))
        self.type = QComboBox()
        self.type.setIconSize(QSize(22, 22))
        for t in ("",) + TYPES:
            self.type.addItem(QIcon(), type_text(t), t)
        self.type.setCurrentIndex(max(0, self.type.findData(clean_type(vtype))))
        self.type.currentIndexChanged.connect(self._show)
        col.addWidget(self.type)
        top.addLayout(col, 1)
        v.addLayout(top)

        v.addWidget(QLabel(tr("Colour")))
        self.grid_host = QWidget()
        self.grid_host.setLayoutDirection(Qt.LayoutDirection.LeftToRight)       # the same order in Arabic and English
        grid = QGridLayout(self.grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.swatches = {}
        for i, c in enumerate(PALETTE):
            b = self._swatch(c)
            grid.addWidget(b, i // 8, i % 8)
        self.custom_btn = self._swatch("#FFFFFF", register=False)
        self.custom_btn.hide()
        grid.addWidget(self.custom_btn, 2, 0)
        v.addWidget(self.grid_host)
        row = QHBoxLayout()
        self.other = QPushButton(tr("Other colour…"))
        self.other.clicked.connect(self._pick_other)
        self.auto = QPushButton(tr("Automatic colour"))
        self.auto.setToolTip(tr("Each vehicle gets a colour of its own until you choose one."))
        self.auto.clicked.connect(self._use_auto)
        row.addWidget(self.other)
        row.addWidget(self.auto)
        row.addStretch(1)
        v.addLayout(row)
        self.all_shown = QCheckBox(tr("Apply to all {n} vehicles shown").format(n=n_shown))
        self.all_shown.setVisible(n_shown > 1)
        v.addWidget(self.all_shown)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setStyleSheet(f"color: {tokens['border']};")
        v.addWidget(line)
        buttons = QHBoxLayout()
        ok, no = QPushButton(tr("Save")), QPushButton(tr("Cancel"))
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(ok)
        buttons.addWidget(no)
        v.addLayout(buttons)
        if self._color and self._color not in self.swatches:
            self._set_custom(self._color)
        self._mark()
        self._show()

    def _swatch(self, color, register=True):
        b = QToolButton()
        b.setCheckable(True)
        b.setFixedSize(28, 28)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(color)
        b.setProperty("hex", color)
        self._style(b, color)
        b.clicked.connect(lambda _c=False, c=color, w=b: self._choose(w.property("hex") or c))
        self.group.addButton(b)
        if register:
            self.swatches[color] = b
        return b

    def _style(self, b, color):
        t = self._t
        b.setStyleSheet(f"QToolButton {{ background: {color}; border: 1px solid {t['control_border']}; border-radius: 6px; }}"
                        f"QToolButton:checked {{ border: 3px solid {t['accent']}; }}"
                        f"QToolButton:hover {{ border: 2px solid {t['text']}; }}")

    def _set_custom(self, color):
        self._custom = color
        self.custom_btn.setProperty("hex", color)
        self.custom_btn.setToolTip(color)
        self._style(self.custom_btn, color)
        self.custom_btn.show()
        self.swatches[color] = self.custom_btn

    def _choose(self, color):
        self._color = color
        self._mark()
        self._show()

    def _mark(self):
        self.group.setExclusive(False)
        for b in self.group.buttons():
            b.setChecked(bool(self._color) and b.property("hex") == self._color and (b is not self.custom_btn or self._custom == self._color))
        self.group.setExclusive(True)

    def _pick_other(self):
        start = QColor(self._color or self._auto)
        c = QColorDialog.getColor(start, self, tr("Colour"))
        if c.isValid():
            hexa = c.name().upper()
            if hexa in PALETTE:
                self._choose(hexa)
            else:
                self._set_custom(hexa)
                self._choose(hexa)

    def _use_auto(self):
        self._color = ""
        self._mark()
        self._show()

    def _show(self, *_a):
        shown = self._color or self._auto
        t = self.type.currentData() or ""
        self.preview.setPixmap(QPixmap.fromImage(glyph(t, shown, 44)))
        for i in range(self.type.count()):
            self.type.setItemIcon(i, QIcon(QPixmap.fromImage(glyph(self.type.itemData(i), shown, 22))))

    def values(self):
        """(type, colour or "" for the automatic one, apply to every vehicle shown)"""
        return self.type.currentData() or "", self._color, self.all_shown.isChecked()


# ---- the panel's part
class Part:
    """What package A adds to the Vehicles panel: the type and colour button and menu, and the trail controls."""

    def __init__(self, dock):
        self.dock = dock
        self.map = {}
        self.book = trail.TrailBook()
        self.trail_on, minutes = trail.load_settings()
        self.book.set_window(minutes)
        self.trails = trail.TrailLayer(anchor=lambda: dock.layer.live())
        self.trails.gone.connect(self._trail_layer_gone)
        self._last_ms = None
        self._force = True
        self.built = False

    # ---- building
    def build(self):
        d = self.dock
        page = d.tabs.widget(0)
        lay = page.layout()
        bar = lay.itemAt(0).layout()
        self.look_btn = QPushButton()
        self.look_btn.clicked.connect(lambda _c=False: self.edit())
        bar.addWidget(self.look_btn)
        row = QHBoxLayout()
        self.trail_box = QCheckBox()
        self.trail_box.setChecked(self.trail_on)
        self.trail_box.toggled.connect(self._trail_toggled)
        self.trail_min = QSpinBox()
        self.trail_min.setRange(trail.MIN_MINUTES, trail.MAX_MINUTES)
        self.trail_min.setSingleStep(5)
        self.trail_min.setValue(self.book.minutes)
        self.trail_min.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.trail_min.valueChanged.connect(self._minutes_changed)
        row.addWidget(self.trail_box)
        row.addWidget(self.trail_min)
        row.addStretch(1)
        lay.insertLayout(2, row)
        d.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        d.table.customContextMenuRequested.connect(self._menu)
        d.on_map.toggled.connect(self._map_toggled)
        QgsProject.instance().readProject.connect(self.trails._forget)
        self.built = True
        self.retext()

    def retext(self):
        self.look_btn.setText(tr("Type and colour"))
        self.look_btn.setToolTip(tr("Choose the type and the colour of the selected vehicle."))
        self.trail_box.setText(tr("Show trails"))
        self.trail_box.setToolTip(tr("Draws where each vehicle has been during the last minutes."))
        self.trail_min.setSuffix(" " + tr("min"))
        self.trail_min.setToolTip(tr("How far back the trails reach."))
        self.trails.rename()

    def attach(self):
        """The panel took a new folder and made a new model: give it the types and colours, and the trail book."""
        self.map = load_vehicles()
        self.book = trail.TrailBook(self.book.minutes)
        m = self.dock.model
        m.trail = self.book
        self._push(self.map)
        self.trails.clear()
        self._force = True

    def _push(self, vehicles):
        """The settings go to the table and map, the per-type speed limits, and the replay."""
        self.map = vehicles
        m = self.dock.model
        m.vehicles = vehicles
        types = {d: v.get("type", "") for d, v in vehicles.items() if v.get("type")}
        colors = {d: v.get("color", "") for d, v in vehicles.items() if v.get("color")}
        if hasattr(m, "set_types"):
            m.set_types(types)
        rp = getattr(self.dock, "replay", None)
        if rp is not None:
            rp.set_types(types, colors)

    # ---- types and colours
    def _devs_at(self, index=None):
        d = self.dock
        devs = []
        sm = d.table.selectionModel()
        idxs = [index] if index is not None and index.isValid() else list(sm.selectedRows())
        for ix in idxs:
            src = d.proxy.mapToSource(ix)
            if 0 <= src.row() < len(d.rows.views):
                devs.append(d.rows.views[src.row()]["dev"])
        if not devs and d.sel:
            devs = [d.sel]
        return list(dict.fromkeys(devs))

    def edit(self, devs=None):
        """The dialog for these vehicles (default: the selected ones). Returns True when something was saved."""
        from ..ui_kit.dialogs import run_dialog

        d = self.dock
        devs = devs or self._devs_at()
        if not devs:
            d._say(tr("Select a vehicle first."))
            return False
        first = devs[0]
        cur = self.map.get(first, {})
        names = {v["dev"]: v["label"] for v in d.rows.views}
        head = (tr("Vehicle: {name}").format(name=names.get(first, first[:8])) if len(devs) == 1
                else tr("{n} vehicles selected").format(n=len(devs)))
        dlg = LookDialog(d.plugin.theme.tokens(), head, cur.get("type", ""), cur.get("color", ""), default_color(first),
                         len(d.visible_devs()), d)
        if not run_dialog(dlg):
            return False
        vtype, color, everyone = dlg.values()
        return self.set_look(d.visible_devs() if everyone else devs, vtype, color)

    def set_look(self, devs, vtype, color):
        """Give these vehicles a type and a colour ("" = not set / automatic), keep it on disk and redraw."""
        new = dict(self.map)
        t, c = clean_type(vtype), clean_color(color)
        for dev in devs:
            if not isinstance(dev, str) or not DEV_RE.match(dev):
                continue
            if t or c:
                new[dev] = {"type": t, "color": c}
            else:
                new.pop(dev, None)
        try:
            new = save_vehicles(new)
            ok = True
        except OSError as e:
            self.dock._say(tr("The type and colour could not be saved: {e}").format(e=e))
            new, ok = sanitize({"veh": new}), False
        self._push(new)
        self.dock.refresh()
        return ok

    def _menu(self, pos):
        d = self.dock
        ix = d.table.indexAt(pos)
        if not ix.isValid():
            return
        if not d.table.selectionModel().isRowSelected(ix.row(), ix.parent()):
            d.table.selectRow(ix.row())
        devs = self._devs_at(ix) if len(d.table.selectionModel().selectedRows()) <= 1 else self._devs_at()
        menu = QMenu(d.table)
        a1 = menu.addAction(tr("Type and colour…"))
        a2 = menu.addAction(tr("Reset type and colour"))
        a2.setEnabled(any(x in self.map for x in devs))
        got = menu.exec(d.table.viewport().mapToGlobal(pos))
        if got is a1:
            self.edit(devs)
        elif got is a2:
            self.set_look(devs, "", "")

    # ---- trails
    def _trail_toggled(self, on):
        self.trail_on = bool(on)
        trail.save_settings(self.trail_on, self.book.minutes)
        self._force = True
        if not on:
            self.trails.remove()
        else:
            self.dock.refresh()

    def _minutes_changed(self, m):
        self.book.set_window(m)
        trail.save_settings(self.trail_on, self.book.minutes)
        self._force = True

    def _trail_layer_gone(self):
        """The user deleted the trails layer: trails stay off until the box is ticked again."""
        self.trail_on = False
        self.trail_box.blockSignals(True)
        self.trail_box.setChecked(False)
        self.trail_box.blockSignals(False)
        trail.save_settings(False, self.book.minutes)

    def _map_toggled(self, on):
        self._force = True
        if not on:
            self.trails.remove()

    def _only(self, views):
        """Above EXTENT_ONLY_ABOVE vehicles: the devices to draw (those in the map, and the selected one); else None."""
        if len(views) <= trail.EXTENT_ONLY_ABOVE:
            return None
        canvas = self.dock.iface.mapCanvas()
        xf = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), QgsCoordinateReferenceSystem("EPSG:4326"),
                                    QgsProject.instance().transformContext())
        try:
            box = xf.transformBoundingBox(canvas.extent())
        except Exception:  # noqa: BLE001 - an extent that cannot be turned: draw nothing extra
            return {self.dock.sel}
        keep = {v["dev"] for v in views if v["lat"] is not None
                and box.contains(QgsPointXY(v["lon"], v["lat"]))}
        keep.add(self.dock.sel)
        return keep

    def refresh(self, views, now_ms):
        want = self.trail_on and self.dock.on_map.isChecked() and bool(views)
        if not want:
            if self.trails.live() is not None:
                self.trails.remove()
            return 0
        every = trail.EVERY_BIG_MS if len(views) > trail.BIG else trail.EVERY_MS
        if (not self._force and self._last_ms is not None and 0 <= now_ms - self._last_ms < every
                and self.trails.live() is not None):
            return 0                # (a layer that is missing, after a project change for one, is made without waiting)
        self._last_ms, self._force = now_ms, False
        items = trail.trail_items(self.book, views, now_ms, self._only(views))
        n = self.trails.update(items) if items or self.trails.live() is not None else 0
        self.book.forget_before(now_ms - 3_600_000)         # an hour of slack for a phone clock that runs behind
        return n

    def shutdown(self):
        self.trails.remove()
        self.trails.disconnect_project()
        try:
            QgsProject.instance().readProject.disconnect(self.trails._forget)
        except (TypeError, RuntimeError):
            pass
