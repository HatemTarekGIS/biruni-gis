"""The Vehicles panel: counts, a table of the vehicles, alerts, trips of a day, and the live "Vehicles" layer on the map.

Vehicles' items come from the field photos service (field_photos/dock.py hands them over with feed(), this module is
imported only when the panel has been opened once); the model itself is fleet/model.py. The panel works while it is
visible: a second's timer refreshes the table and the layer only when something moves or arrived, and the service is told
(`server.watching`) that someone looks, so the phones send more often. Everything a phone wrote is shown as plain text.
"""
import datetime as dt
import os
import sys
import time

from qgis.core import Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject
from qgis.gui import QgsRubberBand, QgsVertexMarker
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QAbstractTableModel, QDate, QEvent, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDateEdit, QDockWidget, QFileDialog, QFrame,
                                 QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QStackedWidget, QTableView,
                                 QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..i18n import is_rtl, tr
from ..ui_kit.dialogs import run_dialog
from . import alerts, report, roadcache, start, trips         # [roads] roadcache
from .visits import day_visits
from .appearance import Part as LookPart, chip_icon          # [fleet look]
from .layer import COLORS, VehicleLayer, to_map_crs
from .model import FleetModel
from ..safe_text import bar_text
from ..safe_text import shown as safe_shown

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
RANK = {"moving": 0, "stopped": 1, "parked": 2, "silent": 3, "off_shift": 4, None: 5}
FIRST, ISO_OPEN, ISO_CLOSE = "⁨", "⁦", "⁩"      # first-strong isolate, left-to-right isolate, and the end of both
COL_WIDTHS = (108, 62, 78, 58, 76)         # status, speed, last confirmed, battery, distance today
IDLE_EVERY = 10                 # seconds between refreshes when nothing moves and nothing arrived
POP_AFTER_MS = 1500             # alerts that arrive together are announced together
FOLLOW_INNER = 0.6              # the vehicle may wander in this central share of the map before the map follows it


def isolate(text):
    """A name of unknown direction inside a sentence: its own direction, no effect on the words around it."""
    return FIRST + text + ISO_CLOSE


def two_lines(text):
    """A long column title on two lines, broken at the space nearest the middle, so six columns fit a narrow panel."""
    if len(text) < 9 or " " not in text:
        return text
    cuts = [i for i, ch in enumerate(text) if ch == " "]
    i = min(cuts, key=lambda k: abs(k - len(text) / 2))
    return text[:i] + "\n" + text[i + 1:]


def ltr(text):
    """A number with its unit (or an id) that must read left to right inside right-to-left text."""
    return ISO_OPEN + text + ISO_CLOSE if is_rtl() else text


def status_text(v):
    return {"moving": tr("Moving"), "stopped": tr("Stopped"), "parked": tr("Parked"), "silent": tr("Silent"),
            "off_shift": tr("Off shift")}.get(v["status"], tr("No data"))


def since_text(sec):
    if sec is None:
        return "-"
    sec = int(sec)
    if sec < 90:
        return tr("{n} s ago").format(n=sec)
    if sec < 5400:
        return tr("{n} min ago").format(n=round(sec / 60))
    return tr("{n} h ago").format(n=round(sec / 3600))


def clock_text(t_ms, with_day=False):
    d = dt.datetime.fromtimestamp(t_ms / 1000)
    return d.strftime("%d/%m %H:%M:%S" if with_day else "%H:%M:%S")


def alert_text(a):
    who = isolate(a["name"] or a["dev"][:8])
    v = a["val"]
    text = {"speed": lambda: tr("{who} went faster than the limit: {v} km/h").format(who=who, v=round(v or 0)),
            "stop": lambda: tr("{who} has stood still for {v} min").format(who=who, v=round(v or 0)),
            "silent": lambda: tr("{who} stopped reporting, last heard {v} min ago").format(who=who, v=round(v or 0)),
            "area_out": lambda: tr("{who} left the allowed area").format(who=who),
            "area_in": lambda: tr("{who} is back in the allowed area").format(who=who),
            "place_in": lambda: tr("{who} arrived at {place}").format(who=who, place=isolate(a.get("place") or "")),        # fleet-B
            "place_out": lambda: tr("{who} left {place}").format(who=who, place=isolate(a.get("place") or "")),            # fleet-B
            "off_hours": lambda: tr("{who} is moving outside working hours").format(who=who)}[a["kind"]]()                 # fleet-B
    return text + (" (" + tr("arrived late") + ")" if a.get("late") else "")


_ICONS = {}


def status_icon(status, predicted=False):
    key = (status, predicted)
    ic = _ICONS.get(key)
    if ic is None:
        pm = QPixmap(14, 14)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QColor(COLORS.get(status, COLORS["none"]))
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(2, 2, 10, 10)
        p.end()
        ic = _ICONS[key] = QIcon(pm)
    return ic


# ---- the table
class VehicleRows(QAbstractTableModel):
    """The vehicles' views as table rows. A refresh with the same vehicles only says the data changed (the selection and
    the sort stay); a new or gone vehicle resets the table."""

    COLS = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.views = []
        self._devs = []
        self.heads = [""] * self.COLS
        self.dim = QColor("#8A949D")

    def rowCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else len(self.views)

    def columnCount(self, parent=QModelIndex()):  # noqa: N802
        return 0 if parent.isValid() else self.COLS

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole and 0 <= section < self.COLS:
            return two_lines(self.heads[section])
        return None

    def set_heads(self, heads):
        self.heads = list(heads)
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, 0, self.COLS - 1)

    def set_views(self, views):
        devs = [v["dev"] for v in views]
        if devs != self._devs:
            self.beginResetModel()
            self.views, self._devs = views, devs
            self.endResetModel()
        else:
            self.views = views
            if views:
                self.dataChanged.emit(self.index(0, 0), self.index(len(views) - 1, self.COLS - 1))

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.views):
            return None
        v, c = self.views[index.row()], index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            if c == 0:
                return v["label"]
            if c == 1:
                return status_text(v)
            if c == 2:
                return "-" if v["kmh"] is None else str(round(v["kmh"]))
            if c == 3:
                return since_text(v["since_s"])
            if c == 4:
                return "-" if v["bat"] is None else f"{round(v['bat'] * 100)}%"
            return f"{v['dist_m'] / 1000.0:.1f}"
        if role == Qt.ItemDataRole.UserRole:
            return (v["label"].lower() if c == 0 else RANK.get(v["status"], 5) if c == 1 else
                    v["kmh"] if c == 2 and v["kmh"] is not None else -1 if c == 2 else
                    v["since_s"] if c == 3 and v["since_s"] is not None else 1e12 if c == 3 else
                    v["bat"] if c == 4 and v["bat"] is not None else -1 if c == 4 else v["dist_m"])
        if role == Qt.ItemDataRole.DecorationRole and c == 1:
            return status_icon(v["status"])
        if role == Qt.ItemDataRole.DecorationRole and c == 0:        # [fleet look]
            return chip_icon(v.get("vtype"), v.get("color"))
        if role == Qt.ItemDataRole.TextAlignmentRole and c >= 2:
            return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.ForegroundRole and v["status"] in ("silent", "off_shift", None):
            return self.dim
        if role == Qt.ItemDataRole.ToolTipRole:
            if c == 0:
                src = {"measured": tr("Place measured"), "predicted": tr("Place predicted from the last position")}.get(v["source"], "")
                return "\n".join(x for x in (v["label"], ltr(v["dev"]), src) if x)
            if c == 3 and v["confirmed_ms"]:
                return clock_text(v["confirmed_ms"])
            if c == 4 and v["bat"] is not None and v["chg"]:
                return tr("Charging")
        return None


