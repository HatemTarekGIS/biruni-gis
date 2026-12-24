"""Biruni's window for choosing a coordinate system.

Search by code, name, zone, country or city, or by a place on the small map; every card says how accurate the way to
WGS 84 is there and whether the data lies inside the system's area. For a layer it defines the system (the project
only) or converts into a new file. The engine's full list is one press away."""
import math

from qgis.core import (Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsProject, QgsRasterLayer, QgsRectangle,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QEvent, QPointF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                                 QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from .. import i18n
from ..crs import catalog, favourites, names
from ..i18n import tr
from ..ui_kit import dialogs, fmt, tokens
from ..ui_kit.banner import Banner
from ..ui_kit.draw import ElidedLabel
from ..ui_kit.section import Section
from . import convert, facts
from .mapview import MapView
from .style import ThemedDialog, start_labels, wrapped
from ..safe_text import bar_text

MAX_CARDS = 30
NEAR = 6
TARGETS = ("pick", "project", "define", "convert")


def star_icon(colour, filled=False):
    """A five-pointed star, full for a favourite: the icon set has the outline only."""
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    points = []
    for i in range(10):
        angle = math.radians(-90 + 36 * i)
        r = 14 if i % 2 == 0 else 6.2
        points.append(QPointF(16 + r * math.cos(angle), 17 + r * math.sin(angle)))
    pen = QPen(QColor(colour), 2.4)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(QColor(colour) if filled else Qt.BrushStyle.NoBrush)
    p.drawPolygon(QPolygonF(points))
    p.end()
    return QIcon(pm)


class Card(QFrame):
    """One system: its name, its code and accuracy, whether it suits the data, and the star."""

    chosen = pyqtSignal(str)
    opened = pyqtSignal(str)
    starred = pyqtSignal(str)

    def __init__(self, entry, line, status="", status_kind="Line", favourite=False, parent=None):
        super().__init__(parent)
        self.entry = entry
        self.setObjectName("CrsCard")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 7, 10, 7)
        lay.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        self.title = wrapped(names.display(entry.name, entry.kind), "Name")
        self.title.setMinimumWidth(80)
        self.title.setToolTip(names.isolate(entry.name))
        top.addWidget(self.title, 1)
        self.star = QToolButton()
        self.star.setObjectName("Flat")
        self.star.clicked.connect(self._star)
        top.addWidget(self.star, 0, Qt.AlignmentFlag.AlignTop)
        self.star.setVisible("[" not in entry.code)       # a pasted definition has no code to remember
        lay.addLayout(top)
        code = fmt.isolate(entry.code if len(entry.code) < 30 else tr("custom"))
        self.line = wrapped(f"{code} · {line}" if line else code)
        lay.addWidget(self.line)
        self.status = wrapped(status, status_kind)
        self.status.setVisible(bool(status))
        lay.addWidget(self.status)
        self.set_favourite(favourite)
        self.setAccessibleName(f"{entry.name} {entry.code}")

    def set_favourite(self, on):
        t = tokens.ambient(self)
        self.favourite = on
        self.star.setIcon(star_icon(t["brass"], filled=True) if on else star_icon(t["text_dim"]))
        self.star.setToolTip(tr("Remove from favourites") if on else tr("Add to favourites"))

    def set_selected(self, on):
        self.setProperty("selected", bool(on))
        self.style().unpolish(self)
        self.style().polish(self)

    def _star(self, _checked=False):
        self.starred.emit(self.entry.code)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.chosen.emit(self.entry.code)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.opened.emit(self.entry.code)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.chosen.emit(self.entry.code)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.opened.emit(self.entry.code)
        else:
            super().keyPressEvent(event)


class SearchEdit(QLineEdit):
    """Up and down move through the list without leaving the box."""

    step = pyqtSignal(int)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            self.step.emit(-1 if event.key() == Qt.Key.Key_Up else 1)
            event.accept()
            return
        super().keyPressEvent(event)


