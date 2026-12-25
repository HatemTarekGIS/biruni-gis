"""The new-job wizard (template, job details and place, team and send check) and the dialog that edits a job.

`NewJobWizard(store, iface, records, dock)` is a modal dialog with three steps; `.spec()` returns what
`JobStore.create` needs. The place is chosen on an embedded map canvas (the application-modal jobs window cannot
reach the main map). Before the job is created the phone payload is built with the new job in it, and the button
stays disabled with a plain reason when it would not fit the limit."""
import copy
import math
import re
import time

from qgis.core import Qgis, QgsGeometry
from qgis.PyQt.QtCore import QDate, QTime, Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout,
                                 QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
                                 QPushButton, QRadioButton, QScrollArea, QSizePolicy, QStackedWidget, QTimeEdit,
                                 QVBoxLayout, QWidget)

from .. import icons
from ..i18n import is_rtl, tr
from .capture import MAX_CAP, MAX_TEAM, clean_area, clean_schema, cond_ok, new_job
from .capture_gallery import TemplateGallery
from .capture_home import (WGS84, FitCanvas, canvas_crs, canvas_layers, canvas_point_to_wgs, canvas_rect_to_wgs, jobs_qss,
                           payload_size, size_text, wgs_to_canvas_point, wgs_to_canvas_rect)
from .capture_ui import Chip, MeterBar, Stepper, lri, tokens
from ..safe_text import shown as safe_shown

_ARABIC_DIGITS = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_ARABIC_DIGITS.update({ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})
_ARABIC_DIGITS.update({ord("٫"): ".", ord("،"): ",", ord("٬"): ""})


def _icon(name, color, fallback="info-circle"):
    return icons.icon(name if icons.exists(name) else fallback, color)


def _number(text):
    """A float from typed text (Arabic digits accepted); None when empty or not a number."""
    s = str(text or "").strip().translate(_ARABIC_DIGITS)
    if not s or re.fullmatch(r"[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?", s):
        return None          # "1,500" may mean 1500 or 1.5: asked again, never guessed
    try:
        v = float(s.replace(",", "."))
    except ValueError:
        return None
    return v if math.isfinite(v) else None


# ---- the job-header questions ---------------------------------------------------------------------------------------