class VehicleProxy(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.flt, self.text = "", ""
        self.setSortRole(Qt.ItemDataRole.UserRole)
        self.setDynamicSortFilter(True)

    def set_filter(self, flt, text):
        self.flt, self.text = flt, text
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):  # noqa: N802
        views = self.sourceModel().views
        return row < len(views) and FleetModel.matches(views[row], self.flt, self.text)


class CountCard(QPushButton):
    """A number with its caption; pressing it filters the table, pressing it again clears the filter."""

    def __init__(self, key, parent=None):
        super().__init__(parent)
        self.key = key
        self.setCheckable(True)
        self.setObjectName("FleetCount")
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 4, 6, 4)
        v.setSpacing(0)
        self.num = QLabel("0")
        self.num.setObjectName("FleetCountNum")
        self.cap = QLabel()
        self.cap.setObjectName("FleetCountCap")
        self.cap.setWordWrap(True)
        for lab in (self.num, self.cap):
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            v.addWidget(lab)
        self.setMinimumHeight(70)


def _fleet_qss(t):
    return f"""
#BiruniFleet QTableView, #BiruniFleet QTableWidget {{ background: {t['base']}; alternate-background-color: {t['alt_base']};
    color: {t['text']}; border: 1px solid {t['border']}; border-radius: 6px; gridline-color: {t['border']};
    selection-background-color: {t['accent_soft']}; selection-color: {t['text']}; }}
#BiruniFleet QHeaderView::section {{ background: {t['panel']}; color: {t['text_dim']}; border: none;
    border-bottom: 1px solid {t['border']}; padding: 4px 4px; font-weight: 600; }}
#BiruniFleet QPushButton#FleetCount {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; }}
#BiruniFleet QPushButton#FleetCount:hover {{ background: {t['hover']}; }}
#BiruniFleet QPushButton#FleetCount:checked {{ border: 2px solid {t['accent']}; background: {t['accent_soft']}; }}
#BiruniFleet QLabel#FleetCountNum {{ font-size: 17pt; font-weight: 700; color: {t['text']}; background: transparent; }}
#BiruniFleet QLabel#FleetCountCap {{ color: {t['text_dim']}; background: transparent; }}
#BiruniFleet QTabWidget::pane {{ border: 1px solid {t['border']}; border-radius: 6px; top: -1px; }}
#BiruniFleet QTabBar::tab {{ padding: 6px 12px; color: {t['text_dim']}; border: none; border-bottom: 2px solid transparent; }}
#BiruniFleet QTabBar::tab:selected {{ color: {t['text']}; border-bottom: 2px solid {t['accent']}; }}
#BiruniFleet QLabel#FleetStep {{ background: {t['accent_soft']}; color: {t['accent']}; border-radius: 12px; font-weight: 700; }}
#BiruniFleet QLabel#FleetTitle {{ font-size: 13pt; font-weight: 700; color: {t['text']}; }}
#BiruniFleet QLabel#FleetOn {{ color: {t['accent']}; font-weight: 700; background: transparent; }}
#BiruniFleet QComboBox, #BiruniFleet QDateEdit {{ border: 1px solid {t.get('control_border', t['border'])}; border-radius: 5px;
    padding: 3px 6px; background: {t['base']}; color: {t['text']}; }}
"""


