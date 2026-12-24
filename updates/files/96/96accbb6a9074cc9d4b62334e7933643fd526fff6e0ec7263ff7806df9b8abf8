"""The settings of the chosen card, as sentences and choices (no expressions are typed: a condition is a field, a relation, a value).

Every control writes into the card through ``_apply``, which reads all of them at once (so no control needs its own handler, and a
slot never needs a closure). A choice that changes which other choices exist (the layer, the calculation, the map colour kind)
rebuilds the panel after it.
"""
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import (QAbstractSpinBox, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox,
                                 QVBoxLayout, QWidget)

from ...i18n import tr
from ...select_ui import conditions
from ...select_ui.rows import GroupView
from ...ui_kit import tokens as tk
from ...ui_kit.chips import Chip, Segmented
from ...ui_kit.flow import FlowLayout
from ...ui_kit.safe import alive
from ...ui_kit.sentence import Slot
from .. import templates_catalog as tc
from .cards import Swatches

OPS = {"count": "Count of features", "sum": "Sum", "avg": "Average", "min": "Smallest", "max": "Largest",
       "distinct": "Different values"}
NUMERIC_OPS = ("sum", "avg", "min", "max")
TIMES = {"day": "Day", "week": "Week", "month": "Month", "year": "Year"}
ICONS = {"": "None", "check": "Check mark", "users": "People", "clock": "Clock", "alert": "Warning", "map": "Map",
         "flag": "Flag", "chart": "Chart", "star": "Star", "home": "Home", "ruler": "Ruler", "parcel": "Parcel",
         "money": "Money", "camera": "Camera", "pin": "Pin"}
MAP_KINDS = {"single": "One colour", "categories": "By the values of a field", "graduated": "By shades of a number",
             "layer": "As styled in the project"}
BASEMAPS = {"project": "Project basemap", "none": "No basemap"}
TYPE_NAMES = {"kpi": "Number", "gauge": "Gauge", "sparkline": "Mini trend", "line": "Line over time", "area": "Area over time",
              "bar": "Bar chart", "pie": "Pie chart", "table": "Table", "map": "Map", "choropleth": "Map shaded by zone",
              "progress": "Progress by zone", "leaderboard": "Ranking", "feed": "Recent changes", "text": "Text",
              "filter": "Filter", "photos": "Picture strip"}
COLORS = list(dict.fromkeys(list(tc.PALETTE) + [tc.BAD, tc.GOOD, tc.WARN, "#5F6B78"]))
ROOTS = ("title", "measure", "group", "style", "options")


def getp(w, path, default=None):
    cur = w
    for part in path.split("."):
        if isinstance(cur, list):
            cur = cur[int(part)] if part.isdigit() and int(part) < len(cur) else None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return default
        if cur is None:
            return default
    return cur


def setp(w, path, value):
    parts = path.split(".")
    cur = w
    for i, part in enumerate(parts[:-1]):
        nxt = parts[i + 1]
        if isinstance(cur, list):
            cur = cur[int(part)]
            continue
        if cur.get(part) is None:
            cur[part] = [] if nxt.isdigit() else {}
        cur = cur[part]
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value


