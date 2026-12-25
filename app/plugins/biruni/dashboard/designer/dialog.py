"""The dashboard designer: three steps (choose the data, design, publish), the same design shown for a computer, a phone and a wall.

All the work on data runs in ``ui_kit.jobs.JobRunner`` tasks over snapshots; the dialog itself only paints and edits the
definition. Personal columns are never read, shown or offered unless the user takes them out of the list in step 1.
"""
import copy

from qgis.core import Qgis, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import (QDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea,
                                 QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from ... import icons
from ...i18n import tr
from ...share import columns
from .. import private_note
from ...ui_kit import fmt, numbers, sources
from ...ui_kit import tokens as tk
from ...ui_kit.banner import Banner
from ...ui_kit.chips import Chip, Segmented
from ...ui_kit.flow import FlowLayout
from ...ui_kit.jobs import JobRunner
from ...ui_kit.qss import kit_qss
from ...ui_kit.safe import Connections, alive
from ...ui_kit.sentence import Slot
from .. import model
from .. import profiler as pf
from .. import templates_catalog as tc
from . import render, work
from .canvas import VisualCanvas
from .cards import BlankCard, ProposalCard, Stepper
from .inspector import TYPE_NAMES, Inspector
from .state import SIZES, DesignState

ROOT = "BiruniDesigner"
THEMES = {"biruni-light": "Light", "biruni-dark": "Dark", "desert": "Desert", "ocean": "Ocean", "high-contrast": "High contrast",
          "tv-wall": "TV wall"}
VIEW_NAMES = {"desktop": "Computer", "phone": "Phone", "wall": "Wall"}
DATE_NAMES = {"both": "Both calendars", "greg": "Gregorian", "hijri": "Hijri"}
ORDER = ("kpi", "gauge", "bar", "pie", "line", "area", "sparkline", "table", "map", "choropleth", "progress", "leaderboard",
         "photos", "filter", "text", "feed")
TOP_PROPOSALS = 4
COMMIT_MS = 500
DATA_MS = 250


def vector_layers():
    return [x for x in QgsProject.instance().mapLayers().values() if isinstance(x, QgsVectorLayer) and x.isValid()]


def biggest(layers):
    """The id of the layer with the most features (the one most likely to be what the dashboard is about)."""
    best = layers[0]
    for x in layers[1:]:
        if x.featureCount() > best.featureCount():
            best = x
    return best.id()


class DesignerDialog(QDialog):
    saved = pyqtSignal(str)

    def __init__(self, plugin, definition=None, parent=None):
        super().__init__(parent)
        self.plugin = plugin
        self.setObjectName(ROOT)
        self.setWindowTitle(tr("Dashboard designer"))
        self.setMinimumSize(820, 560)
        self.resize(1180, 760)
        self._conns = Connections()
        self._closed = False
        self.state = None
        self.profiles = []
        self.proposals = []
        self.chosen = []              # layer ids chosen in step 1
        self.zones = ""               # the zones layer ("" = automatic, "-" = none)
        self._info = {}               # lid -> {fields, personal, title}
        self._reach = 0
        self._more = False
        self._pending = set()         # card ids whose numbers are being waited for
        self._all = True
        self._data = {}
        self._cards = {}
        self.advanced = False
        self.published = False
        self.last_id = ""
        self._saved_dump = None

        self.jp = JobRunner(self, 0)
        self.jd = JobRunner(self, DATA_MS)
        self.js = JobRunner(self, 300)
        self.jt = JobRunner(self, 0)
        self._conns.connect(self.jp.done, self._profiled)
        self._conns.connect(self.jp.failed, self._profile_failed)
        self._conns.connect(self.jd.done, self._computed)
        self._conns.connect(self.jd.failed, self._compute_failed)
        self._conns.connect(self.js.done, self._shaped)
        self._conns.connect(self.jt.done, self._thumbs)
        self._tcommit = QTimer(self)
        self._tcommit.setSingleShot(True)
        self._tcommit.setInterval(COMMIT_MS)
        self._conns.connect(self._tcommit.timeout, self._commit)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stepper = Stepper([tr("Choose the data"), tr("Design"), tr("Publish")])
        head = QFrame()
        head.setObjectName("KitHeader")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(16, 4, 16, 4)
        hl.addWidget(self.stepper, 1)
        root.addWidget(head)
        self.stack = QStackedWidget()
        self.stack.setObjectName("KitBody")
        root.addWidget(self.stack, 1)
        self.stack.addWidget(self._build_data())
        self.stack.addWidget(self._build_design())
        self.stack.addWidget(self._build_publish())
        foot = QFrame()
        foot.setObjectName("KitFooter")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(16, 8, 16, 8)
        self.advanced_b = QPushButton(tr("Advanced editor"))
        self.advanced_b.setObjectName("Secondary")
        self.advanced_b.setAutoDefault(False)
        self.advanced_b.setToolTip(tr("Open the full editor with every setting"))
        self.advanced_b.clicked.connect(self._advanced)
        fl.addWidget(self.advanced_b)
        fl.addStretch(1)
        self.back_b = QPushButton(tr("Back"))
        self.back_b.setObjectName("Secondary")
        self.back_b.clicked.connect(self._back)
        self.next_b = QPushButton(tr("Next"))
        self.next_b.setObjectName("Primary")
        self.next_b.setDefault(False)
        self.next_b.setAutoDefault(False)
        self.next_b.clicked.connect(self._next)
        fl.addWidget(self.back_b)
        fl.addWidget(self.next_b)
        root.addWidget(foot)
        self._conns.connect(self.stepper.picked, self._goto)

        for seq, slot in ((QKeySequence.StandardKey.Undo, self._undo), (QKeySequence.StandardKey.Redo, self._redo),
                          (QKeySequence("Ctrl+Shift+Z"), self._redo)):
            sc = QShortcut(seq, self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            self._conns.connect(sc.activated, slot)
        tk.theme_listen(plugin, self.refresh_theme)
        self.refresh_theme()
        self.open_definition(definition)

    # ============================================================ theme ======================================================
    def refresh_theme(self):
        if self._closed:
            return
        t = tk.tokens(self.plugin)
        qss = kit_qss(t, ROOT) + f"""
#{ROOT} QLabel#Hint {{ color: {t['text_dim']}; }}
#{ROOT} QLabel#Title {{ font-size: 15pt; font-weight: 700; color: {t['text']}; }}
#{ROOT} QToolButton#Tool {{ background: {t['button']}; border: 1px solid {t['control_border']}; border-radius: 6px; padding: 4px 8px; }}
#{ROOT} QToolButton#Tool:hover {{ background: {t['hover']}; }}
#{ROOT} QToolButton#Tool:disabled {{ border-color: {t['border']}; }}
#{ROOT} QScrollArea#Side {{ background: {t['panel']}; border: none; border-inline-start: 1px solid {t['border']}; }}
#{ROOT} QWidget#SideBody {{ background: {t['panel']}; }}
#{ROOT} QLineEdit, #{ROOT} QSpinBox, #{ROOT} QDoubleSpinBox, #{ROOT} QPlainTextEdit {{ background: {t['base']}; color: {t['text']};
    border: 1px solid {t['control_border']}; border-radius: 6px; padding: 3px 6px; min-height: 22px; }}
""" + numbers.plain_qss("#" + ROOT)
        if self.styleSheet() != qss:
            self.setStyleSheet(qss)
        self._icons(t)
        self.update()

    def _icons(self, t):
        for b, name in ((self.undo_b, "arrow-back-up"), (self.redo_b, "arrow-forward-up"), (self.add_b, "plus")):
            b.setIcon(icons.icon(name, t["icon"], t["icon_disabled"], t["accent"]))
        self.canvas.update()

    # ============================================================ pages ======================================================
    def _build_data(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(24, 16, 24, 8)
        col.setSpacing(10)
        title = QLabel(tr("What is the dashboard about?"))
        title.setObjectName("Title")
        col.addWidget(title)
        hint = QLabel(tr("Choose the layers, then pick the dashboard you like. You can change everything afterwards."))
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        col.addWidget(hint)
        self.layer_host = QWidget()
        self.layer_flow = FlowLayout(self.layer_host)
        self.layer_flow.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self.layer_host)
        row = QHBoxLayout()
        self.zone_label = QLabel(tr("Compare places using"))
        self.zone_slot = Slot("")
        self.zone_slot.setAccessibleName(tr("Zones layer"))
        self._conns.connect(self.zone_slot.chosen, self._zones_chosen)
        row.addWidget(self.zone_label)
        row.addWidget(self.zone_slot)
        row.addStretch(1)
        col.addLayout(row)
        self.privacy = Banner("info", "", tr("Review"))
        self._conns.connect(self.privacy.action, self._review)
        self.privacy.hide()
        col.addWidget(self.privacy)
        self.note = Banner("warning", "")
        self.note.hide()
        col.addWidget(self.note)
        self.scroll1 = QScrollArea()
        self.scroll1.setObjectName("KitScroll")
        self.scroll1.setWidgetResizable(True)
        self.scroll1.setFrameShape(QFrame.Shape.NoFrame)
        self.prop_host = QWidget()
        self.prop_host.setObjectName("KitBody")
        self.prop_flow = FlowLayout(self.prop_host, 14, 14)
        self.prop_flow.setContentsMargins(2, 4, 2, 12)
        self.scroll1.setWidget(self.prop_host)
        col.addWidget(self.scroll1, 1)
        self.status = QLabel("")
        self.status.setObjectName("Hint")
        col.addWidget(self.status)
        return page

    def _build_design(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("KitHeader")
        flow = FlowLayout(bar, 8, 6)
        flow.setContentsMargins(16, 8, 16, 8)
        self.title_e = QLineEdit()
        self.title_e.setPlaceholderText(tr("Dashboard title"))
        self.title_e.setMinimumWidth(200)
        self.title_e.setAccessibleName(tr("Dashboard title"))
        self._conns.connect(self.title_e.editingFinished, self._title_edited)
        flow.addWidget(self.title_e)
        self.view_seg = Segmented()
        self.view_seg.set_items([(k, tr(v)) for k, v in VIEW_NAMES.items()])
        self.view_seg.setMinimumWidth(240)
        self._conns.connect(self.view_seg.changed, self._view_changed)
        flow.addWidget(self.view_seg)
        self.undo_b = self._tool(tr("Undo"), self._undo)
        self.redo_b = self._tool(tr("Redo"), self._redo)
        flow.addWidget(self.undo_b)
        flow.addWidget(self.redo_b)
        self.add_b = QToolButton()
        self.add_b.setObjectName("Tool")
        self.add_b.setText(tr("Add a component"))
        self.add_b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.add_b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QMenu(self.add_b)
        for t in ORDER:
            a = self.add_menu.addAction(tr(TYPE_NAMES[t]))
            a.setData(t)
            self._conns.connect(a.triggered, self._add_clicked)
        self.add_b.setMenu(self.add_menu)
        flow.addWidget(self.add_b)
        self.theme_slot = Slot("")
        self.theme_slot.set_items([(k, tr(v)) for k, v in THEMES.items()], "biruni-light")
        self.theme_slot.setAccessibleName(tr("Theme"))
        self._conns.connect(self.theme_slot.chosen, self._theme_chosen)
        flow.addWidget(self.theme_slot)
        self.more_b = QToolButton()
        self.more_b.setObjectName("Tool")
        self.more_b.setText(tr("Settings"))
        self.more_b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self.more_b)
        for k, v in DATE_NAMES.items():
            a = self.more_menu.addAction(tr("Dates: {mode}").format(mode=tr(v)))
            a.setData(k)
            self._conns.connect(a.triggered, self._dates_clicked)
        self.kmin_action = self.more_menu.addAction(tr("Hide small groups…"))
        self._conns.connect(self.kmin_action.triggered, self._kmin_clicked)
        self.more_b.setMenu(self.more_menu)
        flow.addWidget(self.more_b)
        col.addWidget(bar)
        self.problems = Banner("warning", "")
        self.problems.hide()
        pw = QWidget()
        pl = QVBoxLayout(pw)
        pl.setContentsMargins(16, 6, 16, 0)
        pl.addWidget(self.problems)
        col.addWidget(pw)
        body = QHBoxLayout()
        body.setSpacing(0)
        self.canvas_scroll = QScrollArea()
        self.canvas_scroll.setObjectName("KitScroll")
        self.canvas_scroll.setWidgetResizable(True)
        self.canvas_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.canvas = VisualCanvas()
        self.canvas_scroll.setWidget(self.canvas)
        self._conns.connect(self.canvas.selected, self._selected)
        self._conns.connect(self.canvas.changed, self._layout_changed)
        self._conns.connect(self.canvas.delete_asked, self._remove)
        self._conns.connect(self.canvas.duplicate_asked, self._duplicate)
        body.addWidget(self.canvas_scroll, 1)
        self.side = QScrollArea()
        self.side.setObjectName("Side")
        self.side.setWidgetResizable(True)
        self.side.setFrameShape(QFrame.Shape.NoFrame)
        self.side.setFixedWidth(330)
        self.inspector = Inspector()
        self.inspector.setObjectName("SideBody")
        self.side.setWidget(self.inspector)
        self._conns.connect(self.inspector.edited, self._edited)
        self._conns.connect(self.inspector.remove, self._remove)
        self._conns.connect(self.inspector.duplicate, self._duplicate)
        body.addWidget(self.side)
        host = QWidget()
        host.setLayout(body)
        col.addWidget(host, 1)
        return page

    def _tool(self, tip, slot):
        b = QToolButton()
        b.setObjectName("Tool")
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.clicked.connect(slot)
        return b

    def _build_publish(self):
        page = QWidget()
        self.pub_col = QVBoxLayout(page)
        self.pub_col.setContentsMargins(24, 16, 24, 16)
        self.pub_col.setSpacing(10)
        self.pub_view = None
        return page

    # ======================================================== layers and profiles ============================================
    def info(self, lid):
        """{fields: [(name, kind, alias)] without personal columns, personal: set, title} of a layer (made once)."""
        inf = self._info.get(lid)
        if inf is not None:
            return inf
        layer = QgsProject.instance().mapLayer(lid)
        if not isinstance(layer, QgsVectorLayer):
            return {"fields": [], "personal": set(), "all": [], "title": lid}
        from ...pubmap.build import fields_of

        snap = sources.snapshot(layer)
        flagged = {d["name"] for d in fields_of(layer) if d["personal"]}
        mine = columns.marks(layer)      # what the user decided, kept with the layer; a saved dashboard's own list too
        flagged |= {n for n in self._listed(lid) if mine.get(n) is not False}
        inf = {"all": [f for f in snap.fields if f[1] != "other"], "flagged": flagged, "personal": set(flagged),
               "title": layer.name()}
        inf["fields"] = [f for f in inf["all"] if f[0] not in inf["personal"]]
        self._info[lid] = inf
        return inf

    def _listed(self, lid):
        """The personal columns the dashboard in hand already lists for this layer."""
        d = self.state.d if self.state is not None else {}
        return {n for sid, s in (d.get("sources") or {}).items() if s.get("layer") == lid
                for n in (d.get("private") or {}).get(sid) or ()}

    def fields_of(self, lid):
        return self.info(lid)["fields"]

    def layer_name(self, lid):
        layer = QgsProject.instance().mapLayer(lid)
        return layer.name() if layer is not None else lid

    def _fill_layers(self):
        while self.layer_flow.count():
            it = self.layer_flow.takeAt(0)
            if it.widget() is not None:
                it.widget().deleteLater()
        layers = vector_layers()
        for lyr in layers:
            c = Chip(lyr.name(), checkable=True)
            c.setProperty("lid", lyr.id())
            c.setChecked(lyr.id() in self.chosen)
            self._conns.connect(c.toggled, self._layer_toggled)
            self.layer_flow.addWidget(c)
        self.layer_host.setVisible(bool(layers))
        if not layers:
            self._note(tr("The project has no layers yet. Add a layer first."), True)

    def _note(self, text, show=True):
        self.note.set_text(text)
        self.note.setVisible(bool(show and text))

    def _layer_toggled(self, _on):
        c = self.sender()
        lid = c.property("lid")
        if lid is None:
            return
        if c.isChecked() and lid not in self.chosen:
            self.chosen.append(lid)
        elif not c.isChecked() and lid in self.chosen:
            self.chosen.remove(lid)
        self._profile()

    def _zones_chosen(self, key):
        self.zones = key
        self._profile()

    def _fill_zones(self):
        polys = [(x.id(), x.name()) for x in vector_layers() if x.geometryType() == Qgis.GeometryType.Polygon]
        items = [("", tr("Automatic")), ("-", tr("None"))] + polys
        self.zone_slot.set_items(items, self.zones)
        self.zone_label.setVisible(bool(polys))
        self.zone_slot.setVisible(bool(polys))

    def _profile(self):
        """Read the chosen layers (in the background) and make the proposals."""
        self._fill_zones()
        ids = [lid for lid in self.chosen if isinstance(QgsProject.instance().mapLayer(lid), QgsVectorLayer)]
        self._clear_props()
        if not ids:
            self.status.setText(tr("Choose at least one layer."))
            self.privacy.hide()
            self._add_blank_only()
            return
        self.status.setText(tr("Reading your data…"))
        snaps = [sources.snapshot(QgsProject.instance().mapLayer(lid)) for lid in ids]
        personal = {lid: sorted(self.info(lid)["personal"]) for lid in ids}
        zones = self.zones if self.zones and self.zones != "-" else None
        self.jp.submit(work.profile_job, {"snaps": snaps, "personal": personal, "zones": zones}, ids)
        left = sum(len(self.info(lid)["personal"]) for lid in ids)
        self.privacy.setVisible(left > 0)
        if left:
            self.privacy.set_text(tr("{n} personal fields (such as names and phones) are left out automatically.").format(n=fmt.count(left)))

    def _profile_failed(self, _gen, text):
        self.status.setText("")
        self._note(tr("The layers could not be read: {why}").format(why=text), True)

    def _profiled(self, _gen, result):
        if result is None:
            return
        self.status.setText("")
        self._note("", False)
        self.profiles = result["profiles"]
        zones = self.zones
        self.proposals = result["proposals"]
        if zones == "-":
            self.proposals = [dict(p, zones=None) for p in self.proposals]
        self._show_props()
        self._thumbs_for(self.proposals)

    def _clear_props(self):
        self._cards = {}
        while self.prop_flow.count():
            it = self.prop_flow.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()

    def _add_blank_only(self):
        b = BlankCard(tr("Start empty"), tr("An empty page: add the cards you want one by one."))
        self._conns.connect(b.clicked, self._blank_clicked)
        self.prop_flow.addWidget(b)

    def _show_props(self):
        self._clear_props()
        ok = [p for p in self.proposals if p["eligible"]]
        rest = [p for p in self.proposals if not p["eligible"]]
        shown = ok if self._more else ok[:TOP_PROPOSALS]
        extra = (rest if self._more else []) + (ok[TOP_PROPOSALS:] if not self._more else [])
        for p in shown + (rest if self._more else []):
            c = ProposalCard(p, p["key"], tr(tc.TITLES[p["key"]]), tr(tc.HINTS[p["key"]]))
            self._conns.connect(c.clicked, self._proposal_clicked)
            self.prop_flow.addWidget(c)
            self._cards[p["key"]] = c
        self._add_blank_only()
        if extra or (not self._more and rest):
            m = BlankCard(tr("More proposals"), tr("Show every kind of dashboard, even those that fit this data less."))
            self._conns.connect(m.clicked, self._more_clicked)
            self.prop_flow.addWidget(m)
        if not ok:
            self._note(tr("The layers have few fields to build a ready dashboard from. Start empty, or choose another layer."), True)

    def _more_clicked(self, _c=False):
        self._more = True
        self._show_props()
        self._thumbs_for(self.proposals)

    def _thumbs_for(self, props):
        jobs, seen = [], set()
        for p in props:
            lid = p["layer"]
            if lid in seen or not isinstance(QgsProject.instance().mapLayer(lid), QgsVectorLayer):
                continue
            seen.add(lid)
            snap = sources.snapshot(QgsProject.instance().mapLayer(lid))
            if snap.geometry_kind == "none":
                continue
            jobs.append({"wid": lid, "entries": [{"snap": snap, "style": "single"}]})
        if jobs:
            self.jt.submit(work.shapes_job, {"jobs": jobs}, list(seen))

    def _thumbs(self, _gen, shapes):
        if not shapes:
            return
        th = render.Theme("biruni-dark" if tk.ambient(self)["window"] == "#1B1F24" else "biruni-light")
        look = render.Look(th, self.isRightToLeft(), self.font().family())
        for key, c in getattr(self, "_cards", {}).items():
            if not alive(c):
                continue
            sh = shapes.get(c.p["layer"])
            if sh is None:
                continue
            sz = c.thumb_size()
            dpr = self.devicePixelRatioF()
            c.set_thumb(render.draw_shapes((sz.width(), sz.height()), sh, [{"kind": "single", "color": th["accent"].name()}], look, dpr))

    def _review(self):
        """Let the user mark columns as personal (left out) or not."""
        from .review import ReviewDialog

        dlg = ReviewDialog(self.plugin, {lid: self.info(lid) for lid in self.chosen}, self)
        if dlg.exec():
            self.mark_personal(dlg.result())
            self._profile()
        dlg.deleteLater()

    def mark_personal(self, ticked):
        """Keep the user's decision with each layer. ticked: {layer id: the columns that are personal}."""
        for lid, names in ticked.items():
            layer = QgsProject.instance().mapLayer(lid)
            if not isinstance(layer, QgsVectorLayer):
                continue
            was = self.info(lid)["flagged"]
            columns.set_marks(layer, {f[0]: True if f[0] in names else False if f[0] in was else None
                                      for f in self.info(lid)["all"]})
            self._info.pop(lid, None)

    # ============================================================ starting ===================================================
    def open_definition(self, definition):
        if definition:
            self._start_design(copy.deepcopy(definition))
            return
        self._fill_layers()
        act = self.plugin.iface.activeLayer() if hasattr(self.plugin, "iface") and hasattr(self.plugin.iface, "activeLayer") else None
        layers = vector_layers()
        pick = act.id() if isinstance(act, QgsVectorLayer) else (biggest(layers) if layers else "")
        if pick:
            self.chosen = [pick]
            self._fill_layers()
        self._goto(0)
        self._profile()

    def _proposal_clicked(self, _c=False):
        c = self.sender()
        if isinstance(c, ProposalCard):
            self._choose(c.p)

    def _replace_ok(self):
        """Choosing another proposal replaces the design in hand: ask when it holds work."""
        if self.state is None or not (self.state.can_undo() or self._tcommit.isActive()):
            return True
        return QMessageBox.question(self, tr("Dashboard designer"),
                                    tr("Start a new design? The one in hand will be replaced.")) == QMessageBox.StandardButton.Yes

    def _blank_clicked(self, _c=False):
        if not self._replace_ok():
            return
        profs = [p for p in self.profiles if p["lid"] in self.chosen]
        if not profs and self.chosen:
            return
        d = tc.blank(profs, tr("Dashboard")) if profs else model.blank(tr("Dashboard"))
        self._start_design(d)

    def _choose(self, p):
        if not self._replace_ok():
            return
        profs = [x for x in self.profiles if x["lid"] in self.chosen]
        zones = p.get("zones")
        if self.zones == "-":
            zones = None
        elif self.zones:
            zones = self.zones
        d = tc.build(p["key"], profs, p["layer"], zones)
        self._start_design(d)

    def _start_design(self, d):
        self.state = DesignState(d)
        self._info = {}               # the dashboard's own list of personal columns counts from now on
        self._data = {}
        self._pending = set()
        self.published = False
        used = []
        for lid in self._used_layers(d):
            if lid not in used:
                used.append(lid)
        for lid in used:
            if lid not in self.chosen:
                self.chosen.append(lid)
        self.theme_slot.set_current(d.get("theme") or "biruni-light")
        self.canvas.set_theme_name(d.get("theme") or "biruni-light")
        self.title_e.setText(d.get("title") or "")
        self.canvas.set_state(self.state)
        self.canvas.set_data({})
        self.inspector.configure(self.state, [(lid, self.layer_name(lid)) for lid in self.chosen], self.fields_of)
        self.inspector.show_widget("")
        self._reach = 1
        self._goto(1)
        said = private_note.news(d)
        if said:
            QMessageBox.information(self, tr("Dashboard designer"), said)
        self._refresh_all()
        self._sync_buttons()
        self.canvas.setFocus()

    def _used_layers(self, d):
        ids = [s.get("layer") for s in (d.get("sources") or {}).values()]
        ids += [w.get("group", {}).get("zones") for w in d.get("widgets") or [] if w.get("group")]
        return [i for i in ids if i]

    # ============================================================ numbers ====================================================
    def _snaps(self, ids):
        out = []
        for lid in ids:
            layer = QgsProject.instance().mapLayer(lid)
            if isinstance(layer, QgsVectorLayer):
                out.append(sources.snapshot(layer))
        return out

    def _refresh_all(self):
        self._all = True
        self._pending = {w["id"] for w in self.state.widgets()}
        self._submit_data()
        self._submit_shapes()
        self._problems()

    def _refresh_one(self, wid):
        self._pending.add(wid)
        self._submit_data()
        self._submit_shapes()
        self._problems()

    def _submit_data(self):
        d = self.state.d
        ids = self._used_layers(d)
        for w in self.state.widgets():
            for L in (w.get("options") or {}).get("layers") or [] if w.get("type") == "map" else []:
                lid = ((d.get("sources") or {}).get(L.get("source")) or {}).get("layer")
                if lid:
                    ids.append(lid)
        snaps = self._snaps(list(dict.fromkeys(ids)))
        if not snaps:
            return
        shim = work.ShimProject(snaps)
        self.jd.submit(work.compute_job, {"definition": copy.deepcopy(d), "snaps": snaps, "shim": shim, "only": sorted(self._pending)},
                       [s.lid for s in snaps])
        self._inflight = set(self._pending)

    def _computed(self, _gen, result):
        if result is None or self.state is None:
            return
        ids = {w["id"] for w in self.state.widgets()}
        got = {k: v for k, v in result["widgets"].items() if k in ids}
        self._data.update(got)
        for k in list(self._data):
            if k not in ids:
                del self._data[k]
        self._pending -= set(getattr(self, "_inflight", set()))
        self.canvas.set_data(dict(self._data))

    def _compute_failed(self, _gen, text):
        self._pending.clear()
        self.problems.set_kind("warning")
        self.problems.set_text(tr("The numbers could not be calculated: {why}").format(why=text))
        self.problems.show()

    def _submit_shapes(self):
        d = self.state.d
        jobs = []
        for w in self.state.widgets():
            if w.get("type") != "map":
                continue
            entries = []
            for L in (w.get("options") or {}).get("layers") or []:
                src = (d.get("sources") or {}).get(L.get("source")) or {}
                layer = QgsProject.instance().mapLayer(src.get("layer"))
                if not isinstance(layer, QgsVectorLayer):
                    continue
                st = L.get("style") or {}
                kind = st.get("kind")
                where = " AND ".join(f"({x})" for x in (src.get("filter"), L.get("where")) if x)
                entries.append({"snap": sources.snapshot(layer), "where": where, "style": kind,
                                "field": st.get("field") if kind in ("categories", "graduated") else None})
            if entries:
                jobs.append({"wid": w["id"], "entries": entries})
        if jobs:
            self.js.submit(work.shapes_job, {"jobs": jobs}, [])
        else:
            self.canvas.set_shapes({})

    def _shaped(self, _gen, shapes):
        if shapes is not None:
            self.canvas.set_shapes(shapes)

    def _problems(self):
        if self.state is None:
            return
        probs = self.state.problems()
        if not probs:
            self.problems.hide()
            return
        self.problems.set_kind("warning")
        extra = len(probs) - 2
        text = "  ".join(probs[:2]) + (("  " + tr("and {n} more").format(n=fmt.count(extra))) if extra > 0 else "")
        self.problems.set_text(text)
        self.problems.show()

    # ============================================================ editing ====================================================
    def _touched(self):
        self._tcommit.start()
        self._sync_buttons()

    def _commit(self):
        if self.state is not None and self.state.commit():
            self._sync_buttons()

    def _flush(self):
        if self._tcommit.isActive():
            self._tcommit.stop()
            self._commit()

    def _sync_buttons(self):
        s = self.state
        self.undo_b.setEnabled(bool(s and (s.can_undo() or self._tcommit.isActive())))
        self.redo_b.setEnabled(bool(s and s.can_redo()))

    def _selected(self, wid):
        self.inspector.show_widget(wid)

    def _edited(self, wid):
        self._refresh_private()
        self._touched()
        self.canvas.refresh()
        self._refresh_one(wid)

    def _layout_changed(self):
        self._sync_buttons()
        self._problems()

    def _title_edited(self):
        if self.state is None:
            return
        self.state.d["title"] = self.title_e.text().strip() or tr("Dashboard")
        self._touched()

    def _theme_chosen(self, key):
        if self.state is None:
            return
        self.state.d["theme"] = key
        self.canvas.set_theme_name(key)
        self._touched()

    def _view_changed(self, key):
        self.canvas.set_view(key)

    def _dates_clicked(self, _c=False):
        a = self.sender()
        if self.state is not None and a is not None:
            self.state.d["dates"] = a.data()
            self._touched()

    def _kmin_clicked(self, _c=False):
        if self.state is None:
            return
        n, ok = QInputDialog.getInt(self, tr("Hide small groups"),
                                    tr("Hide groups with fewer features than (0 shows everything)"),
                                    int(self.state.d.get("k_min") or 0), 0, 1000)
        if ok:
            self.state.d["k_min"] = n
            self._touched()
            self._refresh_all()

    def _add_clicked(self, _c=False):
        a = self.sender()
        if a is not None and a.data():
            self._add(a.data())

    def _add(self, kind):
        if self.state is None:
            return
        lid = self._main_layer()
        w = self._default_widget(kind, lid)
        self.state.add(w)
        self.state.prune()
        self._flush()
        self.state.commit()
        self.canvas.refresh()
        self.canvas.select(w["id"])
        self.canvas_scroll.ensureWidgetVisible(self.canvas, 0, 0)
        self._refresh_one(w["id"])
        self._sync_buttons()

    def _main_layer(self):
        used = self._used_layers(self.state.d) if self.state else []
        for lid in used + self.chosen:
            if lid in self._info or isinstance(QgsProject.instance().mapLayer(lid), QgsVectorLayer):
                return lid
        return ""

    def _profile_of(self, lid):
        return next((p for p in self.profiles if p["lid"] == lid), None)

    def _default_widget(self, kind, lid):
        sid = self.state.source_for(lid, "") if lid and kind not in ("text", "feed") else None
        fields = self.fields_of(lid) if lid else []
        P = self._profile_of(lid)
        text_f = [n for n, k, _a in fields if k == "text"]
        date_f = [n for n, k, _a in fields if k == "date"]
        num_f = [n for n, k, _a in fields if k in ("int", "float")]
        cat = (pf.best_category(P) if P else None) or (text_f[0] if text_f else (fields[0][0] if fields else None))
        date = (pf.role(P, "date") if P else None) or (date_f[0] if date_f else None)
        title = tr(TYPE_NAMES[kind])
        w = {"type": kind, "title": title, "source": sid, "measure": None, "group": None,
             "style": {"color": tc.PALETTE[0], "icon": "", "unit": "", "decimals": 0, "target": None, "thresholds": []},
             "options": {}}
        if kind in ("kpi", "bar", "pie", "leaderboard", "sparkline", "line", "area", "choropleth", "gauge"):
            w["measure"] = {"op": "count", "field": None, "where": ""}
        if kind in ("bar", "pie", "leaderboard"):
            w["group"] = {"field": cat, "top": 8}
        elif kind in ("sparkline", "line", "area"):
            w["group"] = {"field": date or cat, "time": "month"}
        elif kind == "gauge":
            w["measure"] = {"op": "ratio", "field": None, "where": "", "scale": 100, "denominator": {"op": "count", "field": None, "where": ""}}
            w["style"].update({"unit": "%", "min": 0, "max": 100})
        elif kind == "table":
            w["options"] = {"fields": [n for n, _k, _a in fields[:6]], "limit": 50}
        elif kind == "map":
            w["options"] = {"layers": [{"source": sid, "name": self.layer_name(lid), "style": {"kind": "layer"}, "label": None,
                                        "popup": [n for n, _k, _a in fields[:5]]}], "basemap": "project"}
        elif kind in ("choropleth", "progress"):
            polys = [x.id() for x in vector_layers() if x.geometryType() == Qgis.GeometryType.Polygon and x.id() != lid]
            zone = (self.zones if self.zones not in ("", "-") else None) or (polys[0] if polys else None)
            w["group"] = {"zones": zone}
            if kind == "progress":
                w["options"] = {"done": ""}
        elif kind == "photos":
            pic = (pf.role(P, "photo") if P else None) or (text_f[0] if text_f else None)
            w["options"] = {"field": pic, "limit": 24, "link": True}
        elif kind == "filter":
            if cat and sid:
                alias = next((a for n, _k, a in fields if n == cat), cat)
                w["options"] = {"filter": self.state.filter_for(sid, cat, alias)}
            w["source"] = None
        elif kind == "text":
            w["options"] = {"text": tr("Write your text here.")}
        elif kind == "feed":
            w["options"] = {"limit": 20}
        return w

    def _remove(self, wid):
        if self.state is None or not wid:
            return
        self._flush()
        self.state.remove(wid)
        self.state.commit()
        self._data.pop(wid, None)
        self.canvas.select("")
        self.canvas.set_data(dict(self._data))
        self.canvas.refresh()
        self.inspector.show_widget("")
        self._problems()
        self._sync_buttons()

    def _duplicate(self, wid):
        if self.state is None or not wid:
            return
        self._flush()
        w = self.state.duplicate(wid)
        if w is None:
            return
        self.state.commit()
        if wid in self._data:
            self._data[w["id"]] = self._data[wid]
        self.canvas.set_data(dict(self._data))
        self.canvas.refresh()
        self.canvas.select(w["id"])
        self._refresh_one(w["id"])
        self._sync_buttons()

    def _undo(self):
        if self.state is None or self.stack.currentIndex() != 1:
            return
        self._flush()
        if self.state.undo():
            self._after_history()

    def _redo(self):
        if self.state is None or self.stack.currentIndex() != 1:
            return
        self._flush()
        if self.state.redo():
            self._after_history()

    def _after_history(self):
        d = self.state.d
        self.title_e.setText(d.get("title") or "")
        self.theme_slot.set_current(d.get("theme") or "biruni-light")
        self.canvas.set_theme_name(d.get("theme") or "biruni-light")
        sel = self.canvas.sel
        self.canvas.set_state(self.state)
        self.canvas.select(sel if self.state.find(sel) else "")
        self.inspector.show_widget(self.canvas.sel)
        self._refresh_all()
        self._sync_buttons()

    def _refresh_private(self):
        """d["private"]: the personal columns of each source's layer, so a viewer never gets them."""
        d = self.state.d
        out = {}
        for sid, s in (d.get("sources") or {}).items():
            if QgsProject.instance().mapLayer(s.get("layer") or "") is None:
                pers = sorted((d.get("private") or {}).get(sid) or ())     # the layer is away: its list is kept
            else:
                self._info.pop(s.get("layer"), None)
                pers = sorted(self.info(s.get("layer")).get("personal") or ())
            if pers:
                out[sid] = pers
        d["private"] = out

    # ============================================================ steps ======================================================
    def _goto(self, i):
        if i == 0 and self.stack.currentIndex() == 1:
            self._flush()
        if i >= 1 and self.state is None:
            return
        if i == 2:
            if not self._save():
                return
            self._show_publish()
        self._reach = max(self._reach, i)
        self.stack.setCurrentIndex(i)
        self.stepper.set_step(i, self._reach)
        self.back_b.setVisible(i > 0)
        self.next_b.setVisible(i < 2)
        self.next_b.setText(tr("Next: publish") if i == 1 else tr("Next"))
        self.advanced_b.setVisible(i == 1)
        if i == 0:
            self.next_b.setVisible(self.state is not None)
            self.next_b.setText(tr("Back to the design"))
        self.setFocus()

    def _next(self):
        i = self.stack.currentIndex()
        if i == 0 and self.state is not None:
            self._goto(1)
        elif i == 1:
            self._goto(2)

    def _back(self):
        self._goto(max(0, self.stack.currentIndex() - 1))

    def _save(self):
        if self.state is None:
            return False
        self._flush()
        self._refresh_private()
        probs = model.human(self.state.d)
        if probs:
            self.problems.set_kind("danger")
            self.problems.set_text(tr("The dashboard cannot be saved yet:") + " " + "  ".join(probs[:3]))
            self.problems.show()
            return False
        d = model.save(QgsProject.instance(), self.state.d)
        self.state.d["id"] = d["id"]
        self._saved_dump = self.state._dump()
        self.last_id = d["id"]
        self.saved.emit(d["id"])
        return True

    def _clear_publish(self):
        if self.pub_view is not None:
            v, self.pub_view = self.pub_view, None
            if hasattr(v, "teardown"):
                try:
                    v.teardown()
                except Exception:  # noqa: BLE001 - the publisher's own cleanup must not stop ours
                    pass
            v.hide()
            v.deleteLater()
        while self.pub_col.count():
            it = self.pub_col.takeAt(0)
            if it.widget() is not None:
                it.widget().hide()
                it.widget().deleteLater()

    def _show_publish(self):
        self._clear_publish()
        view = None
        try:
            from .. import pub_dialog

            view = pub_dialog.PublishPage(self.plugin, self.last_id, self)
        except Exception:  # noqa: BLE001 - a publisher that is missing or broken leaves the live-share button
            view = None
        if view is not None:
            self.pub_view = view
            view.setMinimumSize(860, 520)
            view.back.hide()                # the designer's own footer has it
            self.pub_col.addWidget(view, 1)
            if hasattr(view, "closed"):
                self._conns.connect(view.closed, self._publish_closed)
            return
        title = QLabel(tr("Share the dashboard"))
        title.setObjectName("Title")
        self.pub_col.addWidget(title)
        b = Banner("info", tr("Your dashboard is saved. Publishing it as a web page is not available here yet. You can share it live from this computer."))
        self.pub_col.addWidget(b)
        go = QPushButton(tr("Share live from this computer"))
        go.setObjectName("Primary")
        go.clicked.connect(self._share_live)
        row = QHBoxLayout()
        row.addWidget(go)
        row.addStretch(1)
        host = QWidget()
        host.setLayout(row)
        self.pub_col.addWidget(host)
        self.pub_col.addStretch(1)

    def _publish_closed(self, *_a):
        self.accept()

    def _share_live(self, _c=False):
        try:
            from .. import dock

            d = dock.open_ui(self.plugin)
            d.refresh(select=self.last_id)
        except Exception:  # noqa: BLE001 - the panel is optional
            pass

    def _advanced(self, _c=False):
        """The full editor (every setting) for this dashboard."""
        if self.state is None:
            return
        if not self._save():
            return
        self.advanced = True
        self.accept()

    # ============================================================ end ========================================================
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.side.setFixedWidth(300 if self.width() < 1100 else 330)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            e.accept()
            return
        super().keyPressEvent(e)

    def _unsaved(self):
        if self.state is None:
            return False
        self._flush()
        return self.state.can_undo() and self.state._dump() != self._saved_dump

    def reject(self):
        """Esc and the X: a design with unsaved work is not thrown away without a question."""
        if self.isVisible() and self._unsaved() and QMessageBox.question(
                self, self.windowTitle(), tr("Your changes are not saved. Close without saving?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        super().reject()

    def closeEvent(self, e):
        super().closeEvent(e)         # asks through reject(); torn down only when it really closes
        if e.isAccepted():
            self.teardown()

    def done(self, r):
        self.teardown()
        super().done(r)

    def teardown(self):
        if self._closed:
            return
        self._closed = True
        self._tcommit.stop()
        for j in (self.jp, self.jd, self.js, self.jt):
            j.teardown()
        tk.theme_unlisten(self.plugin, self.refresh_theme)
        self._clear_publish()
        self.inspector.teardown()
        self.canvas.teardown()
        self._conns.close()