# ---- the panel
class FleetDock(QDockWidget):
    def __init__(self, plugin):
        super().__init__(tr("Vehicles"), plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.setObjectName("BiruniFleet")
        self.folder = ""
        self.model = FleetModel()
        self.layer = VehicleLayer()
        self.layer.gone.connect(self._layer_gone)
        self.sel = ""                       # the selected vehicle's device id
        self._store = None
        self._watched = None                # the server whose `watching` this panel set
        self._views = []
        self._moving = False
        self._ticks = 0
        self._pops = []
        self._shown_trip = []
        self._trip_cache = {}
        self._trip_rows, self._trip_devs = [], []          # [roads] the trips of the table and the vehicle of each
        self._empty = True
        self._pop_timer = QTimer(self)
        self._pop_timer.setSingleShot(True)
        self._pop_timer.setInterval(POP_AFTER_MS)
        self._pop_timer.timeout.connect(self._flush_pops)
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)
        self._build()
        self.look = LookPart(self)          # [fleet look]
        self.look.build()
        self.iface.mainWindow().installEventFilter(self)
        QgsProject.instance().readProject.connect(self._project_changed)
        QgsProject.instance().cleared.connect(self._project_changed)
        self.retext()

    # ---- building
    def _build(self):
        body = QWidget()
        body.setObjectName("BiruniGps")
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(8)

        # one press starts everything; afterwards the same place says that it runs
        self.strip = QFrame()
        self.strip.setObjectName("GpsCard")
        sv = QVBoxLayout(self.strip)
        sv.setContentsMargins(10, 8, 10, 8)
        sv.setSpacing(6)
        self.start_btn = QPushButton()
        self.start_btn.setObjectName("GpsPrimary")
        self.start_btn.setMinimumHeight(38)
        self.start_btn.clicked.connect(self.start_tracking)
        sv.addWidget(self.start_btn)
        srow = QHBoxLayout()
        self.on_lbl = QLabel()
        self.on_lbl.setObjectName("FleetOn")
        self.qr_btn, self.stop_btn = QPushButton(), QPushButton()
        self.qr_btn.clicked.connect(self.show_qr)
        self.stop_btn.clicked.connect(self.stop_tracking)
        srow.addWidget(self.on_lbl, 1)
        srow.addWidget(self.qr_btn)
        srow.addWidget(self.stop_btn)
        sv.addLayout(srow)
        self.strip_hint = QLabel()
        self.strip_hint.setObjectName("GpsHint")
        self.strip_hint.setWordWrap(True)
        sv.addWidget(self.strip_hint)
        v.addWidget(self.strip)
        self.stack = QStackedWidget()
        v.addWidget(self.stack, 1)

        # content: the counts and the tabs
        content = QWidget()
        cv = QVBoxLayout(content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.cards = {}
        for key in ("moving", "stopped", "silent", "alerts"):
            c = CountCard(key)
            c.clicked.connect(self._card_clicked)
            self.cards[key] = c
            row.addWidget(c, 1)
        cv.addLayout(row)
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._tab_changed)
        cv.addWidget(self.tabs, 1)
        self.stack.addWidget(content)

        # tab 1: the vehicles
        page = QWidget()
        pv = QVBoxLayout(page)
        pv.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter_changed)
        bar.addWidget(self.search, 1)
        pv.addLayout(bar)
        opts = QHBoxLayout()
        self.follow = QCheckBox()
        self.follow.toggled.connect(self._follow_toggled)
        self.on_map = QCheckBox()
        self.on_map.setChecked(True)
        self.on_map.toggled.connect(self._map_toggled)
        opts.addWidget(self.follow)
        opts.addWidget(self.on_map)
        opts.addStretch(1)
        pv.addLayout(opts)
        self.rows = VehicleRows(self)
        self.proxy = VehicleProxy(self)
        self.proxy.setSourceModel(self.rows)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for c, w in enumerate(COL_WIDTHS, 1):       # fixed, so the name keeps the rest of the width
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.Fixed)
            hh.resizeSection(c, w)
        hh.setMinimumSectionSize(36)
        self.table.clicked.connect(self._row_clicked)
        pv.addWidget(self.table, 1)
        self.tabs.addTab(page, "")

        # tab 2: the alerts
        page = QWidget()
        av = QVBoxLayout(page)
        av.setContentsMargins(6, 6, 6, 6)
        self.alert_table = QTableWidget(0, 3)
        self.alert_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.alert_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.alert_table.verticalHeader().hide()
        self.alert_table.setAlternatingRowColors(True)
        self.alert_table.setWordWrap(True)
        ah = self.alert_table.horizontalHeader()
        ah.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.alert_table.doubleClicked.connect(self._alert_clicked)
        av.addWidget(self.alert_table, 1)
        arow = QHBoxLayout()
        self.seen_btn = QPushButton()
        self.seen_btn.clicked.connect(self._seen_selected)
        self.all_seen_btn = QPushButton()
        self.all_seen_btn.clicked.connect(self._all_seen)
        arow.addWidget(self.seen_btn)
        arow.addWidget(self.all_seen_btn)
        arow.addStretch(1)
        av.addLayout(arow)
        self.tabs.addTab(page, "")

        # tab 3: the trips
        page = QWidget()
        tv = QVBoxLayout(page)
        tv.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setLayoutDirection(Qt.LayoutDirection.LeftToRight)     # before the format: Qt reads it then
        self.date.setDisplayFormat("yyyy-MM-dd")
        self.date.dateChanged.connect(self._trips_changed)
        self.trip_dev = QComboBox()
        self.trip_dev.currentIndexChanged.connect(self._trips_changed)
        self.date_lbl, self.dev_lbl = QLabel(), QLabel()
        for w in (self.date_lbl, self.date, self.dev_lbl):
            top.addWidget(w)
        top.addWidget(self.trip_dev, 1)
        tv.addLayout(top)
        self.trip_table = QTableWidget(0, 6)
        self.trip_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.trip_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.trip_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.trip_table.verticalHeader().hide()
        self.trip_table.setAlternatingRowColors(True)
        th = self.trip_table.horizontalHeader()
        for c in range(6):
            th.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents if c < 3 else QHeaderView.ResizeMode.Stretch)
        th.setMinimumSectionSize(40)
        self.trip_table.itemSelectionChanged.connect(self._trip_selected)
        tv.addWidget(self.trip_table, 1)
        self.trip_sum = QLabel()
        self.trip_sum.setObjectName("GpsHint")
        self.trip_sum.setWordWrap(True)
        tv.addWidget(self.trip_sum)
        self.trip_xlsx = QPushButton()
        self.trip_xlsx.clicked.connect(self.export_excel)
        tv.addWidget(self.trip_xlsx)
        self.tabs.addTab(page, "")

        # >>> package C: tab 4, the replay of a day
        from .replay_panel import Part as ReplayPart

        self.replay = ReplayPart(self)
        self.replay.build()
        # <<< package C

        # >>> package R: trips drawn on the roads (the switch, the seventh column and the note of the Trips tab)
        from .roads_part import Part as RoadsPart

        self.roads = RoadsPart(self)
        self.roads.build()
        # <<< package R

        # the empty state
        empty = QFrame()
        empty.setObjectName("GpsCard")
        ev = QVBoxLayout(empty)
        ev.setContentsMargins(14, 14, 14, 14)
        ev.setSpacing(10)
        self.e_title, self.e_sub = QLabel(), QLabel()
        self.e_title.setObjectName("FleetTitle")
        self.e_sub.setObjectName("GpsHint")
        self.e_sub.setWordWrap(True)
        ev.addWidget(self.e_title)
        ev.addWidget(self.e_sub)
        self.e_steps = []
        for n in range(3):
            r = QHBoxLayout()
            r.setSpacing(8)
            num = QLabel(str(n + 1))
            num.setObjectName("FleetStep")
            num.setAlignment(Qt.AlignmentFlag.AlignCenter)
            num.setFixedSize(24, 24)
            txt = QLabel()
            txt.setWordWrap(True)
            r.addWidget(num, 0, Qt.AlignmentFlag.AlignTop)
            r.addWidget(txt, 1)
            ev.addLayout(r)
            self.e_steps.append(txt)
        ev.addStretch(1)
        self.stack.addWidget(empty)

        # the foot
        self.hint = QLabel()
        self.hint.setObjectName("GpsHint")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)
        foot = QHBoxLayout()
        self.rules_btn, self.phone_btn, self.xlsx_btn = QPushButton(), QPushButton(), QPushButton()
        self.rules_btn.clicked.connect(self.edit_rules)
        self.phone_btn.clicked.connect(self.open_phone_settings)
        self.xlsx_btn.clicked.connect(self.export_excel)
        for b in (self.rules_btn, self.phone_btn, self.xlsx_btn):
            foot.addWidget(b)
        v.addLayout(foot)
        self.setWidget(body)
        self.setMinimumWidth(340)

    def retext(self):
        """Every text again, in the language and direction now in use."""
        self.setWindowTitle(tr("Vehicles"))
        caps = {"moving": tr("Moving"), "stopped": tr("Stopped or parked"), "silent": tr("Silent"), "alerts": tr("Open alerts")}
        for k, c in self.cards.items():
            c.cap.setText(caps[k])
            c.setToolTip(tr("Show only these vehicles; press again to show all."))
        self.rows.set_heads([tr("Vehicle"), tr("Status"), tr("Speed (km/h)"), tr("Last confirmed"), tr("Battery"),
                             tr("Distance today (km)")])
        self.tabs.setTabText(0, tr("Vehicles"))
        self.tabs.setTabText(1, tr("Alerts"))
        self.tabs.setTabText(2, tr("Trips"))
        self.search.setPlaceholderText(tr("Search by name…"))
        self.follow.setText(tr("Follow on the map"))
        self.follow.setToolTip(tr("Keeps the map on the selected vehicle."))
        self.on_map.setText(tr("Show on the map"))
        self.alert_table.setHorizontalHeaderLabels([tr("Time"), tr("Vehicle"), tr("Alert")])
        self.seen_btn.setText(tr("Seen"))
        self.all_seen_btn.setText(tr("All seen"))
        self.date_lbl.setText(tr("Date"))
        self.dev_lbl.setText(tr("Vehicle"))
        self.trip_table.setHorizontalHeaderLabels([two_lines(tr(x)) for x in ("Trip start", "Trip end", "Duration", "Distance (km)",
                                                                              "Top speed (km/h)", "Stops")])
        self.trip_xlsx.setText(tr("Export to Excel"))
        self.replay.retext()                # package C
        self.roads.retext()                 # [roads]
        self.e_title.setText(tr("No vehicles yet"))
        self.e_sub.setText(tr("Vehicles appear here as soon as a driver starts a shift."))
        for lab, text in zip(self.e_steps, (tr("Press «Start vehicle tracking» and show the code to the drivers."),
                                            tr("Each driver installs the Biruni Field app from biruni-gis.com and scans the code with the phone's camera."),
                                            tr("The driver writes the vehicle's name, agrees, and presses «Start shift»."))):
            lab.setText(text)
        self.start_btn.setText(tr("Start vehicle tracking"))
        self.on_lbl.setText("● " + tr("Vehicle tracking is on"))
        self.qr_btn.setText(tr("Show the QR code"))
        self.stop_btn.setText(tr("Stop"))
        self.rules_btn.setText(tr("Alert rules"))
        self.phone_btn.setText(tr("Phone settings"))
        self.xlsx_btn.setText(tr("Excel"))
        self.layer.rename()
        self.look.retext()                  # [fleet look]
        self._fill_trip_devs()
        self._show_alerts()
        self._show_state()
        self.refresh_theme()

    def refresh_theme(self):
        from ..tracking import panel_qss
        from ..widgets import rtl_labels

        t = self.plugin.theme.tokens()
        self.widget().setStyleSheet(panel_qss(t) + _fleet_qss(t))
        self.rows.dim = QColor(t["text_dim"])
        self.replay.restyle()               # package C
        if self.rows.views:
            self.rows.dataChanged.emit(self.rows.index(0, 0), self.rows.index(len(self.rows.views) - 1, VehicleRows.COLS - 1))
        if is_rtl():
            rtl_labels(self)

    # ---- the service and the folder
    def _fp(self):
        """The field photos panel when it exists (None when it was never opened)."""
        mod = sys.modules.get(f"{__package__.rpartition('.')[0]}.field_photos.dock")
        return mod._DOCK.get(id(self.plugin)) if mod is not None else None

    def _server(self):
        fp = self._fp()
        return getattr(fp, "server", None) if fp is not None else None

    def _service_folder(self):
        fp = self._fp()
        try:
            if fp is not None:
                return fp._active_folder()
            from ..field_photos import folders

            return folders.folder_for()
        except Exception:  # noqa: BLE001 - no folder yet
            return ""

    def _veh_flag(self):
        fp = self._fp()
        try:
            from ..field_photos import policy

            return bool(policy.load(fp._cert_folder()).get("veh")) if fp is not None else False
        except Exception:  # noqa: BLE001 - the flag is only a hint
            return False

    def attach(self, folder=None):
        """Use this folder's tracks: the model is rebuilt from today's files, so a restart loses nothing."""
        folder = folder or self._service_folder()
        self.folder = folder
        self.model = FleetModel(folder)
        self.model.veh_flag = self._veh_flag()
        self.look.attach()                  # [fleet look]
        self._store = None
        names = {}
        if folder:
            from ..field_photos.shift_tracks import TrackStore, keep_days

            self._store = TrackStore(folder)
            try:
                self.model.log.purge(keep_days(folder))
                roadcache.purge(folder, keep_days(folder))          # [roads] the matched lines follow the tracks' retention
                fp = self._fp()
                if fp is not None:
                    names = {r["dev"]: r["name"] for r in fp._get_presence().rows() if r.get("name")}
                self.model.rebuild(self._store, names)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        self.sel = ""
        self._fill_trip_devs()
        self._show_alerts()
        self.refresh()

    def on_event(self, kind, item, folder=None):
        """One event of the service (kind pos, gap, shev, beat). Never raises: the field path must not be slowed."""
        if folder and folder != self.folder:
            self.attach(folder)
        new = self.model.feed(item)
        if new:
            self._pops += [a for a in new if a.get("pop")]
            if self._pops and not self._pop_timer.isActive():
                self._pop_timer.start()
            if self.isVisible():
                self._show_alerts()

    # ---- showing and hiding
    def showEvent(self, event):  # noqa: N802
        super().showEvent(event)
        if not self.folder:
            self.attach()
        self._ticks = 0
        self._clock.start()
        self._sync_watching()
        self.refresh()

    def hideEvent(self, event):  # noqa: N802
        super().hideEvent(event)
        self._clock.stop()
        self._sync_watching()
        self._clear_trip()
        self._drop_marker()

    def closeEvent(self, event):  # noqa: N802
        self._clock.stop()
        self._sync_watching()
        self.roads.clear_memory()           # [roads] the road data of OpenStreetMap lives only while the panel is open
        super().closeEvent(event)

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.WindowStateChange and obj is self.iface.mainWindow():
            self._sync_watching()
        return False

    def _sync_watching(self):
        """The phones send more often only while somebody looks: the panel is visible, the window is not minimised and
        the service runs. Anything else turns it off at once."""
        srv = self._server()
        want = bool(srv is not None and self.isVisible() and not self.iface.mainWindow().isMinimized())
        if self._watched is not None and self._watched is not srv:
            self._set_watching(self._watched, False)
            self._watched = None
        if srv is not None:
            if bool(getattr(srv, "watching", False)) != want:
                self._set_watching(srv, want)
            self._watched = srv if want else None
        return want

    @staticmethod
    def _set_watching(srv, on):
        try:
            srv.watching = bool(on)
        except AttributeError:
            pass

    # ---- the timer
    def _tick(self):
        if not self.isVisible():
            return
        self._ticks += 1
        self._sync_watching()
        if self.model.dirty or self._moving or self._ticks % IDLE_EVERY == 0:
            self.refresh()

    def refresh(self, now_ms=None):
        now = time.time() * 1000 if now_ms is None else now_ms
        views = self.model.views(now)
        new = self.model.tick(views, now)
        if new:
            self._pops += [a for a in new if a.get("pop")]
            if self._pops and not self._pop_timer.isActive():
                self._pop_timer.start()
            self._show_alerts()
        self._views = views
        self._moving = any(v["status"] == "moving" for v in views)
        self.rows.set_views(views)
        self._select_current()
        counts = self.model.counts(views, len(self.model.open_alerts()))
        for k, c in self.cards.items():
            c.num.setText(str(counts[k]))
        self._sync_watching()
        self._show_state()
        self.replay.refresh(views, now)     # package C
        if views and self.on_map.isChecked() and not self.replay.on_air():     # package C: not while a replay is on the layer
            self.layer.update(views)
        self.look.refresh(views, now)       # [fleet look]
        self._follow_step()
        return counts

    def _show_state(self):
        has = bool(self._views) or bool(self.model.alert_list)
        self.stack.setCurrentIndex(0 if has else 1)
        srv = self._server()
        on = srv is not None and self._veh_flag()
        self.start_btn.setVisible(not on)
        for w in (self.on_lbl, self.qr_btn, self.stop_btn):
            w.setVisible(on)
        self.e_steps[0].setText(tr("Press «Show the QR code» and show it to the drivers.") if on else
                                tr("Press «Start vehicle tracking» and show the code to the drivers."))
        self.strip_hint.setText(tr("Keep this computer and Biruni on to see the vehicles live. What they record "
                                   "meanwhile arrives when it is back.") if on else
                                tr("The drivers take no photos: the phone sends the vehicle's position by itself."))
        watching = bool(srv is not None and getattr(srv, "watching", False))
        self.hint.setVisible(watching)
        self.hint.setText(tr("The phones send more often while this panel is open."))

    # ---- filters
    def _card_clicked(self):
        src = self.sender()
        for k, c in self.cards.items():
            if c is not src:
                c.setChecked(False)
        self._apply_filter()

    def _filter_changed(self, _text):
        self._apply_filter()

    def _apply_filter(self):
        flt = next((k for k, c in self.cards.items() if c.isChecked()), "")
        self.proxy.set_filter(flt, self.search.text())
        self._select_current()

    def current_filter(self):
        return self.proxy.flt, self.proxy.text

    def visible_devs(self):
        return [self.rows.views[self.proxy.mapToSource(self.proxy.index(i, 0)).row()]["dev"] for i in range(self.proxy.rowCount())]

    # ---- selecting, zooming, following
    def _row_clicked(self, index):
        src = self.proxy.mapToSource(index)
        if 0 <= src.row() < len(self.rows.views):
            self.select(self.rows.views[src.row()]["dev"], zoom=True)

    def select(self, dev, zoom=False):
        self.sel = dev
        v = self._view_of(dev)
        if v is not None:
            self._select_current()
            if zoom and v["lat"] is not None:
                self._zoom_to(v["lon"], v["lat"])
                self._put_marker(v)
            if self.trip_dev.findData(dev) >= 0:
                self.trip_dev.setCurrentIndex(self.trip_dev.findData(dev))

    def _view_of(self, dev):
        return next((v for v in self._views if v["dev"] == dev), None)

    def _select_current(self):
        if not self.sel:
            return
        for i, v in enumerate(self.rows.views):
            if v["dev"] == self.sel:
                idx = self.proxy.mapFromSource(self.rows.index(i, 0))
                if idx.isValid() and not self.table.selectionModel().isRowSelected(idx.row(), QModelIndex()):
                    self.table.selectRow(idx.row())
                return

    def _zoom_to(self, lon, lat):
        canvas = self.iface.mapCanvas()
        pt = to_map_crs(lon, lat, canvas)
        if canvas.scale() > 20000:
            canvas.zoomScale(5000)
        canvas.setCenter(pt)
        canvas.refresh()

    def _put_marker(self, v):
        canvas = self.iface.mapCanvas()
        mk = getattr(self, "_marker", None)
        if mk is None or sip.isdeleted(mk):
            mk = self._marker = QgsVertexMarker(canvas)
            mk.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
            mk.setIconSize(22)
            mk.setPenWidth(3)
            mk.setColor(QColor(self.plugin.theme.tokens()["accent"]))
        mk.setCenter(to_map_crs(v["lon"], v["lat"], canvas))
        mk.show()

    def _drop_marker(self):
        mk = getattr(self, "_marker", None)
        if mk is not None and not sip.isdeleted(mk):
            self.iface.mapCanvas().scene().removeItem(mk)
        self._marker = None

    def _follow_toggled(self, on):
        v = self._view_of(self.sel)
        if on and v is not None and v["lat"] is not None:
            self._zoom_to(v["lon"], v["lat"])
        if not on:
            self._drop_marker()

    def _follow_step(self):
        """Keep the selected vehicle on the map: the map moves only when the vehicle leaves its central part."""
        v = self._view_of(self.sel)
        if not self.sel or v is None or v["lat"] is None:
            return
        canvas = self.iface.mapCanvas()
        self._put_marker(v)
        if not self.follow.isChecked():
            return
        pt = to_map_crs(v["lon"], v["lat"], canvas)
        ext = canvas.extent()
        k = (1 - FOLLOW_INNER) / 2
        if not (ext.xMinimum() + k * ext.width() <= pt.x() <= ext.xMaximum() - k * ext.width()
                and ext.yMinimum() + k * ext.height() <= pt.y() <= ext.yMaximum() - k * ext.height()):
            canvas.setCenter(pt)
            canvas.refresh()

    # ---- the map layer
    def _map_toggled(self, on):
        if on:
            self.layer.ensure()
            self.layer.update(self._views)
        else:
            self.layer.remove()

    def _layer_gone(self):
        """The user deleted the layer: it stays away until "Show on the map" is ticked again."""
        self.on_map.blockSignals(True)
        self.on_map.setChecked(False)
        self.on_map.blockSignals(False)

    def _project_changed(self, *_a):
        """A new project, or one just opened: the layer went with the old one and comes back with the next refresh
        (unless the user had turned it off)."""
        self.layer._forget()
        if self._server() is None:     # with receiving on, the service still writes to the folder it started with
            self._detach()
        if self.isVisible():
            QTimer.singleShot(0, self._after_project)

    def _detach(self):
        """Let go of the folder of the project that was closed: its vehicles are not drawn on the next one, and no rule
        or place is saved into it. The next refresh or showing attaches the new project's folder."""
        self._clear_trip()
        self._drop_marker()
        self.folder, self._store, self.sel = "", None, ""
        self.model = FleetModel()
        self._pops = []
        self._trip_cache = {}

    def _after_project(self):
        if not sip.isdeleted(self) and self.isVisible():
            if self.folder:
                self.refresh()
            else:
                self.attach()

    # ---- alerts
    def _show_alerts(self):
        t = self.alert_table
        t.setRowCount(0)
        today = dt.datetime.now().date()
        items = self.model.alert_list[:200]
        t.setRowCount(len(items))
        for i, a in enumerate(items):
            when = dt.datetime.fromtimestamp(a["t"] / 1000)
            cells = (clock_text(a["t"], when.date() != today), isolate(a["name"] or a["dev"][:8]), alert_text(a))
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setData(Qt.ItemDataRole.UserRole, a["id"])
                it.setTextAlignment(int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading))
                if not a["seen"]:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                it.setToolTip(safe_shown(a["name"]))
                t.setItem(i, c, it)
        t.resizeRowsToContents()
        n = len(self.model.open_alerts())
        self.tabs.setTabText(1, tr("Alerts") + (f" ({n})" if n else ""))

    def _selected_alert_ids(self):
        return list({self.alert_table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.alert_table.selectionModel().selectedRows()})

    def _seen_selected(self):
        for aid in self._selected_alert_ids():
            self.model.mark_seen(aid)
        self._show_alerts()
        self.refresh()

    def _all_seen(self):
        self.model.mark_all_seen()
        self._show_alerts()
        self.refresh()

    def _alert_clicked(self, index):
        aid = self.alert_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
        a = next((x for x in self.model.alert_list if x["id"] == aid), None)
        if a is None:
            return
        if a.get("lat") is not None and a.get("lon") is not None:
            self._zoom_to(a["lon"], a["lat"])
        else:
            self.select(a["dev"], zoom=True)

    def _announce(self, alert_list):
        bar = getattr(self.iface, "messageBar", lambda: None)()
        if bar is None or not alert_list:
            return
        text = alert_text(alert_list[0]) if len(alert_list) == 1 else tr("{n} new vehicle alerts.").format(n=len(alert_list))
        bar.pushWarning(tr("Vehicles"), bar_text(text))

    def _flush_pops(self):
        pops, self._pops = self._pops, []
        self._announce(pops)

    # ---- trips
    def _fill_trip_devs(self):
        cur = self.trip_dev.currentData()
        self.trip_dev.blockSignals(True)
        self.trip_dev.clear()
        self.trip_dev.addItem(tr("All vehicles"), "")
        for v in sorted(self._views or self.model.views(time.time() * 1000), key=lambda v: v["label"].lower())[:3000]:
            self.trip_dev.addItem(v["label"], v["dev"])
        i = self.trip_dev.findData(cur)
        self.trip_dev.setCurrentIndex(max(0, i))
        self.trip_dev.blockSignals(False)

    def _tab_changed(self, i):
        if i != 2:
            self._clear_trip()
        else:
            self._fill_trip_devs()
            self._trips_changed()

    def _trips_changed(self, *_a):
        self._clear_trip()
        t = self.trip_table
        t.setRowCount(0)
        self._trip_rows, self._trip_devs = [], []           # [roads]
        if self._store is None:
            self.trip_sum.setText("")
            return
        day = self.date.date().toString("yyyy-MM-dd")
        dev = self.trip_dev.currentData()
        if dev:
            res = {dev: dict(self.model.trips_of(self._store, dev, day), label=self.trip_dev.currentText())}
        else:
            devs = set()
            for d in trips.utc_days_around(day):
                devs.update(self._store.devices(d))
            if len(devs) > 300:
                self.trip_sum.setText(tr("There are too many vehicles to list at once: choose one."))
                return
            res = self.model.day_summary(self._store, day)
        self._trip_cache = res
        rows = []
        for d, r in res.items():
            for trip in r["trips"]:
                rows.append((trip["t0"], d, r["label"], trip))
        rows.sort(key=lambda x: (x[2].lower(), x[0]))
        t.setRowCount(len(rows))
        for i, (_t0, d, label, trip) in enumerate(rows):
            cells = (clock_text(trip["t0"]), clock_text(trip["t1"]) + (" …" if trip["open"] else ""), report.hms(trip["dur_s"]),
                     f"{trip['dist_km']:.1f}" + (" +" if trip["partial"] else ""),
                     "-" if trip["top_kmh"] is None else str(round(trip["top_kmh"])), str(len(trip["stops"])))
            if not dev:
                cells = (isolate(label) + "  " + cells[0],) + cells[1:]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                it.setTextAlignment(int(Qt.AlignmentFlag.AlignCenter if c else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeading))
                t.setItem(i, c, it)
        self._trip_rows = [x[3] for x in rows]
        self._trip_devs = [x[1] for x in rows]              # [roads]
        tot = trips.totals([x[3] for x in rows], [s for r in res.values() for s in r["stops"]], [g for r in res.values() for g in r["gaps"]])
        if not rows:
            self.trip_sum.setText(tr("No trips on this day."))
        else:
            text = tr("{n} trips, {km} km, driving {time}").format(n=tot["trips"], km=f"{tot['dist_km']:.1f}", time=report.hms(tot["drive_s"]))
            if tot["partial"]:
                text += "\n" + tr("Some of the way is unknown, so the distance is a lower bound.")
            self.trip_sum.setText(text)
        self.roads.after_rows(rows, dev or "")              # [roads] the seventh column, and the day matched in the background

    def _trip_selected(self):
        rows = self.trip_table.selectionModel().selectedRows()
        if rows and 0 <= rows[0].row() < len(self._trip_rows):
            i = rows[0].row()
            self.draw_trip(self._trip_rows[i], self.roads.on_select(self._trip_devs[i], self._trip_rows[i]))     # [roads]

    def draw_trip(self, trip, match=None, zoom=True):
        """The trip on the map: recorded parts solid, unknown parts dashed, and the map moves to it. match: the trip's match to
        the roads (roads_part), drawn instead of the straight recorded line; zoom=False leaves the map where it is."""
        self._clear_trip()
        canvas = self.iface.mapCanvas()
        box = None
        for kind, color, style in (("rec", "#2B7FFF", Qt.PenStyle.SolidLine), ("gap", "#E8A33D", Qt.PenStyle.DashLine)):
            lines = [[QgsPointXY(x, y) for x, y in s["coords"]] for s in trip["segments"] if s["kind"] == kind and len(s["coords"]) > 1]
            if not lines:
                continue
            geom = QgsGeometry.fromMultiPolylineXY(lines)
            if not (kind == "rec" and match is not None):    # [roads] a matched trip is drawn by the roads part below
                rb = QgsRubberBand(canvas, Qgis.GeometryType.Line)
                rb.setColor(QColor(color))
                rb.setWidth(4)
                rb.setLineStyle(style)
                rb.setToGeometry(geom, WGS84)
                self._shown_trip.append(rb)
            xf = QgsCoordinateTransform(WGS84, canvas.mapSettings().destinationCrs(), QgsProject.instance().transformContext())
            g2 = QgsGeometry(geom)
            g2.transform(xf)
            r = g2.boundingBox()
            if box is None:
                box = r
            else:
                box.combineExtentWith(r)
        for lon, lat in ((trip["lon0"], trip["lat0"]), (trip["lon1"], trip["lat1"])):
            mk = QgsVertexMarker(canvas)
            mk.setCenter(to_map_crs(lon, lat, canvas))
            mk.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
            mk.setIconSize(10)
            mk.setPenWidth(3)
            mk.setColor(QColor("#2B7FFF"))
            self._shown_trip.append(mk)
        if self.roads.enabled():                                                            # [roads]
            self._shown_trip += self.roads.items(trip, match, canvas)                       # [roads]
        if zoom and box is not None and not box.isNull():
            box.scale(1.3)
            canvas.setExtent(box)
            canvas.refresh()

    def _clear_trip(self):
        scene = self.iface.mapCanvas().scene()
        for item in self._shown_trip:
            if not sip.isdeleted(item):
                scene.removeItem(item)
        self._shown_trip = []

    # ---- buttons
    def _open_fp(self):
        fp = self._fp()
        if fp is None:
            from ..field_photos.dock import open_dock

            fp = open_dock(self.plugin)
        return fp

    def _ask(self, text):
        from qgis.PyQt.QtWidgets import QMessageBox

        box = QMessageBox(QMessageBox.Icon.Question, tr("Vehicle tracking"), text, parent=self)
        yes = box.addButton(tr("Continue"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        run_dialog(box)
        return box.clickedButton() is yes

    def start_tracking(self):
        """The connection, the vehicle flag and the code for the drivers, in one press."""
        fp = self._open_fp()
        self.show()
        self.raise_()                       # the photos panel may have just been made: this one stays in front
        why = start.start(fp, self._ask) if fp is not None else tr("The connection to the phones could not be started.")
        if why is None:
            return False
        if why:
            self.iface.messageBar().pushWarning(tr("Vehicle tracking"), bar_text(why))
            self._show_state()
            return False
        self.attach()
        if not start.saved_project():
            self.iface.messageBar().pushInfo(tr("Vehicle tracking"), tr("Save the project: tracking then starts again "
                                                                        "by itself when you open it."))
        self.show_qr()
        return True

    def stop_tracking(self):
        """The flag goes off; the connection stays, a photo team may be using it."""
        fp = self._fp()
        if fp is None or not self._ask(tr("The phones will no longer send as vehicles. What was recorded stays, and "
                                          "receiving photos goes on. Stop vehicle tracking?")):
            return False
        try:
            start.set_flag(fp, False)
        except (OSError, ValueError) as e:
            self.iface.messageBar().pushWarning(tr("Vehicle tracking"), bar_text(tr("It could not be done: {e}").format(e=e)))
            return False
        self.model.veh_flag = False
        self._show_state()
        return True

    def open_phone_settings(self):
        fp = self._open_fp()
        return fp._open_tracking() if fp is not None else None

    def show_qr(self):
        """The QR code of the field photos panel, as a picture to show to the drivers."""
        fp = self._open_fp()
        if fp is None or getattr(fp, "server", None) is None:
            return False
        if not getattr(fp, "_qr_url", ""):            # an own address still connecting, or one code per member
            self.iface.messageBar().pushInfo(tr("Vehicle tracking"), tr("The code is not ready yet. It appears in the "
                                             "Field Photos panel; with one code per member, choose the member there."))
            return False
        from qgis.PyQt.QtGui import QPixmap as Pm
        from qgis.PyQt.QtWidgets import QDialog

        dlg = QDialog(self)
        dlg.setWindowTitle(tr("QR code for the drivers"))
        v = QVBoxLayout(dlg)
        lab = QLabel()
        lab.setPixmap(Pm.fromImage(fp._qr_card(vehicles=True)).scaledToWidth(420, Qt.TransformationMode.SmoothTransformation))
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(lab)
        row = QHBoxLayout()
        save, close = QPushButton(tr("Save image")), QPushButton(tr("Close"))
        save.clicked.connect(self._save_qr)
        close.clicked.connect(dlg.accept)
        row.addStretch(1)
        row.addWidget(save)
        row.addWidget(close)
        v.addLayout(row)
        return run_dialog(dlg)

    def _save_qr(self):
        self._fp()._qr_save(vehicles=True)

    def edit_rules(self):
        from .rules_dialog import RulesDialog

        dlg = RulesDialog(self.model.engine.rules, self, places=self.model.places.records())      # fleet-B
        if not run_dialog(dlg):
            return None
        if dlg.places_changed:                                                                      # fleet-B
            self.set_places(dlg.places())                                                           # fleet-B
        return self.set_rules(dlg.rules())

    def set_places(self, plist):                                                                    # fleet-B
        """Take a new list of named places and keep it next to the photos."""
        from . import places as places_mod

        try:
            saved = places_mod.save_places(self.folder, plist) if self.folder else places_mod.sanitize_places({"places": plist})
        except OSError as e:
            self._say(tr("The places could not be saved: {e}").format(e=e))
            return None
        self.model.set_places(saved)
        return saved

    def set_rules(self, rules):
        """Take new rules and keep them next to the photos."""
        try:
            saved = alerts.save_rules(self.folder, rules) if self.folder else alerts.sanitize_rules(rules)
        except OSError as e:
            self._say(tr("The rules could not be saved: {e}").format(e=e))
            return None
        self.model.set_rules(saved)
        return saved

    def _say(self, text):
        bar = getattr(self.iface, "messageBar", lambda: None)()
        if bar is not None:
            bar.pushWarning(tr("Vehicles"), bar_text(text))

    def export_excel(self, path=None):
        """The day's workbook (the day of the Trips tab). Returns the path, or None."""
        day = self.date.date().toString("yyyy-MM-dd")
        if self._store is None:        # said before a file is asked for
            self._say(tr("There are no tracks to report yet: no photo folder is open. Start vehicle tracking first."))
            return None
        if not isinstance(path, str):
            default = os.path.join(self.folder or os.path.expanduser("~"), "fleet", f"vehicles-{day}.xlsx")
            try:
                os.makedirs(os.path.dirname(default), exist_ok=True)
            except OSError:
                default = os.path.join(os.path.expanduser("~"), os.path.basename(default))
            path, _ = QFileDialog.getSaveFileName(self, tr("Vehicles report"), default, "Excel (*.xlsx)")
            if not path:
                return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            summary = self.model.day_summary(self._store, day)
            day_alerts = self.model.alerts_of_day(day)      # package C: from the log, so any day is right
            look = getattr(self.model, "vehicles", {}) or {}
            types = {d: v.get("type", "") for d, v in look.items() if v.get("type")}
            pl = self.model.places
            visits = (day_visits(self._store, list(summary), day, pl.inside) if pl else None)
            report.write_workbook(path, day, summary, day_alerts, types=types, visits=visits, roads=self.roads.report_data(summary, day))     # [roads]
        except PermissionError:
            self._say(tr("The file is open in another program. Close it and try again."))
            return None
        except (OSError, ValueError) as e:
            self._say(tr("The report could not be saved: {e}").format(e=e))
            return None
        finally:
            QApplication.restoreOverrideCursor()
        bar = getattr(self.iface, "messageBar", lambda: None)()
        if bar is not None:
            bar.pushSuccess(tr("Vehicles"), bar_text(tr("The report was saved: {path}").format(path=path)))
        return path

    # ---- closing
    def shutdown(self):
        self._clock.stop()
        self._pop_timer.stop()
        self._sync_watching()
        srv = self._server()
        if srv is not None:
            self._set_watching(srv, False)
        self._clear_trip()
        self._drop_marker()
        self.look.shutdown()                # [fleet look]
        self.replay.shutdown()              # package C
        self.roads.shutdown()               # [roads]
        self.layer.remove()
        self.layer.disconnect_project()
        try:
            self.iface.mainWindow().removeEventFilter(self)
            QgsProject.instance().readProject.disconnect(self._project_changed)
            QgsProject.instance().cleared.disconnect(self._project_changed)
        except (TypeError, RuntimeError):
            pass


# ---- the panel of a plugin instance
_DOCK = {}


def open_dock(plugin):
    d = _DOCK.get(id(plugin))
    if d is None:
        d = FleetDock(plugin)
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
        plugin.iface.mainWindow().resizeDocks([d], [520], Qt.Orientation.Horizontal)    # wide enough for the six columns
        d.refresh_theme()
        _DOCK[id(plugin)] = d
        QgsApplication.instance().aboutToQuit.connect(d.shutdown)
    if d.isFloating():
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
    d.show()
    d.raise_()
    return d


def close_dock(plugin):
    d = _DOCK.pop(id(plugin), None)
    if d is not None:
        d.shutdown()
        plugin.iface.mainWindow().removeDockWidget(d)
        d.deleteLater()


def feed(plugin, kind, item, folder=None):
    """What the field photos service received (kind pos, gap, shev or beat). Called only when this module is loaded."""
    d = _DOCK.get(id(plugin))
    if d is not None:
        try:
            d.on_event(kind, item, folder)
        except Exception:  # noqa: BLE001 - the field path must never fail because of this panel
            pass