class Inspector(QWidget):
    edited = pyqtSignal(str)       # the id of the card that was changed
    structure = pyqtSignal(str)    # a change that needs the numbers again (layer, field, condition)
    remove = pyqtSignal(str)
    duplicate = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = None
        self.layers = []           # [(lid, name)] chosen in step 1
        self.fields_fn = None      # lid -> [(name, kind, alias)] without personal columns
        self.wid = ""
        self.ctl = {}
        self._groups = []
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(12, 10, 12, 12)
        self._lay.setSpacing(8)
        self._body = None
        self._prev = {}
        self._busy = False
        self.setObjectName("DesignerInspector")
        self._empty()

    # ---- the panel ------------------------------------------------------------------------------------------------------------
    def configure(self, state, layers, fields_fn):
        self.state, self.layers, self.fields_fn = state, list(layers), fields_fn

    def _clear(self):
        for g in self._groups:
            if alive(g):
                g.teardown()
        self._groups = []
        self.ctl = {}
        if self._body is not None:
            self._body.hide()
            self._body.deleteLater()
        self._body = QWidget(self)
        self._col = QVBoxLayout(self._body)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(8)
        self._lay.addWidget(self._body)

    def _empty(self):
        self._clear()
        self.wid = ""
        lab = QLabel(tr("Choose a card on the canvas to change it, or add a component."))
        lab.setObjectName("Hint")
        lab.setWordWrap(True)
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lab.setMinimumHeight(80)
        self._col.addWidget(lab)
        self._col.addStretch(1)

    def show_widget(self, wid):
        w = self.state.find(wid) if self.state is not None and wid else None
        if w is None:
            self._empty()
            return
        self._clear()
        self.wid = wid
        t = w.get("type")
        head = QLabel(tr(TYPE_NAMES.get(t, t)))
        head.setObjectName("KitTitle")
        self._col.addWidget(head)
        self._line("title", tr("Title"), w.get("title") or "")
        build = getattr(self, "_t_" + str(t), None)
        if build is not None:
            build(w)
        self._buttons()
        self._col.addStretch(1)
        self._prev = self._struct({k: self._value(c) for k, c in self.ctl.items()})

    # ---- the controls -------------------------------------------------------------------------------------------------------
    def _caption(self, text, name="Caption"):
        lab = QLabel(text)
        lab.setObjectName(name)
        lab.setWordWrap(True)
        self._col.addWidget(lab)
        return lab

    def _section(self, text):
        self._caption(text, "Section")

    def _put(self, name, caption, ctl):
        if caption:
            self._caption(caption)
        self.ctl[name] = ctl
        self._col.addWidget(ctl)
        return ctl

    def _line(self, name, caption, value, hint=""):
        e = QLineEdit(value)
        e.setPlaceholderText(hint)
        e.setAccessibleName(caption)
        e.editingFinished.connect(self._apply)
        return self._put(name, caption, e)

    def _slot(self, name, caption, items, current):
        s = Slot("")
        s.set_items(items, current)
        if current not in [k for k, _t in items]:
            s.set_value(tr("Choose"), "")
        s.setAccessibleName(caption)
        s.chosen.connect(self._apply)
        return self._put(name, caption, s)

    def _num(self, name, caption, value, lo, hi, decimals=0, off=False, step=1.0):
        if decimals or off:
            sp = QDoubleSpinBox()
            sp.setDecimals(decimals)
            sp.setSingleStep(step)
            sp.setRange(lo - (1 if off else 0), hi)
            if off:
                sp.setSpecialValueText(tr("off"))
            sp.setValue(value if value is not None else lo - (1 if off else 0))
        else:
            sp = QSpinBox()
            sp.setRange(int(lo), int(hi))
            sp.setValue(int(value if value is not None else lo))
        sp.setProperty("off", off)
        sp.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        sp.setAccessibleName(caption)
        sp.setKeyboardTracking(False)
        sp.valueChanged.connect(self._apply)
        return self._put(name, caption, sp)

    def _seg(self, name, caption, items, current):
        s = Segmented()
        s.set_items(items)
        s.set_current(current)
        s.setAccessibleName(caption)
        s.changed.connect(self._apply)
        return self._put(name, caption, s)

    def _swatch(self, name, caption, current):
        s = Swatches(COLORS)
        s.set_current(current)
        s.chosen.connect(self._apply)
        return self._put(name, caption, s)

    def _checks(self, name, caption, items, chosen):
        """Chips to tick: [(key, text)]; the value is the ticked keys in the order of ``items``."""
        host = QWidget()
        flow = FlowLayout(host)
        flow.setContentsMargins(0, 0, 0, 0)
        host.chips = []
        for key, text in items:
            c = Chip(text, checkable=True)
            c.setChecked(key in chosen)
            c.setProperty("key", key)
            c.toggled.connect(self._apply)
            flow.addWidget(c)
            host.chips.append(c)
        return self._put(name, caption, host)

    def _cond(self, name, caption, expression, lid, hint=""):
        fields = self._fields(lid)
        gv = GroupView(fields, lid, 0, "all")
        if gv.add_grp is not None:
            gv.add_grp.hide()
        kinds = {n: k for n, k, _a in fields}
        group = conditions.parse(expression, kinds.get) if expression else None
        if group is not None:
            gv.set_group(group)
        elif expression:
            self._caption(tr("This condition was written in another way and is kept as it is."), "Hint")
            gv.hide()
        gv.changed.connect(self._apply)
        gv.setProperty("kept", expression if group is None else None)
        self._groups.append(gv)
        self._caption(caption)
        self.ctl[name] = gv
        self._col.addWidget(gv)
        return gv

    def _buttons(self):
        row = QHBoxLayout()
        dup = QPushButton(tr("Duplicate"))
        dup.setObjectName("Secondary")
        dup.clicked.connect(self._dup)
        rem = QPushButton(tr("Delete"))
        rem.setObjectName("Secondary")
        rem.clicked.connect(self._rem)
        row.addWidget(dup)
        row.addWidget(rem)
        host = QFrame()
        host.setLayout(row)
        self._col.addWidget(host)

    def _dup(self, _c=False):
        self.duplicate.emit(self.wid)

    def _rem(self, _c=False):
        self.remove.emit(self.wid)

    # ---- reading the controls back -------------------------------------------------------------------------------------------
    def _value(self, c):
        if isinstance(c, Slot):
            return c.value_key()
        if isinstance(c, QLineEdit):
            return c.text().strip()
        if isinstance(c, (QSpinBox, QDoubleSpinBox)):
            if c.property("off") and c.value() <= c.minimum():
                return None
            return c.value()
        if isinstance(c, Segmented):
            return c.current()
        if isinstance(c, Swatches):
            return c.current()
        if isinstance(c, QPlainTextEdit):
            return c.toPlainText()
        if isinstance(c, GroupView):
            kept = c.property("kept")
            if kept:
                return kept
            return conditions.to_expression(c.to_group(), self._kind_of(c))
        if hasattr(c, "chips"):
            return [x.property("key") for x in c.chips if x.isChecked()]
        return None

    def _kind_of(self, gv):
        kinds = {n: k for n, k, _a in gv._fields}
        return kinds.get

    def _fields(self, lid):
        return list(self.fields_fn(lid)) if self.fields_fn and lid else []

    def lid_of(self, sid):
        return ((self.state.d.get("sources") or {}).get(sid) or {}).get("layer", "")

    def _apply(self, *_a):
        if self._busy or self.state is None:
            return
        w = self.state.find(self.wid)
        if w is None:
            return
        self._busy = True
        try:
            vals = {k: self._value(c) for k, c in self.ctl.items()}
            self._write(w, vals)
            self.state.prune()
            again = self._struct(vals) != self._prev
            self.edited.emit(self.wid)
            if again:
                self.show_widget(self.wid)
        finally:
            self._busy = False

    @staticmethod
    def _struct(vals):
        """The choices that change which other choices exist."""
        return {k: v for k, v in vals.items() if k in ("layer", "measure.op", "zones", "invert") or k.endswith((".kind", ".layer"))}

    def _write(self, w, vals):
        t = w.get("type")
        for path, v in vals.items():
            if path.split(".")[0] not in ROOTS:
                continue
            if isinstance(v, str) and v == "" and path not in ("title", "options.text"):
                v = None
            setp(w, path, v)
        if not (w.get("title") or "").strip():
            w["title"] = tr(TYPE_NAMES.get(t, t))
        st = w.setdefault("style", {})
        if "thr_red" in vals:
            ths = [{"at": vals[k], "color": c} for k, c in (("thr_red", tc.BAD), ("thr_amber", tc.WARN)) if vals.get(k) is not None]
            ths.sort(key=lambda x: x["at"])
            st["thresholds"] = ths
            st["invert"] = bool(vals.get("invert"))
            if st["invert"]:
                ths.sort(key=lambda x: -x["at"])
                st["thresholds"] = ths
        if "layer" in vals and vals["layer"] and vals["layer"] != self.lid_of(w.get("source")):
            old = (self.state.d.get("sources") or {}).get(w.get("source")) or {}
            w["source"] = self.state.source_for(vals["layer"], "")
            self._reset_fields(w, vals["layer"], old)
        if "zones" in vals:
            g = w.setdefault("group", {})
            if vals["zones"]:
                g["zones"] = vals["zones"]
                g.pop("field", None)
                g.pop("time", None)
            else:
                g.pop("zones", None)
        if t == "map":
            self._write_map(w, vals)
        if t == "photos":
            o = w.setdefault("options", {})
            o["label"] = vals.get("photo_label") or None
            o["link"] = bool(vals.get("options.link"))
        if t == "filter":
            self._write_filter(w, vals)
        if t == "gauge":
            m = w.setdefault("measure", {"op": "ratio"})
            m["op"] = "ratio"
            m["scale"] = 100
            m["where"] = vals.get("@num") or ""
            m["denominator"] = {"op": "count", "field": None, "where": vals.get("@den") or ""}
        if t == "progress":
            w.setdefault("options", {})["done"] = vals.get("@done") or ""
        if t in ("kpi", "bar", "pie", "leaderboard", "sparkline", "line", "area", "choropleth"):
            m = w.setdefault("measure", {"op": "count"})
            if m.get("op") == "count":
                m["field"] = None
            if "@where" in vals:
                m["where"] = vals["@where"] or ""

    def _reset_fields(self, w, lid, old):
        """After the layer changed: fields of the old layer that the new one lacks are dropped."""
        names = {n for n, _k, _a in self._fields(lid)}
        for path in ("measure.field", "group.field", "options.field", "options.label", "options.split"):
            v = getp(w, path)
            if v and v not in names:
                setp(w, path, None)
        o = w.get("options") or {}
        if isinstance(o.get("fields"), list):
            o["fields"] = [x for x in o["fields"] if x in names]
        if isinstance(w.get("measure"), dict):
            w["measure"]["where"] = ""

    def _write_filter(self, w, vals):
        field = vals.get("filter_field")
        sid = w.get("source")
        if not field or not sid:
            return
        o = w.setdefault("options", {})
        cur = next((f for f in self.state.d.get("filters") or [] if f.get("id") == o.get("filter")), None)
        if cur is None or cur.get("field") != field or cur.get("source") != sid:
            if cur is not None:
                self.state.d["filters"] = [f for f in self.state.d["filters"] if f is not cur]
            alias = next((a for n, _k, a in self._fields(self.lid_of(sid)) if n == field), field)
            o["filter"] = self.state.filter_for(sid, field, alias)

    def _write_map(self, w, vals):
        o = w.setdefault("options", {})
        layers = o.setdefault("layers", [])
        for i, L in enumerate(layers):
            pre = f"layers.{i}."
            if pre + "layer" in vals and vals[pre + "layer"]:
                L["source"] = self.state.source_for(vals[pre + "layer"], "")
                if i == 0:
                    w["source"] = L["source"]
            st = L.setdefault("style", {})
            if pre + "kind" in vals:
                st["kind"] = vals[pre + "kind"] or "layer"
            if pre + "field" in vals:
                st["field"] = vals[pre + "field"] or None
            if pre + "color" in vals and vals[pre + "color"]:
                st["color"] = vals[pre + "color"]
            if st.get("kind") in ("categories", "graduated") and not st.get("field"):
                kinds = ("int", "float") if st["kind"] == "graduated" else None
                first = self._field_items(self.lid_of(L.get("source")), kinds)
                st["field"] = first[0][0] if first else None
                if not first:
                    st["kind"] = "layer"
            if pre + "label" in vals:
                L["label"] = vals[pre + "label"] or None
            if pre + "popup" in vals:
                L["popup"] = vals[pre + "popup"]
            if pre + "name" in vals and vals[pre + "name"]:
                L["name"] = vals[pre + "name"]
        if "@basemap" in vals:
            o["basemap"] = vals["@basemap"] or "project"

    # ---- sections shared by many types --------------------------------------------------------------------------------------
    def _layer_items(self):
        return [(lid, name) for lid, name in self.layers]

    def _layer(self, w):
        lid = self.lid_of(w.get("source"))
        if len(self.layers) > 1 or lid not in [x for x, _n in self.layers]:
            self._slot("layer", tr("Layer"), self._layer_items(), lid)
        return lid

    def _field_items(self, lid, kinds=None):
        return [(n, a or n) for n, k, a in self._fields(lid) if kinds is None or k in kinds]

    def _calc(self, w, lid, with_where=True):
        m = w.get("measure") or {"op": "count"}
        op = m.get("op") if m.get("op") in OPS else "count"
        self._section(tr("Calculate"))
        self._slot("measure.op", tr("What to calculate"), [(k, tr(v)) for k, v in OPS.items()], op)
        if op in NUMERIC_OPS:
            self._slot("measure.field", tr("Of the field"), self._field_items(lid, ("int", "float")), m.get("field"))
        elif op == "distinct":
            self._slot("measure.field", tr("Of the field"), self._field_items(lid), m.get("field"))
        if with_where:
            self._cond("@where", tr("Count only the features that meet"), m.get("where") or "", lid)

    def _style_common(self, w, color=True, unit=False, decimals=False):
        st = w.get("style") or {}
        self._section(tr("Look"))
        if color:
            self._swatch("style.color", tr("Colour"), st.get("color"))
        if unit:
            self._line("style.unit", tr("Unit"), st.get("unit") or "")
        if decimals:
            self._num("style.decimals", tr("Decimal places"), int(st.get("decimals") or 0), 0, 6)

    def _thresholds(self, w):
        st = w.get("style") or {}
        by = {t.get("color"): t.get("at") for t in st.get("thresholds") or []}
        self._section(tr("Colour by value"))
        up = bool(st.get("invert"))
        self._num("thr_red", tr("Red when the value is above") if up else tr("Red when the value is below"),
                  by.get(tc.BAD), 0, 1e9, 2, True, 1.0)
        self._num("thr_amber", tr("Amber when the value is above") if up else tr("Amber when the value is below"),
                  by.get(tc.WARN), 0, 1e9, 2, True, 1.0)
        self._seg("invert", tr("Worse when the value is"), [("", tr("Lower")), ("1", tr("Higher"))], "1" if st.get("invert") else "")

    # ---- the card types -----------------------------------------------------------------------------------------------------
    def _t_kpi(self, w):
        lid = self._layer(w)
        self._calc(w, lid)
        st = w.get("style") or {}
        self._style_common(w, True, True, True)
        self._slot("style.icon", tr("Icon"), [(k, tr(v)) for k, v in ICONS.items()], st.get("icon") or "")
        self._num("style.target", tr("Goal"), st.get("target"), 0, 1e12, 2, True, 1.0)
        self._thresholds(w)

    def _t_gauge(self, w):
        lid = self._layer(w)
        m = w.get("measure") or {}
        self._section(tr("Calculate"))
        self._cond("@num", tr("Count the features that meet"), m.get("where") or "", lid)
        self._cond("@den", tr("Out of the features that meet (all when empty)"), (m.get("denominator") or {}).get("where") or "", lid)
        self._style_common(w, True, True, True)
        self._thresholds(w)

    def _time(self, w, lid):
        g = w.get("group") or {}
        self._section(tr("Over time"))
        self._slot("group.field", tr("Date field"), self._field_items(lid, ("date",)), g.get("field"))
        self._seg("group.time", tr("Group by"), [(k, tr(v)) for k, v in TIMES.items()], g.get("time") or "month")

    def _by(self, w, lid, top=True):
        g = w.get("group") or {}
        self._section(tr("Group by"))
        self._slot("group.field", tr("Field"), self._field_items(lid), g.get("field"))
        if top:
            self._num("group.top", tr("Show the first"), int(g.get("top") or 10), 1, 50)

    def _t_sparkline(self, w):
        lid = self._layer(w)
        self._time(w, lid)
        self._calc(w, lid)
        self._style_common(w)

    def _t_line(self, w):
        lid = self._layer(w)
        self._time(w, lid)
        self._calc(w, lid)
        o = w.get("options") or {}
        self._slot("options.split", tr("One line for each value of"), [("", tr("None"))] + self._field_items(lid), o.get("split") or "")
        self._style_common(w)

    _t_area = _t_line

    def _t_bar(self, w):
        lid = self._layer(w)
        self._by(w, lid)
        self._calc(w, lid)
        o = w.get("options") or {}
        self._seg("options.colors", tr("Colours"), [("", tr("One")), ("each", tr("One for each bar"))], o.get("colors") or "")
        self._style_common(w, True, False, True)

    def _t_pie(self, w):
        lid = self._layer(w)
        self._by(w, lid)
        self._calc(w, lid)

    def _t_leaderboard(self, w):
        lid = self._layer(w)
        self._by(w, lid)
        self._calc(w, lid)

    def _zones_slot(self, w):
        g = w.get("group") or {}
        self._slot("zones", tr("Zones layer"), self._layer_items(), g.get("zones"))
        z = g.get("zones")
        if z:
            self._slot("group.label", tr("Name of each zone"), self._field_items(z), g.get("label"))
        return z

    def _t_progress(self, w):
        lid = self._layer(w)
        self._section(tr("Zones"))
        self._zones_slot(w)
        self._cond("@done", tr("A feature is done when"), (w.get("options") or {}).get("done") or "", lid)

    def _t_choropleth(self, w):
        lid = self._layer(w)
        self._section(tr("Zones"))
        self._zones_slot(w)
        self._calc(w, lid)

    def _t_table(self, w):
        lid = self._layer(w)
        o = w.get("options") or {}
        items = self._field_items(lid)[:60]
        self._section(tr("Columns"))
        self._checks("options.fields", tr("Columns shown"), items, o.get("fields") or [])
        self._num("options.limit", tr("Rows"), int(o.get("limit") or 50), 1, 1000)

    def _t_photos(self, w):
        lid = self._layer(w)
        o = w.get("options") or {}
        self._section(tr("Pictures"))
        self._slot("options.field", tr("Field with the picture"), self._field_items(lid, ("text",)), o.get("field"))
        self._slot("photo_label", tr("Caption"), [("", tr("None"))] + self._field_items(lid), o.get("label") or "")
        self._num("options.limit", tr("Pictures"), int(o.get("limit") or 24), 1, 24)
        self._seg("options.link", tr("Open on click"), [("", tr("No")), ("1", tr("Yes"))], "1" if o.get("link") else "")

    def _t_filter(self, w):
        lid = self._layer(w)
        flt = next((f for f in self.state.d.get("filters") or [] if f.get("id") == (w.get("options") or {}).get("filter")), None)
        self._slot("filter_field", tr("Filter by"), self._field_items(lid), (flt or {}).get("field"))

    def _t_text(self, w):
        e = QPlainTextEdit((w.get("options") or {}).get("text") or "")
        e.setFixedHeight(120)
        e.setAccessibleName(tr("Text"))
        e.textChanged.connect(self._apply)
        self._put("options.text", tr("Text"), e)

    def _t_feed(self, w):
        o = w.get("options") or {}
        self._num("options.limit", tr("Entries"), int(o.get("limit") or 20), 1, 100)

    def _t_map(self, w):
        o = w.get("options") or {}
        layers = o.get("layers") or []
        for i, L in enumerate(layers):
            self._map_layer(w, i, L)
        free = [(lid, n) for lid, n in self.layers]
        if free and len(layers) < 6:
            s = Slot(tr("Add a layer"))
            s.set_items(free)
            s.chosen.connect(self._add_layer)
            self._col.addWidget(s)
        self._seg("@basemap", tr("Basemap"), [(k, tr(v)) for k, v in BASEMAPS.items()], o.get("basemap") or "project")

    def _map_layer(self, w, i, L):
        pre = f"layers.{i}."
        lid = self.lid_of(L.get("source"))
        st = L.get("style") or {}
        self._section(L.get("name") or tr("Layer"))
        if len(self.layers) > 1:
            self._slot(pre + "layer", tr("Layer"), self._layer_items(), lid)
        kind = st.get("kind") or "single"
        self._slot(pre + "kind", tr("Colour"), [(k, tr(v)) for k, v in MAP_KINDS.items()], kind)
        if kind == "categories":
            self._slot(pre + "field", tr("Field"), self._field_items(lid), st.get("field"))
        elif kind == "graduated":
            self._slot(pre + "field", tr("Number"), self._field_items(lid, ("int", "float")), st.get("field"))
        elif kind == "single":
            self._swatch(pre + "color", tr("Colour"), st.get("color"))
        self._slot(pre + "label", tr("Label"), [("", tr("None"))] + self._field_items(lid), L.get("label") or "")
        items = self._field_items(lid)[:40]
        self._checks(pre + "popup", tr("Shown when a feature is clicked"), items, L.get("popup") or [])
        if len(w["options"]["layers"]) > 1:
            b = QPushButton(tr("Remove this layer"))
            b.setObjectName("Secondary")
            b.setProperty("index", i)
            b.clicked.connect(self._remove_layer)
            self._col.addWidget(b)

    def _add_layer(self, lid):
        w = self.state.find(self.wid)
        if w is None or not lid:
            return
        name = next((n for x, n in self.layers if x == lid), "")
        w["options"]["layers"].append({"source": self.state.source_for(lid, ""), "name": name, "style": {"kind": "layer"},
                                       "label": None, "popup": []})
        self.edited.emit(self.wid)
        self.show_widget(self.wid)

    def _remove_layer(self, _c=False):
        w = self.state.find(self.wid)
        i = self.sender().property("index")
        if w is None or i is None:
            return
        layers = w["options"]["layers"]
        if len(layers) > 1 and 0 <= i < len(layers):
            del layers[i]
            w["source"] = layers[0]["source"]
            self.state.prune()
            self.edited.emit(self.wid)
            self.show_widget(self.wid)

    # ---- the end ---------------------------------------------------------------------------------------------------------------
    def refresh_theme(self):
        t = tk.ambient(self)
        for g in self._groups:
            if alive(g):
                g.recolor(t)

    def teardown(self):
        for g in self._groups:
            if alive(g):
                g.teardown()
        self._groups = []
        self.ctl = {}
        self.state = None