class ChooserDialog(ThemedDialog):
    ROOT = "BiruniCrsChooser"

    def __init__(self, parent=None, current=None, purpose="pick", layer=None, extent=None, extent_crs=None,
                 filters=None, iface=None):
        super().__init__(parent)
        self.iface = iface
        self.layer = layer if layer is not None and layer.isValid() else None
        self.purpose = purpose if purpose in TARGETS else "pick"
        if self.purpose in ("define", "convert") and self.layer is None:
            self.purpose = "pick"
        self.filters = filters
        self.current = current if current is not None and current.isValid() else (
            self.layer.crs() if self.layer is not None and self.layer.crs().isValid() else None)
        self.result_crs = None
        self.converted = None                 # the layer a conversion made
        self.cards = []
        self.selected = None                  # Entry
        self.expert = False
        self.picked_place = None              # a click on the map
        self._accuracy = {}
        self._guesses = None
        self._path_edited = False
        self.data_box, self.raw_box, self.data_crs = self._data(extent, extent_crs)
        self.view_centre = self._view_centre()
        self._build()
        self.restyle()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(140)
        self._timer.timeout.connect(self.refresh)
        self.refresh()
        self.search.setFocus()

    # ---- where the data is ---------------------------------------------------------------------------------------
    def _data(self, extent, extent_crs):
        """-> (longitude/latitude box or None, the numbers' own box or None, their system or None)"""
        layer = self.layer
        raw, crs = None, None
        if layer is not None:
            if isinstance(layer, QgsVectorLayer) or isinstance(layer, QgsRasterLayer):
                rect = layer.extent()
                empty = isinstance(layer, QgsVectorLayer) and layer.featureCount() == 0
                if not rect.isNull() and rect.isFinite() and not empty:
                    raw, crs = QgsRectangle(rect), layer.crs()
        if extent is not None and not extent.isNull() and extent.isFinite():
            box_crs = extent_crs if extent_crs is not None and extent_crs.isValid() else QgsProject.instance().crs()
            if raw is None:
                raw, crs = QgsRectangle(extent), box_crs
        box = facts.lonlat_box(crs, raw) if raw is not None else None
        return box, raw, crs

    def _view_centre(self):
        """The middle of the main map, when nothing else says where the work is."""
        if self.iface is None:
            return None
        try:
            settings = self.iface.mapCanvas().mapSettings()
            extent = settings.extent()
            if extent.isNull() or extent.width() <= 0 or not QgsProject.instance().mapLayers():
                return None
            centre = extent.center()
            return facts.to_lonlat(settings.destinationCrs(), centre.x(), centre.y())
        except Exception:  # noqa: BLE001 - no map, no centre
            return None

    def place(self):
        if self.picked_place is not None:
            return self.picked_place
        if self.data_box is not None:
            c = self.data_box.center()
            return (c.x(), c.y())
        return self.view_centre

    def data_points(self):
        if self.data_box is None:
            return []
        return facts.corners(self.data_box)

    # ---- layout --------------------------------------------------------------------------------------------------
    def _title(self):
        if self.purpose in ("define", "convert"):
            return tr("Coordinate system of layer “{layer}”").format(layer=self.layer.name())
        if self.purpose == "project":
            return tr("Coordinate system of the map")
        return tr("Choose a coordinate system")

    def _build(self):
        self.setWindowTitle(self._title())
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        head = QFrame()
        head.setObjectName("KitHeader")
        row = QHBoxLayout(head)
        row.setContentsMargins(14, 9, 14, 9)
        title = ElidedLabel(self._title())
        title.setObjectName("Title")
        row.addWidget(title, 1)
        self.engine_button = QPushButton(tr("The engine's full list"))
        self.engine_button.setObjectName("Secondary")
        self.engine_button.setToolTip(tr("Every system the engine knows, and custom definitions"))
        self.engine_button.clicked.connect(self.open_engine_list)
        row.addWidget(self.engine_button)
        outer.addWidget(head)

        self.tabs = {}
        if self.purpose in ("define", "convert"):
            tabs = QHBoxLayout()
            tabs.setContentsMargins(14, 10, 14, 0)
            tabs.setSpacing(10)
            for key, title_, words in (
                    ("define", tr("Define"), tr("The numbers stay. Their place on the ground changes. No file is "
                                                "written.")),
                    ("convert", tr("Convert"), tr("The place on the ground stays. New numbers are written into a new "
                                                  "file."))):
                b = QPushButton(f"{title_}\n{words}")
                b.setObjectName("Tab")
                b.setCheckable(True)
                b.setAutoDefault(False)
                b.setProperty("purpose", key)
                b.clicked.connect(self._tab)
                tabs.addWidget(b, 1)
                self.tabs[key] = b
            if not isinstance(self.layer, QgsVectorLayer) or not self.layer.crs().isValid():
                self.tabs["convert"].setEnabled(False)
                self.tabs["convert"].setToolTip(tr("Only a vector layer that already has a coordinate system can be "
                                                   "converted here."))
                self.purpose = "define"
            self.tabs[self.purpose].setChecked(True)
            outer.addLayout(tabs)

        columns = QHBoxLayout()
        columns.setContentsMargins(14, 10, 14, 10)
        columns.setSpacing(14)

        left = QWidget()
        left.setObjectName("Plain")
        left.setFixedWidth(400)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)
        self.search = SearchEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText(tr("Name, code or place: Red Belt, 38N, 22992, Riyadh"))
        self.search.textChanged.connect(self._typed)
        self.search.step.connect(self.step)
        self.search.returnPressed.connect(self._enter)
        lv.addWidget(self.search)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("Plain")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.viewport().setAutoFillBackground(False)
        lv.addWidget(self.scroll, 1)
        self.expert_box = QCheckBox(tr("Show height and compound systems"))
        self.expert_box.toggled.connect(self._expert)
        lv.addWidget(self.expert_box)
        under = QHBoxLayout()
        self.always_engine = QCheckBox(tr("Always open the engine's list"))
        self.always_engine.setToolTip(tr("Every place that asks for a system then opens the engine's list. The same "
                                         "box there brings this window back."))
        from . import engine_only

        self.always_engine.setChecked(engine_only())
        self.always_engine.toggled.connect(self._always_engine)
        under.addWidget(self.always_engine, 1)
        self.fav_button = QPushButton(tr("Favourites file"))
        self.fav_button.setObjectName("Link")
        self.fav_button.setAutoDefault(False)
        menu = QMenu(self.fav_button)
        menu.addAction(tr("Save favourites to a file…")).triggered.connect(self.export_favourites)
        menu.addAction(tr("Add favourites from a file…")).triggered.connect(self.import_favourites)
        self.fav_button.setMenu(menu)
        under.addWidget(self.fav_button)
        lv.addLayout(under)
        columns.addWidget(left)

        right = QWidget()
        right.setObjectName("Plain")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)
        self.map = MapView()
        self.map.placed.connect(self.set_place)
        rv.addWidget(self.map, 1)
        self.message = Banner("info", "")
        rv.addWidget(self.message)
        self.note = wrapped("", "Body")
        rv.addWidget(self.note)
        self.path_row = QWidget()
        self.path_row.setObjectName("Plain")
        pr = QHBoxLayout(self.path_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.addWidget(QLabel(tr("New file")))
        self.path = QLineEdit()
        self.path.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.path.textEdited.connect(self._path_typed)
        pr.addWidget(self.path, 1)
        browse = QPushButton(tr("Browse…"))
        browse.setObjectName("Secondary")
        browse.setAutoDefault(False)
        browse.clicked.connect(self.browse)
        pr.addWidget(browse)
        rv.addWidget(self.path_row)
        truth = QHBoxLayout()
        self.truth_button = QPushButton(tr("Transformation truth…"))
        self.truth_button.setObjectName("Link")
        self.truth_button.setAutoDefault(False)
        self.truth_button.setToolTip(tr("Which operation is used, how accurate it is, and what the others would give"))
        self.truth_button.clicked.connect(self.open_truth)
        truth.addWidget(self.truth_button)
        truth.addStretch(1)
        rv.addLayout(truth)
        columns.addWidget(right, 1)
        outer.addLayout(columns, 1)

        foot = QFrame()
        foot.setObjectName("KitFooter")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(14, 9, 14, 9)
        fl.setSpacing(10)
        self.preview = wrapped("", "Line")
        fl.addWidget(self.preview, 1)
        cancel = QPushButton(tr("Cancel"))
        cancel.setObjectName("Secondary")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        fl.addWidget(cancel)
        self.ok = QPushButton()
        self.ok.setObjectName("Primary")
        self.ok.setAutoDefault(False)
        self.ok.clicked.connect(self.apply)
        fl.addWidget(self.ok)
        outer.addWidget(foot)
        start_labels(self)
        dialogs.only_primary(self)          # Enter in the search box chooses; it must not press a button as well

        room = self.screen().availableGeometry() if self.screen() is not None else None
        width, height = 1120, 720
        if room is not None:
            width, height = min(width, room.width() - 40), min(height, room.height() - dialogs.TITLE_BAR)
        self.setMinimumSize(min(860, width), min(540, height))
        self.resize(width, height)

    def themed(self):
        if not hasattr(self, "search"):
            return
        for card in self.cards:
            card.set_favourite(card.favourite)

    # ---- the list ------------------------------------------------------------------------------------------------
    def _typed(self, _text=""):
        self._timer.start()

    def _expert(self, on):
        self.expert = bool(on)
        self.refresh()

    def _supports_compound(self):
        from . import COMPOUND

        return self.filters is None or bool(int(getattr(self.filters, "value", self.filters)) & COMPOUND)

    def sections(self):
        """[(heading, [Entry])] for what is typed now."""
        text = self.search.text().strip()
        expert = self.expert and self._supports_compound()
        favs = favourites.load()
        place = self.place()
        if text:
            pasted = catalog.parse_definition(text)
            if pasted is not None:
                return [(tr("The pasted definition"), [catalog.entry_for(pasted)])]
            found = catalog.search(text, place, favs, MAX_CARDS, expert)
            return [(tr("Found"), found)] if found else []
        out, seen = [], set()

        def add(heading, entries):
            fresh = [e for e in entries if e is not None and e.code not in seen
                     and (expert or e.kind in catalog.HORIZONTAL)]
            seen.update(e.code for e in fresh)
            if fresh:
                out.append((heading, fresh))

        add(tr("In use now"), [catalog.entry_for(self.current)] if self.current is not None else [])
        if self.purpose == "define" and not self.layer.crs().isValid() and self.picked_place is None:
            add(tr("Likely for these numbers"), self.guesses()[:NEAR])
        add(tr("Nearest to your data") if self.data_box is not None and self.picked_place is None
            else tr("Made for this place") if place is not None else tr("World systems"),
            catalog.nearby(place, favs, NEAR, expert))
        add(tr("Favourites"), [catalog.by_code(c) for c in favs])
        recent = []
        registry = QgsApplication.coordinateReferenceSystemRegistry()
        for crs in registry.recentCrs()[:6]:
            recent.append(catalog.entry_for(crs))
        add(tr("Recent"), recent)
        return out

    def guesses(self):
        """For a layer without a system: the systems its raw numbers could be in, the nearest to the work first."""
        if self._guesses is None:
            self._guesses = []
            try:
                from ..algorithms import guess_crs

                points = guess_crs.sample_source(self.layer, limit=60)
                if points:
                    where = self.place()
                    codes = guess_crs.candidate_codes(where, points)
                    ranked = guess_crs.rank(guess_crs.evaluate(points, codes,
                                                               QgsProject.instance().transformContext(), where))
                    for r in ranked:
                        entry = catalog.by_code(r["crs"])
                        if entry is not None and not r["swapped"] and entry not in self._guesses:
                            self._guesses.append(entry)
                        if len(self._guesses) >= NEAR:
                            break
            except Exception as exc:  # noqa: BLE001 - the list works without the guess
                facts.log("coordinate guess", exc)
        return self._guesses

    def refresh(self):
        try:
            self._fill()
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            facts.log("coordinate chooser", exc)
            self.say("danger", tr("The list could not be shown: {e}").format(e=exc))

    def _fill(self):
        sections = self.sections()
        body = QWidget()
        body.setObjectName("Plain")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 6, 0) if not i18n.is_rtl() else v.setContentsMargins(6, 0, 0, 0)
        v.setSpacing(6)
        self.cards = []
        favs = set(favourites.load())
        for heading, entries in sections:
            v.addWidget(Section(heading))
            for entry in entries:
                status, kind = self.status_of(entry)
                card = Card(entry, self.accuracy(entry), status, kind, entry.code in favs)
                card.chosen.connect(self.select)
                card.opened.connect(self.open_code)
                card.starred.connect(self.star)
                v.addWidget(card)
                self.cards.append(card)
        if not self.cards:
            empty = wrapped(tr("Nothing matches. Try a code, a zone such as {zone}, a country or a city, or open the "
                               "engine's full list.").format(zone=fmt.isolate("38N")))
            v.addWidget(empty)
        v.addStretch(1)
        start_labels(body)
        self.scroll.setWidget(body)
        codes = [c.entry.code for c in self.cards]
        keep = self.selected.code if self.selected is not None else None
        searching = bool(self.search.text().strip())
        if keep in codes and not searching:
            self.select(keep)
        elif codes:
            self.select(codes[0])
        else:
            self.selected = None
            self._show_selected()

    def accuracy(self, entry):
        place = self.place()
        key = (entry.code, place)
        if key not in self._accuracy:
            crs = catalog.crs_of(entry.code)
            at = place if place is not None and entry.covers(place) else None
            try:
                self._accuracy[key] = facts.accuracy_line(entry, crs, at) if entry.kind in catalog.HORIZONTAL else ""
            except Exception as exc:  # noqa: BLE001
                facts.log("accuracy", exc)
                self._accuracy[key] = ""
        return self._accuracy[key]

    def placed_by(self, entry):
        """Where the layer's numbers fall when read in this system: [(lon, lat)], or None when they cannot be."""
        if self.raw_box is None:
            return []
        crs = catalog.crs_of(entry.code)
        points = [facts.to_lonlat(crs, x, y) for x, y in facts.corners(self.raw_box)]
        return None if any(p is None for p in points) else points

    def outside(self, entry):
        """True: the data is outside the system's area of use. None: nothing to tell it by."""
        if entry.bounds is None:
            return None
        if self.purpose == "define":
            if self.raw_box is None:
                return None
            points = self.placed_by(entry)
            return points is None or not entry.covers_all(points)
        points = self.data_points()
        if not points:
            return None
        return not entry.covers_all(points)

    def status_of(self, entry):
        out = self.outside(entry)
        if out is None:
            return (fmt.isolate(entry.area), "Line") if entry.area else ("", "Line")
        if self.purpose == "define":
            if out:
                return tr("Outside its area: this system puts the data where it is not meant to be used."), "Outside"
            return tr("The data falls inside its area of use."), "Good"
        if out:
            return tr("Outside its area: its area of use does not cover all of your data."), "Outside"
        return tr("All of your data is inside its area of use."), "Line"

    # ---- choosing ------------------------------------------------------------------------------------------------
    def select(self, code):
        card = next((c for c in self.cards if c.entry.code == code), None)
        if card is None and code:
            return
        for c in self.cards:
            c.set_selected(c is card)
        self.selected = card.entry if card is not None else None
        if card is not None:
            self.scroll.ensureWidgetVisible(card, 0, 8)
        self._path_edited = False
        try:
            self._show_selected()
        except Exception as exc:  # noqa: BLE001
            facts.log("coordinate chooser", exc)

    def step(self, delta):
        if not self.cards:
            return
        codes = [c.entry.code for c in self.cards]
        i = codes.index(self.selected.code) if self.selected is not None and self.selected.code in codes else -1
        self.select(codes[max(0, min(len(codes) - 1, i + delta))])

    def _enter(self):
        if self._timer.isActive():            # typed and pressed at once: search first
            self._timer.stop()
            self.refresh()
        elif self.selected is not None:
            self.apply()

    def open_code(self, code):
        self.select(code)
        if self.selected is not None and not self.outside(self.selected) and self.purpose != "convert":
            self.apply()

    def star(self, code):
        try:
            favourites.toggle(code)
        except Exception as exc:  # noqa: BLE001
            facts.log("favourites", exc)
            return
        QTimer.singleShot(0, self.refresh)    # the card that was pressed is still handling its click

    def set_place(self, lon, lat):
        self.picked_place = (lon, lat)
        if self.search.text():
            self.search.clear()
        self.refresh()

    def say(self, kind, text):
        self.message.set_kind(kind)
        self.message.set_text(text)
        self.message.setVisible(bool(text))

    def crs(self):
        return catalog.crs_of(self.selected.code) if self.selected is not None else QgsCoordinateReferenceSystem()

    def _show_selected(self):
        entry = self.selected
        out = self.outside(entry) if entry is not None else None
        self._ok_text(out)
        self.path_row.setVisible(self.purpose == "convert")
        self.truth_button.setEnabled(entry is not None)
        data = self.data_box
        box = (data.xMinimum(), data.yMinimum(), data.xMaximum(), data.yMaximum()) if data is not None else None
        would_be = None
        if entry is not None and self.purpose == "define":
            points = self.placed_by(entry)
            if points:
                there = points[-1]
                if box is None:
                    box = (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points),
                           max(p[1] for p in points))
                elif catalog.distance_km(there, (data.center().x(), data.center().y())) > 1:
                    would_be = there
        self.map.show_state(self.place(), box, entry.rectangles() if entry is not None else (),
                            entry.area if entry is not None else "", would_be)
        self.say("info", "")
        self.note.setText("")
        if entry is None:
            self.preview.setText("")
            return
        if out:
            self.say("danger", tr("Outside its area: this system puts the data where it is not meant to be used.")
                     if self.purpose == "define" else
                     tr("Outside its area: its area of use does not cover all of your data."))
        area = tr("Area of use: {area}").format(area=fmt.isolate(entry.area)) if entry.area else ""
        if self.purpose == "convert":
            self._describe_conversion(entry, area)
        else:
            self.note.setText(area)
        self.preview.setText(self._preview_text(entry))

    def _ok_text(self, outside):
        if self.purpose == "define":
            text = tr("Define anyway") if outside else tr("Define the layer with this system")
        elif self.purpose == "convert":
            text = tr("Convert anyway") if outside else tr("Convert into a new file")
        else:
            text = tr("Use it anyway") if outside else tr("Use this system")
        self.ok.setText(text)
        self.ok.setEnabled(self.selected is not None)

    def _describe_conversion(self, entry, area):
        target = self.crs()
        source = self.layer.crs()
        if not self._path_edited:
            self.path.setText(convert.suggested_path(self.layer, entry.code))
            self.path.setCursorPosition(0)
        op = facts.engine_operation(source, target, self.place())
        if op is None:
            line = tr("No transformation between these two systems is known here.")
        else:
            name = fmt.isolate(op.name.replace(" (with axis order normalized for visualization)", ""))
            if op.accuracy == 0:
                line = tr("Operation used: {name}. No datum change.").format(name=name)
            else:
                line = tr("Operation used: {name}. Stated accuracy: {m}.").format(name=name,
                                                                                 m=facts.metres(op.accuracy))
            if op.ballpark or op.fallback:
                self.say("warning", tr("Only an approximate transformation is available between these two systems: "
                                       "the new numbers may be far from the truth."))
        self.note.setText(line + ("\n" + area if area else ""))

    def _preview_text(self, entry):
        target = self.crs()
        if self.raw_box is None:
            return ""
        centre = self.raw_box.center()
        x, y = centre.x(), centre.y()
        if self.purpose == "define":
            now = self.layer.crs()
            after = facts.to_lonlat(target, x, y)
            before = facts.coordinates(now if now.isValid() else None, x, y)
            where = f" ({facts.place_text(facts.to_lonlat(now, x, y))})" if now.isValid() else ""
            return tr("Before: {numbers}{where} · After defining: the same numbers, at {place}").format(
                numbers=before, where=where, place=facts.place_text(after))
        moved = facts.transform_point(self.data_crs, target, x, y)
        if moved is None:
            return tr("The centre of the data cannot be written in this system.")
        before = facts.coordinates(self.data_crs, x, y)
        after = facts.coordinates(target, *moved)
        if self.purpose == "convert":
            return tr("Before: {numbers} · After converting: {after}, at the same place").format(numbers=before,
                                                                                                after=after)
        return tr("The centre of your data in this system: {numbers}").format(numbers=after)

    def _path_typed(self, _text):
        self._path_edited = True

    def browse(self, _checked=False):
        path, _ = QFileDialog.getSaveFileName(self, tr("New file"), self.path.text(), "GeoPackage (*.gpkg)",
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.path.setText(path)
            self._path_edited = True

    def _tab(self, _checked=False):
        key = self.sender().property("purpose")
        self.purpose = key
        for name, button in self.tabs.items():
            button.setChecked(name == key)
        self.refresh()

    # ---- finishing -----------------------------------------------------------------------------------------------
    def apply(self, _checked=False):
        if self.selected is None:
            return
        try:
            crs = self.crs()
            if not crs.isValid():
                self.say("danger", tr("The engine does not know this system."))
                return
            if self.purpose == "convert":
                self._convert(crs)
                return
            if self.purpose == "define":
                self.layer.setCrs(crs)              # the project only: no data file is written
                self.layer.triggerRepaint()
                QgsProject.instance().setDirty(True)
            self.finish(crs)
        except OSError as exc:
            self.say("danger", str(exc))
        except Exception as exc:  # noqa: BLE001 - a slot must not raise into Qt
            facts.log("coordinate chooser", exc)
            self.say("danger", tr("This could not be done: {e}").format(e=exc))

    def _convert(self, crs):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            layer, count, fallback = convert.write(self.layer, crs, self.path.text().strip())
        finally:
            QApplication.restoreOverrideCursor()
        if layer.isValid():
            QgsProject.instance().addMapLayer(layer)
        self.converted = layer
        QgsApplication.coordinateReferenceSystemRegistry().pushRecent(crs)
        self._tell(tr("{n} features were written into a new file. The original layer is unchanged.").format(n=count),
                   fallback)
        self.accept()

    def _tell(self, text, warn):
        if self.iface is None:
            return
        if warn:
            text += " " + tr("An approximate transformation was used.")
        level = Qgis.MessageLevel.Warning if warn else Qgis.MessageLevel.Success
        self.iface.messageBar().pushMessage(tr("Coordinate system"), bar_text(text), level)

    def finish(self, crs):
        self.result_crs = crs
        QgsApplication.coordinateReferenceSystemRegistry().pushRecent(crs)
        self.accept()

    def open_engine_list(self, _checked=False):
        from . import engine_dialog

        try:
            current = self.crs() if self.selected is not None else self.current
            crs = engine_dialog(self, current, self.filters)
        except Exception as exc:  # noqa: BLE001
            facts.log("engine list", exc)
            return
        if crs is None:
            return
        if self.purpose == "convert":
            entry = catalog.entry_for(crs)
            if entry is not None:
                self.search.setText(entry.code)
                self.refresh()
            return
        if self.purpose == "define":
            self.layer.setCrs(crs)
            self.layer.triggerRepaint()
            QgsProject.instance().setDirty(True)
        self.finish(crs)

    def open_truth(self, _checked=False):
        from . import truth

        if self.selected is None:
            return
        try:
            if self.purpose == "convert":
                src, dst = self.layer.crs(), self.crs()
            else:
                src, dst = self.crs(), QgsProject.instance().crs()
            point = None
            place = self.place()
            if place is not None:
                point = facts.transform_point(facts.wgs84(), QgsProject.instance().crs(), *place)
            truth.open(getattr(self, "plugin", None), point=point, src=src, dst=dst, parent=self)
        except Exception as exc:  # noqa: BLE001
            facts.log("truth panel", exc)

    def _always_engine(self, on):
        from . import set_engine_only

        set_engine_only(on)

    def export_favourites(self, _checked=False):
        path, _ = QFileDialog.getSaveFileName(self, tr("Save favourites to a file…"), "crs-favourites.json",
                                              "JSON (*.json)")
        if not path:
            return
        try:
            count = favourites.export(path)
            self.say("success", tr("{n} favourites saved to the file.").format(n=count))
        except OSError as exc:
            self.say("danger", str(exc))

    def import_favourites(self, _checked=False):
        path, _ = QFileDialog.getOpenFileName(self, tr("Add favourites from a file…"), "", "JSON (*.json)")
        if not path:
            return
        try:
            count = favourites.import_file(path)
        except (OSError, ValueError) as exc:
            self.say("danger", str(exc))
            return
        self.refresh()
        self.say("success", tr("{n} favourites added.").format(n=count))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.LayoutDirectionChange:
            start_labels(self)