class QuestionsForm(QWidget):
    """The job-header questions of a template as a form: every type, defaults, hints, units and show-if conditions.
    `values()` has the answers of the visible, filled questions; `missing_required()` and `invalid()` say what blocks."""

    changed = pyqtSignal()

    def __init__(self, questions, parent=None):
        super().__init__(parent)
        self.questions = list(questions or ())
        self._rows = {}
        self._form = QFormLayout(self)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for q in self.questions:
            self._add(q)
        self._apply_conditions()

    def _add(self, q):
        t = q["type"]
        w, get, put, sig = self._widget(q)
        lbl_text = q["label"] + (" *" if q.get("req") else "")
        if q.get("unit"):
            lbl_text += f" ({q['unit']})"
        holder = QWidget()
        hl = QVBoxLayout(holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(2)
        hl.addWidget(w)
        if q.get("hint"):
            hint = QLabel(q["hint"])
            hint.setObjectName("Hint")
            hint.setWordWrap(True)
            hl.addWidget(hint)
        label = QLabel(lbl_text)
        label.setWordWrap(True)
        label.setBuddy(w)
        self._form.addRow(label, holder)
        if "def" in q and put is not None:
            put(q["def"])
        if sig is not None:
            sig.connect(self._on_change)
        self._rows[q["name"]] = {"q": q, "w": w, "get": get, "put": put, "label": label, "holder": holder, "t": t}

    def _widget(self, q):
        t = q["type"]
        if t == "choice":
            w = QComboBox()
            w.addItem("", "")
            for c in q.get("choices") or ():
                w.addItem(c, c)
            return (w, lambda: w.currentData() or "",
                    lambda v: w.setCurrentIndex(max(w.findData(v), 0)), w.currentIndexChanged)
        if t == "multi":
            w = QListWidget()
            for c in q.get("choices") or ():
                it = QListWidgetItem(c)
                it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                it.setCheckState(Qt.CheckState.Unchecked)
                w.addItem(it)
            w.setMaximumHeight(min(130, 28 * max(2, w.count()) + 6))

            def put_multi(v):
                want = set(v if isinstance(v, (list, tuple)) else [x.strip() for x in str(v).split(";")])
                for i in range(w.count()):
                    w.item(i).setCheckState(Qt.CheckState.Checked if w.item(i).text() in want else Qt.CheckState.Unchecked)

            return (w, lambda: [w.item(i).text() for i in range(w.count())
                                if w.item(i).checkState() == Qt.CheckState.Checked], put_multi, w.itemChanged)
        if t in ("number", "integer"):
            w = QLineEdit()
            w.setAlignment(Qt.AlignmentFlag.AlignLeft)
            lo, hi = q.get("min"), q.get("max")
            if lo is not None or hi is not None:
                w.setPlaceholderText(lri(f"{'' if lo is None else lo} .. {'' if hi is None else hi}"))

            def get_num():
                n = _number(w.text())
                if n is None:
                    return ""
                return int(n) if t == "integer" and n == int(n) else n

            return w, get_num, lambda v: w.setText(str(v)), w.textChanged
        if t == "yesno":          # three states: a box left alone is not the answer "no"
            w = QComboBox()
            for text, value in (("", None), (tr("Yes"), True), (tr("No"), False)):
                w.addItem(text, value)
            return (w, lambda: "" if w.currentData() is None else w.currentData(),
                    lambda v: w.setCurrentIndex(1 if v and str(v).lower() not in ("false", "no", "0") else 2),
                    w.currentIndexChanged)
        if t == "date":
            e = QDateEdit(QDate.currentDate())
            e.setDisplayFormat("yyyy-MM-dd")
            e.setCalendarPopup(True)
            return self._asked(e, e.dateChanged, lambda: e.date().toString("yyyy-MM-dd"),
                               lambda v: e.setDate(QDate.fromString(str(v), "yyyy-MM-dd")))
        if t == "time":
            e = QTimeEdit(QTime.currentTime())
            e.setDisplayFormat("HH:mm")
            return self._asked(e, e.timeChanged, lambda: e.time().toString("HH:mm"),
                               lambda v: e.setTime(QTime.fromString(str(v), "HH:mm")))
        if t == "longtext":
            w = QPlainTextEdit()
            w.setFixedHeight(72)
            w.setTabChangesFocus(True)
            return w, lambda: w.toPlainText().strip(), w.setPlainText, w.textChanged
        if t == "info":
            w = QLabel(q.get("hint") or "")
            w.setObjectName("Hint")
            w.setWordWrap(True)
            return w, lambda: "", None, None
        w = QLineEdit()
        return w, lambda: w.text().strip(), w.setText, w.textChanged

    def _asked(self, editor, edited, read, write):
        """A date or time counts only once it is ticked or changed: the value shown at the start is nobody's answer."""
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        box = QCheckBox(tr("Record"))
        row.addWidget(box)
        row.addWidget(editor, 1)

        def changed(*_a):
            if box.isChecked():
                self._on_change()
            else:
                box.setChecked(True)

        edited.connect(changed)

        def put(v):
            write(v)
            box.setChecked(True)

        return w, lambda: read() if box.isChecked() else "", put, box.toggled

    def _raw(self):
        return {name: r["get"]() for name, r in self._rows.items() if r["t"] != "info"}

    def _lookup(self):
        vals = self._raw()
        return lambda n: (vals.get(n) if vals.get(n) not in ("", None, []) else None)

    def _apply_conditions(self):
        look = self._lookup()
        for r in self._rows.values():
            show = cond_ok(r["q"].get("if"), look)
            r["label"].setVisible(show)
            r["holder"].setVisible(show)
            r["shown"] = show

    def _on_change(self, *_a):
        self._apply_conditions()
        self.changed.emit()

    def is_shown(self, name):
        return bool(self._rows.get(name, {}).get("shown", True))

    def values(self):
        out = {}
        for name, r in self._rows.items():
            if r["t"] == "info" or not r.get("shown", True):
                continue
            v = r["get"]()
            if v not in ("", None, []):
                out[name] = v
        return out

    def _number_problem(self, r):
        """"" , or why the typed number cannot be kept: it would be dropped or changed when the job is made."""
        txt = r["w"].text().strip()
        if not txt:
            return ""
        n, q = _number(txt), r["q"]
        if n is None:
            return tr("\"{q}\" must be a number, without thousands separators.").format(q=q["label"])
        if r["t"] == "integer" and n != int(n):
            return tr("\"{q}\" must be a whole number.").format(q=q["label"])
        lo, hi = q.get("min"), q.get("max")
        if (lo is not None and n < lo) or (hi is not None and n > hi):
            return tr("\"{q}\" is out of range ({r}).").format(
                q=q["label"], r=lri(f"{'' if lo is None else lo} .. {'' if hi is None else hi}"))
        return ""

    def problems(self):
        """(label, message) of the shown number questions that cannot be kept as typed."""
        out = []
        for r in self._rows.values():
            if r["t"] in ("number", "integer") and r.get("shown", True):
                why = self._number_problem(r)
                if why:
                    out.append((r["q"]["label"], why))
        return out

    def invalid(self):
        """Labels of number questions whose text cannot be kept."""
        return [label for label, _why in self.problems()]

    def missing_required(self):
        """Labels of the visible required questions that have no answer yet."""
        vals = self.values()
        return [r["q"]["label"] for name, r in self._rows.items()
                if r["q"].get("req") and r.get("shown", True) and r["t"] != "info" and name not in vals]

    def title_hint(self):
        """The answer of the question that names the job, or ''."""
        vals = self.values()
        for q in self.questions:
            if q.get("title") and vals.get(q["name"]):
                return str(vals[q["name"]])
        return ""

    def set_value(self, name, value):
        r = self._rows.get(name)
        if r is not None and r["put"] is not None:
            r["put"](value)

    def focus_first(self):
        for r in self._rows.values():
            if r["t"] != "info" and r["holder"].isVisible():
                r["w"].setFocus()
                return


# ---- the place -------------------------------------------------------------------------------------------------------

class PlaceMap(QWidget):
    """Area, point or no place for a job, drawn on an embedded map canvas that starts at the main map's layers and
    extent. Drag a rectangle (area) or click (point); «Use the current map view» takes the main map's extent."""

    changed = pyqtSignal()

    def __init__(self, iface=None, parent=None):
        super().__init__(parent)
        from qgis.gui import QgsMapToolEmitPoint, QgsMapToolExtent, QgsRubberBand, QgsVertexMarker

        self.iface = iface
        self._mode = "area"
        self._area = None
        self._loc = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        row = QHBoxLayout()
        self.group = QButtonGroup(self)
        self.radios = {}
        for key, text in (("area", tr("Area")), ("point", tr("Point")), ("none", tr("No place"))):
            r = QRadioButton(text)
            r.toggled.connect(lambda on, k=key: on and self.set_mode(k))
            self.group.addButton(r)
            self.radios[key] = r
            row.addWidget(r)
        row.addStretch(1)
        v.addLayout(row)

        self.canvas = FitCanvas()
        self.canvas.setMinimumSize(320, 260)
        self.canvas.setCanvasColor(QColor("#FFFFFF"))
        self.canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        main = self._main_canvas()
        if main is not None:
            self.canvas.setDestinationCrs(canvas_crs(main))
            self.canvas.setLayers(canvas_layers(iface))
            self.canvas.fitTo(main.extent())
        else:
            self.canvas.setDestinationCrs(WGS84)
        v.addWidget(self.canvas, 1)

        self._band = QgsRubberBand(self.canvas, Qgis.GeometryType.Polygon)
        self._band.setColor(QColor(14, 124, 116, 70))
        self._band.setStrokeColor(QColor(14, 124, 116))
        self._band.setWidth(2)
        self._marker = QgsVertexMarker(self.canvas)
        self._marker.setColor(QColor(14, 124, 116))
        self._marker.setIconSize(14)
        self._marker.setPenWidth(3)
        self._marker.hide()
        self._rect_tool = QgsMapToolExtent(self.canvas)
        self._rect_tool.extentChanged.connect(self._rect_drawn)
        self._point_tool = QgsMapToolEmitPoint(self.canvas)
        self._point_tool.canvasClicked.connect(self._point_clicked)

        self.info = QLabel()
        self.info.setObjectName("Hint")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        brow = QHBoxLayout()
        self.view_btn = QPushButton(tr("Use the current map view"))
        self.view_btn.setEnabled(main is not None)
        self.view_btn.clicked.connect(self.use_current_view)
        self.clear_btn = QPushButton(tr("Clear the place"))
        self.clear_btn.clicked.connect(self.clear)
        brow.addWidget(self.view_btn)
        brow.addWidget(self.clear_btn)
        brow.addStretch(1)
        v.addLayout(brow)
        self.set_mode("area")

    def _main_canvas(self):
        try:
            return self.iface.mapCanvas() if self.iface is not None else None
        except Exception:  # noqa: BLE001
            return None

    # -- state ----------------------------------------------------------------------------------------------------
    def mode(self):
        return self._mode

    def set_mode(self, mode):
        mode = mode if mode in ("area", "point", "none") else "area"
        self._mode = mode
        for k, r in self.radios.items():
            if r.isChecked() != (k == mode):
                r.blockSignals(True)
                r.setChecked(k == mode)
                r.blockSignals(False)
        if mode == "area":
            self.canvas.setMapTool(self._rect_tool)
        elif mode == "point":
            self.canvas.setMapTool(self._point_tool)
        else:
            self.canvas.unsetMapTool(self._rect_tool)
            self.canvas.unsetMapTool(self._point_tool)
        self.canvas.setEnabled(mode != "none")
        self._redraw()
        self.changed.emit()

    def _fit(self, wgs_rect):
        r = wgs_to_canvas_rect(self.canvas, wgs_rect)
        r.scale(1.8)
        self.canvas.fitTo(r)

    def set_area(self, area, fit=True):
        """Set the job area ([minLon, minLat, maxLon, maxLat], WGS84); the centre becomes the job's place.
        With `fit` the embedded map zooms to it."""
        a = clean_area(area)
        if a is None:
            return False
        if fit:
            self._fit(a)
        self._area = a
        self._loc = [round((a[0] + a[2]) / 2, 7), round((a[1] + a[3]) / 2, 7)]
        if self._mode != "area":
            self.set_mode("area")
        else:
            self._redraw()
            self.changed.emit()
        return True

    def set_point(self, lon, lat, fit=True):
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            return False
        if fit:
            self._fit([lon - 0.003, lat - 0.003, lon + 0.003, lat + 0.003])
        self._loc = [round(float(lon), 7), round(float(lat), 7)]
        self._area = None
        if self._mode != "point":
            self.set_mode("point")
        else:
            self._redraw()
            self.changed.emit()
        return True

    def use_current_view(self):
        main = self._main_canvas()
        if main is None:
            return False
        if self._mode == "point":
            c = canvas_point_to_wgs(main, main.extent().center())
            return bool(c) and self.set_point(c[0], c[1], fit=False)
        a = canvas_rect_to_wgs(main, main.extent())
        if a is None:
            return False
        ok = self.set_area(a, fit=False)
        if ok:
            self.canvas.fitTo(main.extent())
        return ok

    def clear(self):
        self._area = self._loc = None
        self._redraw()
        self.changed.emit()

    def result(self):
        """(loc, area) for the job: the centre point and the rectangle (None, None when there is no place)."""
        if self._mode == "none":
            return None, None
        if self._mode == "point":
            return (list(self._loc) if self._loc else None), None
        return (list(self._loc) if self._loc else None), (list(self._area) if self._area else None)

    def set_result(self, loc, area):
        """Show an existing job place (used when a job is edited)."""
        if area:
            self.set_area(area)
        elif loc:
            self.set_point(loc[0], loc[1])
        else:
            self.set_mode("none")

    # -- drawing --------------------------------------------------------------------------------------------------
    def _rect_drawn(self, rect):
        a = canvas_rect_to_wgs(self.canvas, rect)
        if a is not None:
            self.canvas.release()
            self.set_area(a, fit=False)

    def _point_clicked(self, pt, _button):
        c = canvas_point_to_wgs(self.canvas, pt)
        if c is not None:
            self.canvas.release()
            self.set_point(c[0], c[1], fit=False)

    def _redraw(self):
        self._band.reset(Qgis.GeometryType.Polygon)
        self._marker.hide()
        if self._mode == "area" and self._area:
            self._band.setToGeometry(QgsGeometry.fromRect(wgs_to_canvas_rect(self.canvas, self._area)), None)
        if self._loc and self._mode == "point":
            self._marker.setCenter(wgs_to_canvas_point(self.canvas, self._loc[0], self._loc[1]))
            self._marker.show()
        if self._mode == "none":
            self.info.setText(tr("The job will have no place on the map."))
        elif self._mode == "point":
            self.info.setText(tr("Point: {c}").format(c=lri(f"{self._loc[0]:.6f}, {self._loc[1]:.6f}"))
                              if self._loc else tr("Click the job's place on the map."))
        else:
            self.info.setText(tr("Centre {c}").format(c=lri(f"{self._loc[0]:.6f}, {self._loc[1]:.6f}"))
                              if self._area else tr("Drag a rectangle on the map."))
        self.canvas.refresh()


# ---- the team --------------------------------------------------------------------------------------------------------

def _ago(seconds):
    if seconds < 90:
        return tr("a minute ago")
    if seconds < 3600:
        return tr("{n} minutes ago").format(n=int(seconds // 60))
    if seconds < 86400:
        return tr("{n} hours ago").format(n=int(seconds // 3600))
    return tr("{n} days ago").format(n=int(seconds // 86400))


def team_members(folder, now=None):
    """Field members the office knows: [{id, name, state, connected}] from the personal keys and the presence file."""
    now = time.time() if now is None else now
    members = {}
    try:
        from .server import read_surveyor_keys

        for sid, s in (read_surveyor_keys(folder).get("surveyors") or {}).items():
            if isinstance(s, dict) and not s.get("revoked"):
                name = str(s.get("name") or sid).strip()
                members[name.lower()] = {"id": str(s.get("id") or sid), "name": name, "heard": None}
    except Exception:  # noqa: BLE001 - the keys file is optional
        pass
    try:
        from .presence import Presence

        for r in Presence(folder).rows():
            name = str(r.get("name") or "").strip()
            if not name:
                continue
            m = members.setdefault(name.lower(), {"id": r["dev"], "name": name, "heard": None})
            if r.get("heard") and (m["heard"] is None or r["heard"] > m["heard"]):
                m["heard"] = r["heard"]
    except Exception:  # noqa: BLE001
        pass
    out = []
    for m in members.values():
        h = m["heard"]
        connected = h is not None and now - h < 120
        state = (tr("connected now") if connected else tr("last seen {t}").format(t=_ago(max(0, now - h)))
                 if h is not None else tr("never connected"))
        out.append({"id": m["id"], "name": m["name"], "state": state, "connected": connected})
    out.sort(key=lambda m: (not m["connected"], m["name"].lower()))
    return out


class TeamPicker(QWidget):
    """Any field member, or chosen members from the team list (and names typed in)."""

    changed = pyqtSignal()

    def __init__(self, folder, selected=(), parent=None):
        super().__init__(parent)
        self.folder = folder
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        self.any_radio = QRadioButton(tr("Any field member"))
        self.chosen_radio = QRadioButton(tr("Chosen members"))
        v.addWidget(self.any_radio)
        v.addWidget(self.chosen_radio)
        self.list = QListWidget()
        self.list.setMinimumHeight(150)
        v.addWidget(self.list, 1)
        self.empty_lbl = QLabel(tr("No team member is known yet. Type a name below to add one."))
        self.empty_lbl.setObjectName("Hint")
        self.empty_lbl.setWordWrap(True)
        v.addWidget(self.empty_lbl)
        add = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("Member name"))
        self.name_edit.setMaxLength(40)
        self.add_btn = QPushButton(tr("Add a member"))
        add.addWidget(self.name_edit, 1)
        add.addWidget(self.add_btn)
        v.addLayout(add)
        self._members = team_members(folder)
        want = [m if isinstance(m, dict) else {"n": str(m), "id": ""} for m in selected or ()]
        for m in self._members:
            self._add_item(m["id"], m["name"], m["state"], any(w.get("id") == m["id"] or w.get("n") == m["name"] for w in want))
        known = {m["name"].lower() for m in self._members} | {m["id"] for m in self._members}
        for w in want:
            if (w.get("n") or "").lower() not in known and w.get("id") not in known:
                self._add_item(w.get("id") or "", w.get("n") or w.get("id") or "", "", True)
        self.list.setVisible(self.list.count() > 0)
        self.empty_lbl.setVisible(self.list.count() == 0)
        (self.chosen_radio if want else self.any_radio).setChecked(True)
        self.any_radio.toggled.connect(self._mode_changed)
        self.list.itemChanged.connect(lambda _i: self.changed.emit())
        self.add_btn.clicked.connect(self._add_typed)
        self.name_edit.returnPressed.connect(self._add_typed)
        self._mode_changed()

    def _add_item(self, mid, name, state, checked):
        it = QListWidgetItem(f"{name}  -  {state}" if state else name)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        it.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        it.setData(Qt.ItemDataRole.UserRole, {"id": mid, "n": name})
        self.list.addItem(it)

    def _mode_changed(self, *_a):
        chosen = self.chosen_radio.isChecked()
        self.list.setEnabled(chosen)
        self.name_edit.setEnabled(chosen)
        self.add_btn.setEnabled(chosen)
        self.changed.emit()

    def _add_typed(self):
        name = self.name_edit.text().strip()
        if not name:
            return
        for i in range(self.list.count()):
            d = self.list.item(i).data(Qt.ItemDataRole.UserRole)
            if d["n"].lower() == name.lower():
                self.list.item(i).setCheckState(Qt.CheckState.Checked)
                self.name_edit.clear()
                return
        self._add_item("", name, "", True)
        self.list.setVisible(True)
        self.empty_lbl.setVisible(False)
        self.name_edit.clear()
        self.changed.emit()

    def set_any(self, on=True):
        (self.any_radio if on else self.chosen_radio).setChecked(True)

    def team(self):
        """[{id, n}] of the checked members, or [] for «any field member»."""
        if self.any_radio.isChecked():
            return []
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.CheckState.Checked:
                out.append(dict(it.data(Qt.ItemDataRole.UserRole)))
        return out

    def names(self):
        return [m["n"] for m in self.team()]


# ---- the wizard -------------------------------------------------------------------------------------------------------

class NewJobWizard(QDialog):
    """Three steps: choose a template, fill in the job (data, place, due date, note), choose the team and check that the
    new job still fits the phones' 60 KB. `.spec()` is the keyword set of `JobStore.create`."""

    STEPS = 3

    def __init__(self, store, iface=None, records=(), dock=None, template_id=None, settings_dir=None, parent=None):
        super().__init__(parent if parent is not None else dock)
        self.setObjectName("CapWizard")
        self.setWindowTitle(tr("New job"))
        self.resize(1040, 700)
        self.store = store
        self.iface = iface
        self.records = list(records or ())
        self.dock = dock
        self.settings_dir = settings_dir
        self.schema = None
        self.entry = None
        self._form_for = None
        self.form = None
        self._seen = None
        self._size = None

        root = QVBoxLayout(self)
        root.setSpacing(12)
        head = QHBoxLayout()
        self.step_title = QLabel()
        self.step_title.setObjectName("DetailTitle")
        head.addWidget(self.step_title)
        head.addStretch(1)
        self.stepper = Stepper([tr("Choose a template"), tr("Job details"), tr("Assign and send")])
        self.stepper.setMinimumWidth(480)
        self.stepper.stepRequested.connect(self.go)
        head.addWidget(self.stepper)
        root.addLayout(head)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.stack.addWidget(self._page_template())
        self.stack.addWidget(self._page_details())
        self.stack.addWidget(self._page_team())

        foot = QHBoxLayout()
        self.reason_lbl = QLabel()
        self.reason_lbl.setObjectName("Hint")
        self.reason_lbl.setWordWrap(True)
        foot.addWidget(self.reason_lbl, 1)
        self.back_btn = QPushButton(tr("Back"))
        self.back_btn.clicked.connect(self.back_step)
        self.cancel_btn = QPushButton(tr("Cancel"))
        self.cancel_btn.clicked.connect(self.reject)
        self.next_btn = QPushButton(tr("Next"))
        self.next_btn.setObjectName("Primary")
        self.next_btn.setDefault(True)
        self.next_btn.clicked.connect(self.next_step)
        for b in (self.back_btn, self.cancel_btn, self.next_btn):
            foot.addWidget(b)
        root.addLayout(foot)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.next_step)

        self.setStyleSheet(jobs_qss(tokens(self), "CapWizard"))
        self.gallery.currentChanged.connect(self._selection_changed)
        self.go(0)
        if template_id and self.gallery.entry(template_id) is not None:
            self.gallery.select(template_id)
            self.go(1)

    # -- pages ----------------------------------------------------------------------------------------------------
    def _page_template(self):
        page = QWidget()
        h = QHBoxLayout(page)
        h.setSpacing(14)
        self.gallery = TemplateGallery(mode="pick", settings_dir=self.settings_dir)
        self.gallery.picked.connect(self._picked)
        h.addWidget(self.gallery, 1)
        side = QFrame()
        side.setObjectName("Card")
        side.setFixedWidth(300)
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 12, 14, 12)
        sv.setSpacing(8)
        self.info_title = QLabel(tr("Choose a template to see what it contains."))
        self.info_title.setObjectName("Title")
        self.info_title.setWordWrap(True)
        self.info_chip = Chip("", "neutral")
        self.info_chip.setVisible(False)
        self.info_desc = QLabel()
        self.info_desc.setObjectName("Hint")
        self.info_desc.setWordWrap(True)
        self.info_lines = QLabel()
        self.info_lines.setWordWrap(True)
        self.info_lines.setTextFormat(Qt.TextFormat.PlainText)
        sv.addWidget(self.info_title)
        sv.addWidget(self.info_chip)
        sv.addWidget(self.info_desc)
        sv.addWidget(self.info_lines)
        self.info_size = QLabel()
        self.info_size.setObjectName("Hint")
        self.info_meter = MeterBar(0, MAX_CAP)
        self.info_size.setVisible(False)
        self.info_meter.setVisible(False)
        sv.addWidget(self.info_size)
        sv.addWidget(self.info_meter)
        sv.addStretch(1)
        h.addWidget(side)
        return page

    def _page_details(self):
        page = QWidget()
        h = QHBoxLayout(page)
        h.setSpacing(16)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        self.details_layout = QVBoxLayout(body)
        self.details_layout.setContentsMargins(0, 0, 8, 0)
        self.details_layout.setSpacing(10)
        scroll.setWidget(body)
        h.addWidget(scroll, 3)

        def heading(text):
            lab = QLabel(text)
            lab.setObjectName("Title")
            return lab

        self.details_layout.addWidget(heading(tr("Job title")))
        self.title_edit = QLineEdit()
        self.title_edit.setMaxLength(80)
        self.title_edit.setPlaceholderText(tr("Optional — defaults to the title question or job ID"))
        self.details_layout.addWidget(self.title_edit)
        self.data_heading = heading(tr("Job data (from the template)"))
        self.details_layout.addWidget(self.data_heading)
        self.form_holder = QVBoxLayout()
        self.details_layout.addLayout(self.form_holder)
        self.details_layout.addWidget(heading(tr("Due date")))
        due_row = QHBoxLayout()
        self.due_box = QCheckBox(tr("Due on"))
        self.due_edit = QDateEdit(QDate.currentDate().addDays(7))
        self.due_edit.setDisplayFormat("yyyy-MM-dd")
        self.due_edit.setCalendarPopup(True)
        self.due_edit.setMinimumDate(QDate.currentDate())
        self.due_edit.setEnabled(False)
        self.due_box.toggled.connect(self.due_edit.setEnabled)
        due_row.addWidget(self.due_box)
        due_row.addWidget(self.due_edit)
        due_row.addStretch(1)
        self.details_layout.addLayout(due_row)
        self.details_layout.addWidget(heading(tr("Office note")))
        self.note_edit = QPlainTextEdit()
        self.note_edit.setFixedHeight(70)
        self.note_edit.setTabChangesFocus(True)
        self.note_edit.setPlaceholderText(tr("A short note for the team (optional)"))
        self.note_edit.textChanged.connect(self._limit_note)
        self.details_layout.addWidget(self.note_edit)
        self.details_layout.addStretch(1)

        place = QFrame()
        place.setObjectName("Card")
        pv = QVBoxLayout(place)
        pv.setContentsMargins(12, 10, 12, 10)
        pv.addWidget(heading(tr("Place")))
        self.place = PlaceMap(self.iface)
        pv.addWidget(self.place, 1)
        h.addWidget(place, 2)
        return page

    def _page_team(self):
        page = QWidget()
        h = QHBoxLayout(page)
        h.setSpacing(16)
        left = QFrame()
        left.setObjectName("Card")
        lv = QVBoxLayout(left)
        lv.setContentsMargins(14, 12, 14, 12)
        title = QLabel(tr("Team"))
        title.setObjectName("Title")
        lv.addWidget(title)
        self.team_picker = TeamPicker(self.store.folder)
        self.team_picker.changed.connect(self._update_nav)
        lv.addWidget(self.team_picker, 1)
        h.addWidget(left, 3)
        right = QFrame()
        right.setObjectName("Card")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(14, 12, 14, 12)
        rv.setSpacing(8)
        st = QLabel(tr("Summary"))
        st.setObjectName("Title")
        rv.addWidget(st)
        self.summary_lbl = QLabel()
        self.summary_lbl.setWordWrap(True)
        self.summary_lbl.setTextFormat(Qt.TextFormat.PlainText)
        rv.addWidget(self.summary_lbl)
        self.assign_note = QLabel(tr("Every connected phone sees open jobs; assignment names who is responsible."))
        self.assign_note.setObjectName("Hint")
        self.assign_note.setWordWrap(True)
        rv.addWidget(self.assign_note)
        rv.addStretch(1)
        self.size_lbl = QLabel()
        rv.addWidget(self.size_lbl)
        self.size_meter = MeterBar(0, MAX_CAP)
        rv.addWidget(self.size_meter)
        h.addWidget(right, 2)
        return page

    def _limit_note(self):
        if len(self.note_edit.toPlainText()) > 300:
            cur = self.note_edit.textCursor()
            self.note_edit.blockSignals(True)
            self.note_edit.setPlainText(self.note_edit.toPlainText()[:300])
            self.note_edit.setTextCursor(cur)
            self.note_edit.blockSignals(False)

    # -- template -------------------------------------------------------------------------------------------------
    def _picked(self, sid):
        self._selection_changed()
        if self.step() == 0 and self.can_next():
            self.next_step()

    def _selection_changed(self, *_a):
        """The gallery's selection changed (a click, a key, `select()`): show that template's summary and update the buttons."""
        sid = self.gallery.current()
        if sid != self._seen:
            self._seen = sid
            self._show_info(self.gallery.entry(sid) if sid else None)
        self._update_nav()

    def _show_info(self, e):
        if e is None:
            self.info_title.setText(tr("Choose a template to see what it contains."))
            self.info_chip.setVisible(False)
            self.info_desc.setText("")
            self.info_lines.setText("")
            self.info_size.setVisible(False)
            self.info_meter.setVisible(False)
            return
        s = e["summary"]
        self.info_title.setText(safe_shown(e["title"]))
        src = {"builtin": (tr("Built-in"), "neutral"), "modified": (tr("Office version"), "accent")}.get(
            e["source"], (tr("Custom v{n}").format(n=e["rev"]), "accent"))
        self.info_chip.setText(src[0])
        self.info_chip.setKind(src[1])
        self.info_chip.setVisible(True)
        self.info_desc.setText(safe_shown(e["meta"].get("desc", "")))
        lines = [tr("{n} items").format(n=s["nodes"]),
                 tr("{n} questions").format(n=s["questions"] + s["job_questions"]),
                 tr("At least {n} photos").format(n=s["photos_min"])]
        if s["repeats"]:
            lines.append(tr("{n} repeating groups").format(n=s["repeats"]))
        if s["job_questions"]:
            lines.append(tr("{n} job data questions are filled in at the office.").format(n=s["job_questions"]))
        self.info_lines.setText("\n".join(lines))
        self.info_meter.setValue(s["bytes"])
        self.info_meter.setVisible(True)
        self.info_size.setText(size_text(s["bytes"], MAX_CAP))
        self.info_size.setVisible(True)

    def _ensure_form(self):
        """Build the job-data form for the chosen template (again when another template is chosen)."""
        sid = self.gallery.current()
        e = self.gallery.entry(sid) if sid else None
        if e is None:
            return False
        if self._form_for == (e["id"], e["rev"]) and self.form is not None:
            return True
        self.entry = e
        self.schema = clean_schema(e["schema"])
        self._form_for = (e["id"], e["rev"])
        if self.form is not None:
            self.form.setParent(None)
            self.form.deleteLater()
        self.form = QuestionsForm(self.schema.get("job") or ())
        self.form.changed.connect(self._on_form_changed)
        self.form_holder.addWidget(self.form)
        self.data_heading.setVisible(bool(self.schema.get("job")))
        self._on_form_changed()
        return True

    def _on_form_changed(self):
        hint = self.form.title_hint() if self.form is not None else ""
        base = hint or (self.schema["title"] if self.schema else "")
        self.title_edit.setPlaceholderText(base or tr("Optional — defaults to the title question or job ID"))
        self._update_nav()

    # -- steps ----------------------------------------------------------------------------------------------------
    def step(self):
        return self.stack.currentIndex()

    def go(self, i):
        i = max(0, min(self.STEPS - 1, int(i)))
        if i >= 1 and not self._ensure_form():
            i = 0
        self.stack.setCurrentIndex(i)
        self.stepper.setCurrent(i)
        self.step_title.setText([tr("Choose a template"), tr("Job details"), tr("Assign and send")][i])
        if i == 2:
            self._refresh_summary()
        if i == 1 and self.form is not None:
            self.form.focus_first()
        self._update_nav()

    def next_step(self):
        if not self.can_next():
            return
        if self.step() >= self.STEPS - 1:
            self.accept()
        else:
            self.go(self.step() + 1)

    def back_step(self):
        if self.step() > 0:
            self.go(self.step() - 1)

    def can_next(self):
        return self.reason() == ""

    def reason(self):
        """Why the next button is disabled ('' when it is enabled)."""
        i = self.step()
        if i == 0:
            return "" if self.gallery.current() else tr("Choose a template to continue.")
        if self.form is None:
            return tr("Choose a template to continue.")
        if i >= 1:
            bad = self.form.problems()
            if bad:
                return bad[0][1]
            miss = self.form.missing_required()
            if miss:
                return tr("Please fill in \"{q}\".").format(q=miss[0])
        if i == 2:
            team = self.team_picker.team()
            if self.team_picker.chosen_radio.isChecked() and not team:
                return tr("Choose at least one member, or send the job to any field member.")
            if len(team) > MAX_TEAM:
                return tr("Up to {n} members can be assigned to a job.").format(n=MAX_TEAM)
            size = self.payload_size()
            if size is None:
                return tr("This job cannot be sent to the phones. Check the template.")
            if size > MAX_CAP:
                return tr("Too many open jobs to send to the phones (exceeds {kb} KB). Close finished jobs first.").format(
                    kb=MAX_CAP // 1000)
        return ""

    def _update_nav(self):
        i = self.step()
        last = i == self.STEPS - 1
        self.back_btn.setEnabled(i > 0)
        self.next_btn.setText(tr("Create job") if last else tr("Next"))
        why = self.reason()
        self.next_btn.setEnabled(why == "")
        self.reason_lbl.setText(why)
        t = tokens(self)
        arrow = ("arrow-left" if is_rtl() else "arrow-right")
        back_arrow = ("arrow-right" if is_rtl() else "arrow-left")
        self.next_btn.setIcon(_icon("check" if last else arrow, t["accent_text"]))
        self.back_btn.setIcon(_icon(back_arrow, t["icon"]))
        self.next_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft if not is_rtl() else Qt.LayoutDirection.LeftToRight)

    # -- result ---------------------------------------------------------------------------------------------------
    def due(self):
        return self.due_edit.date().toString("yyyy-MM-dd") if self.due_box.isChecked() else None

    def _tpl(self):
        if self.schema is None:
            return None
        base = (self.entry["meta"].get("base") or "").split("@")[0] if self.entry else ""
        tpl = {"id": self.schema["id"], "rev": self.schema["rev"], "title": self.schema["title"],
               "builtin": bool(self.entry and self.entry["builtin"])}
        if base:
            tpl["base"] = base
        return tpl

    def spec(self):
        """The keyword arguments of `JobStore.create` / `JobsDialog.create_job` for the job being made."""
        self._ensure_form()
        loc, area = self.place.result()
        team = self.team_picker.team()
        return {
            "schema": copy.deepcopy(self.schema),
            "data": self.form.values() if self.form is not None else {},
            "title": self.title_edit.text().strip(),
            "loc": loc,
            "to": team[0]["n"] if team else "",
            "due": self.due(),
            "area": area,
            "team": team,
            "note": self.note_edit.toPlainText().strip()[:300],
            "tpl": self._tpl(),
        }

    def draft_job(self):
        """The job as it would be created, or None when it cannot be built."""
        s = self.spec()
        try:
            return new_job(s["schema"], data=s["data"], title=s["title"], loc=s["loc"], to=s["to"], due=s["due"],
                           area=s["area"], team=s["team"], note=s["note"], tpl=s["tpl"])
        except ValueError:
            return None

    def payload_size(self):
        """Bytes of the phone payload with the new job added to the open ones; None when it cannot be built."""
        if self.schema is None:
            return None
        draft = self.draft_job()
        if draft is None:
            return None
        return payload_size(self.store.list_jobs(status="open") + [draft])

    def _refresh_summary(self):
        s = self.spec()
        lines = [self.schema["title"] if self.schema else ""]
        title = s["title"] or (self.form.title_hint() if self.form else "")
        if title:
            lines.append(tr("Job: {t}").format(t=title))
        if s["area"]:
            lines.append(tr("Place: an area around {c}").format(c=lri(f"{s['loc'][0]:.5f}, {s['loc'][1]:.5f}")))
        elif s["loc"]:
            lines.append(tr("Place: {c}").format(c=lri(f"{s['loc'][0]:.5f}, {s['loc'][1]:.5f}")))
        else:
            lines.append(tr("Place: none"))
        lines.append(tr("Due {date}").format(date=lri(s["due"])) if s["due"] else tr("No due date"))
        lines.append(tr("Team: {n}").format(n="، ".join(m["n"] for m in s["team"])) if s["team"]
                     else tr("Team: any field member"))
        if s["note"]:
            lines.append(tr("Note: {n}").format(n=s["note"]))
        self.summary_lbl.setText("\n".join(lines))
        size = self.payload_size()
        self._size = size
        self.size_meter.setValue(size or 0)
        self.size_lbl.setText(size_text(size, MAX_CAP) if size is not None else "")

# ---- editing a job ---------------------------------------------------------------------------------------------------

class JobEditDialog(QDialog):
    """Change the office-side details of a job: title, due date, note, team and place. The template copy never changes."""

    def __init__(self, store, job, iface=None, parent=None):
        super().__init__(parent)
        self.setObjectName("CapWizard")
        self.setWindowTitle(tr("Edit job details"))
        self.resize(900, 620)
        self.job = job
        h = QHBoxLayout(self)
        left = QVBoxLayout()
        form = QFormLayout()
        self.title_edit = QLineEdit(job.get("title") or "")
        self.title_edit.setMaxLength(80)
        form.addRow(tr("Job title"), self.title_edit)
        due_row = QHBoxLayout()
        self.due_box = QCheckBox(tr("Due on"))
        self.due_edit = QDateEdit(QDate.currentDate().addDays(7))
        self.due_edit.setDisplayFormat("yyyy-MM-dd")
        self.due_edit.setCalendarPopup(True)
        if job.get("due"):
            self.due_box.setChecked(True)
            self.due_edit.setDate(QDate.fromString(job["due"], "yyyy-MM-dd"))
        self.due_edit.setEnabled(self.due_box.isChecked())
        self.due_box.toggled.connect(self.due_edit.setEnabled)
        due_row.addWidget(self.due_box)
        due_row.addWidget(self.due_edit)
        due_row.addStretch(1)
        form.addRow(tr("Due date"), due_row)
        self.note_edit = QPlainTextEdit(job.get("note") or "")
        self.note_edit.setFixedHeight(70)
        self.note_edit.setTabChangesFocus(True)
        form.addRow(tr("Office note"), self.note_edit)
        left.addLayout(form)
        self.team_picker = TeamPicker(store.folder, selected=job.get("team") or
                                      ([{"id": "", "n": job["to"]}] if job.get("to") else []))
        left.addWidget(self.team_picker, 1)
        h.addLayout(left, 1)
        right = QVBoxLayout()
        self.place = PlaceMap(iface)
        self.place.set_result(job.get("loc"), job.get("area"))
        right.addWidget(self.place, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        right.addWidget(buttons)
        h.addLayout(right, 1)
        self.setStyleSheet(jobs_qss(tokens(self), "CapWizard"))

    def changes(self):
        """Keyword arguments for `JobStore.update`."""
        loc, area = self.place.result()
        team = self.team_picker.team()
        return {"title": self.title_edit.text().strip() or self.job.get("title") or "",
                "due": self.due_edit.date().toString("yyyy-MM-dd") if self.due_box.isChecked() else None,
                "note": self.note_edit.toPlainText().strip()[:300],
                "team": team, "to": team[0]["n"] if team else "", "loc": loc, "area": area}


__all__ = ["NewJobWizard", "JobEditDialog", "PlaceMap", "TeamPicker", "QuestionsForm", "team_members"]
