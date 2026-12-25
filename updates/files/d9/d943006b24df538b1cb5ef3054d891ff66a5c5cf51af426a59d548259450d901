"""The widgets of the result: the page inside the tool window (``ResultCard``) and the message-bar line used when
the window is gone (``announce``). Both only word the RunRecord of ``result.py``."""
import os
import time

from qgis import utils
from qgis.core import (Qgis, QgsCoordinateTransform, QgsFeatureRequest, QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.PyQt.QtCore import QEvent, QObject, Qt, QUrl
from qgis.PyQt.QtGui import QDesktopServices
from qgis.PyQt.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit,
                                 QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from .. import explain, metres
from ..i18n import tr
from ..ui_kit import safe
from ..ui_kit import tokens as tk
from ..ui_kit.draw import ElidedLabel, StatusGlyph
from ..ui_kit.flow import FlowLayout
from ..ui_kit.jobs import JobRunner
from ..ui_kit.sources import snapshot
from . import runs
from . import undo as undo_mod
from .names import bar_text
from .result import crs_name, isolate, latin, number, PLANAR

TOTAL_FEATURES = 200000      # the length or area of a result is summed over at most this many features ...
TOTAL_SECONDS = 2.0          # ... and for at most this long; beyond, it is said to be partial


def soft(text):
    """A long name without spaces may break after _ \\ / so it never widens a narrow pane."""
    for mark in ("_", "\\", "/"):
        text = text.replace(mark, mark + "\u200b")
    return text


def aligned(text):
    """In a right-to-left language a line that begins with a Latin name must still start at the right."""
    return "\u200f" + text if text and QApplication.isRightToLeft() else text


def duration(seconds):
    seconds = max(seconds, 0.1)          # "0.0 seconds" says nothing
    if seconds < 60:
        return tr("{s} seconds").format(s=latin(f"{seconds:.1f}" if seconds < 10 else f"{seconds:.0f}"))
    return tr("{m} minutes {s} seconds").format(m=latin(int(seconds // 60)), s=latin(int(seconds % 60)))


def _figure(value):
    return latin(f"{value:,.0f}" if value >= 100 else f"{value:,.2f}")


def area_text(m2):
    if m2 < 10000:
        return tr("{v} m²").format(v=_figure(m2))
    if m2 < 1e7:
        return tr("{v} hectares").format(v=_figure(m2 / 10000))
    return tr("{v} km²").format(v=_figure(m2 / 1e6))


def length_text(m):
    return tr("{v} m").format(v=_figure(m)) if m < 10000 else tr("{v} km").format(v=_figure(m / 1000))


def change_text(change):
    """One changed layer in words: what the run did, then where those changes are now."""
    name = isolate(change["name"])
    said = []
    if change["edited"] and not (change["added"] or change["removed"]):
        said.append(tr("Features changed in {layer}: {n}.").format(layer=name, n=latin(change["edited"])))
    elif change["edited"] or change["added"] or change["removed"]:
        parts = [tr(text).format(n=latin(change[key])) for key, text in
                 (("edited", "changed: {n}"), ("added", "added: {n}"), ("removed", "removed: {n}")) if change[key]]
        said.append(tr("Features of {layer}, {list}.").format(layer=name, list=tr(", ").join(parts)))
    if change["fields_added"]:
        said.append(tr("Fields added to {layer}: {n}.").format(layer=name, n=latin(change["fields_added"])))
    if change["fields_removed"]:
        said.append(tr("Fields removed from {layer}: {n}.").format(layer=name, n=latin(change["fields_removed"])))
    state = change["state"]
    if change["gone"]:
        said.append(tr("The layer is no longer in the map."))
    elif state == "unsaved":
        said.append(tr("Not saved yet."))
    elif state == "partly":
        said.append(tr("Part of these changes has been taken back since. Not saved yet."))
    elif state == "saved":
        said.append(tr("Saved."))
    elif state == "undone":
        said.append(tr("These changes have been taken back."))
    elif state == "discarded":
        said.append(tr("The layer's unsaved edits have been discarded, including those made before this run.")
                    if change["had_edits"] else
                    tr("The layer's unsaved edits have been discarded: nothing of this run is kept."))
    return " ".join(said)


def headline(record):
    """-> (kind, title)"""
    if record.cancelled:
        return "warning", tr("Cancelled")
    if not record.ok:
        return "danger", tr("The tool did not finish")
    if record.missing:
        return "warning", tr("Finished, but an output was not made")
    return "success", tr("Done")


def reason(record):
    """The failed run explained: an explain rule when one matches, else the run's own last line."""
    found = explain.explain_text("\n".join(record.errors)) if record.errors else None
    line = record.errors[-1] if record.errors else ""
    return found, line


def counts_text(record):
    ticket = record.ticket
    parts = []
    if ticket.count_in is not None:
        parts.append(tr("Features in: {n}").format(n=latin(ticket.count_in))
                     + (" " + tr("(selected only)") if ticket.selected_only else ""))
    vectors = [o for o in record.outputs if o["count"] is not None]
    if record.ok and not record.cancelled and not ticket.iterate and len(vectors) == 1 and len(record.outputs) == 1:
        parts.append(tr("Features out: {n}").format(n=latin(vectors[0]["count"])))
    return " · ".join(parts)


def crs_text(record):
    crs_out = next((o["crs"] for o in record.outputs if o["crs"] is not None and o["crs"].isValid()), None)
    if crs_out is None or not record.ok or record.cancelled:
        return ""
    crs_in = record.ticket.crs_in
    if crs_in is not None and crs_in.isValid() and crs_in != crs_out:
        return tr("Result system: {out}. Input system: {inp}.").format(out=crs_name(crs_out), inp=crs_name(crs_in))
    if record.ticket.alg_id in PLANAR and crs_in is not None and crs_in == crs_out:
        return tr("Computed in {crs}").format(crs=crs_name(crs_out))
    return tr("Result system: {crs}").format(crs=crs_name(crs_out))


def summary(record):
    """One line for the message bar."""
    _kind, title = headline(record)
    parts = [record.ticket.name, title]
    if record.changes:
        parts.append(" ".join(change_text(c) for c in record.changes))
    elif not record.ok and not record.cancelled:
        found, line = reason(record)
        parts.append(found["title"] if found else line)
    else:
        parts.append(counts_text(record))
        if record.ok and len(record.outputs) == 1:
            parts.append(isolate(record.outputs[0]["name"]))
    return " · ".join(p for p in parts if p)


def _totals(items, feedback):
    """Sum of areas or of lengths of each result layer: at most TOTAL_FEATURES features and TOTAL_SECONDS seconds
    in all. -> [(index, metres or square metres, is_area, features read, partial)]"""
    deadline = time.monotonic() + TOTAL_SECONDS
    out, read = [], 0
    for index, source, measure, plain, is_area in items:
        total, n, partial = 0.0, 0, False
        request = QgsFeatureRequest().setNoAttributes()
        for feature in source.getFeatures(request):
            if feedback.isCanceled():
                return []
            if read >= TOTAL_FEATURES or time.monotonic() > deadline:
                partial = True
                break
            read += 1
            n += 1
            geometry = feature.geometry()
            if geometry.isNull():
                continue
            if plain:
                total += geometry.area() * plain ** 2 if is_area else geometry.length() * plain
            elif is_area:
                total += measure.convertAreaMeasurement(measure.measureArea(geometry), Qgis.AreaUnit.SquareMeters)
            else:
                total += measure.convertLengthMeasurement(measure.measureLength(geometry), Qgis.DistanceUnit.Meters)
        out.append((index, total, is_area, n, partial))
    return out


def _label(text, name="", wrap=True):
    label = QLabel(aligned(text))
    if name:
        label.setObjectName(name)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setMinimumWidth(1)
    return label


def _button(text, slot, name=""):
    button = QPushButton(text)
    if name:
        button.setObjectName(name)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setAutoDefault(False)          # Enter in the window must stay the window's own button
    button.clicked.connect(slot)
    return button


def _qss(t):
    return f"""
#ResultPage, #ResultBody {{ background: {t['window']}; border: none; }}
#ResultBody QLabel {{ color: {t['text']}; background: transparent; }}
#ResultBody QLabel#RTitle {{ font-size: 16px; font-weight: 600; }}
#ResultBody QLabel#RName {{ font-weight: 600; }}
#ResultBody QLabel#RDim {{ color: {t['text_dim']}; }}
#ResultBody QLabel#RHead {{ color: {t['brass_text']}; font-weight: 600; padding-top: 6px; }}
#ResultBody QFrame#RCard {{ background: {t['base']}; border: 1px solid {t['border']}; border-radius: 8px; }}
#ResultBody QFrame#RDone {{ background: {t['accent_soft']}; border: 1px solid {t['accent']}; border-radius: 8px; }}
#ResultBody QFrame#RWarn {{ background: {t['warning_soft']}; border: 1px solid {t['warning']}; border-radius: 8px; }}
#ResultBody QFrame#RBad {{ background: {t['danger_soft']}; border: 1px solid {t['danger']}; border-radius: 8px; }}
#ResultBody QPushButton {{ background: {t['button']}; color: {t['text']}; border: 1px solid {t['control_border']};
    border-radius: 6px; padding: 4px 12px; min-height: 18px; }}
#ResultBody QPushButton:hover {{ background: {t['hover']}; }}
#ResultBody QPushButton:focus {{ border-color: {t['accent']}; }}
#ResultBody QPushButton#RPrimary {{ background: {t['accent']}; color: {t['accent_text']};
    border-color: {t['accent']}; font-weight: 600; }}
#ResultBody QPushButton#RPrimary:hover {{ background: {t['accent_hover']}; }}
#ResultBody QPushButton#RPrimary:disabled {{ background: {t['mid']}; color: {t['text_disabled']}; }}
#ResultBody QPushButton#RLink {{ background: transparent; border: none; color: {t['accent']}; padding: 2px 4px; }}
#ResultBody QPushButton#RLink:hover {{ text-decoration: underline; }}
#ResultBody QPlainTextEdit {{ background: {t['base']}; color: {t['text']}; border: 1px solid {t['border']};
    border-radius: 6px; }}
"""


class ResultCard(QScrollArea):
    """``ResultCard(record, host)``. ``host`` may offer ``run_again()``, ``other_layer()``; without them the same
    buttons open the tool afresh, filled in."""

    def __init__(self, record, host=None, parent=None):
        super().__init__(parent)
        self.record = record
        self.host = host
        self._mode = None
        self._totals_labels = {}
        self.jobs = None
        self.log_box = None
        self.undo_button = self.save_button = None
        self._change_labels = []
        self.setObjectName("ResultPage")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("ResultBody")
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(10, 10, 10, 10)
        self.v.setSpacing(8)
        self._head()
        if not record.ok and not record.cancelled:
            self._failure()
        self._changes()
        self._outputs()
        self._actions()
        self._how()
        self.v.addStretch(1)
        self.setWidget(body)
        self._restyle()
        token = record.ticket.undo
        if token is not None:
            token.changed.connect(self.refresh_changes)
        self._start_totals()

    # -- parts ------------------------------------------------------------------------------------------------
    def _frame(self, name="RCard"):
        frame = QFrame()
        frame.setObjectName(name)
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)
        self.v.addWidget(frame)
        return lay

    def _flow(self, layout, buttons):
        holder = QWidget()
        flow = FlowLayout(holder, 6, 6)
        flow.setContentsMargins(0, 2, 0, 0)
        for button in buttons:
            flow.addWidget(button)
        policy = holder.sizePolicy()
        policy.setHeightForWidth(True)
        policy.setVerticalPolicy(QSizePolicy.Policy.Minimum)
        holder.setSizePolicy(policy)
        layout.addWidget(holder)
        return holder

    def _head(self):
        record = self.record
        kind, title = headline(record)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.glyph = StatusGlyph(kind, 24)
        row.addWidget(self.glyph, 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title = _label(title, "RTitle")
        texts.addWidget(self.title)
        texts.addWidget(_label(" · ".join((record.ticket.name, duration(record.seconds))), "RDim"))
        row.addLayout(texts, 1)
        self.v.addLayout(row)
        for text in (counts_text(record), crs_text(record)):
            if text:
                self.v.addWidget(_label(text, "RDim"))

    def _failure(self):
        found, line = reason(self.record)
        box = self._frame("RBad")
        if found:
            box.addWidget(_label(found["title"], "RName"))
            box.addWidget(_label(found["cause"]))
            box.addWidget(_label(found["fix"]))
        if line:
            box.addWidget(_label(soft(isolate(line)), "RDim" if found else ""))
        else:
            box.addWidget(_label(tr("The tool gave no reason. The details may say more.")))
        buttons = []
        explainer = explain._instance
        if found and found["action"] and explainer is not None and \
                not (found["action"] == "folder" and not found["path"]):
            text = explainer.action_label(found["action"])
            if text:
                buttons.append(_button(text, self.run_fix, "RPrimary"))
        buttons.append(_button(tr("Copy details"), self.copy_details))
        self._flow(box, buttons)

    def _changes(self):
        if not self.record.changes:
            return
        box = self._frame("RWarn")
        if self.record.cancelled:
            box.addWidget(_label(tr("It was stopped part way: what had been changed by then is in the layer.")))
        self._change_labels = []
        for change in self.record.changes:
            label = _label(change_text(change), "RName")
            box.addWidget(label)
            self._change_labels.append(label)
        self.undo_button = _button(tr("Undo"), self.take_back, "RPrimary")
        first = self.record.changes[0]["name"]
        self.save_button = _button(tr("Save the edits of {layer}").format(layer=isolate(first)), self.save_edits)
        self._flow(box, [self.undo_button, self.save_button])
        self.refresh_changes()

    def _outputs(self):
        record = self.record
        if record.missing:
            box = self._frame("RWarn")
            box.addWidget(_label(tr("Not made: {list}").format(list=tr(", ").join(record.missing)), "RName"))
        stopped = record.cancelled or not record.ok
        for i, out in enumerate(record.outputs):
            box = self._frame("RWarn" if stopped else "RDone")
            box.addWidget(_label(soft(isolate(out["name"])), "RName"))
            if stopped:
                box.addWidget(_label(tr("An unfinished result was left in the map. Do not rely on it.")))
            facts = []
            if out["count"] is not None:
                facts.append(tr("Features: {n}").format(n=latin(out["count"])))
            if not out["path"]:
                facts.append(tr("Temporary layer, not saved to a file"))
            elif out["temporary"]:
                facts.append(tr("Temporary file, not kept for later"))
            if not out["in_map"]:
                facts.append(tr("Not added to the map"))
            if facts:
                box.addWidget(_label(" · ".join(facts), "RDim"))
            total = _label("", "RDim")
            total.hide()
            box.addWidget(total)
            self._totals_labels[i] = total
            if out["path"]:
                self._path_row(box, out["path"])
        if record.values:
            box = self._frame()
            for label, text in record.values:
                box.addWidget(_label(soft(f"{label}: {text}")))

    def _path_row(self, box, path):
        label = ElidedLabel(aligned(latin(path)))
        label.setObjectName("RDim")
        label.setTextFormat(Qt.TextFormat.PlainText)
        box.addWidget(label)
        links = [_button(tr("Copy path"), self.copy_path, "RLink"),
                 _button(tr("Open folder"), self.open_folder, "RLink")]
        for link in links:
            link.setProperty("path", path)
        self._flow(box, links)

    def _actions(self):
        record = self.record
        buttons = []
        done = record.ok and not record.cancelled
        if done and self._map_layers() and getattr(utils, "iface", None) is not None:
            buttons.append(_button(tr("Zoom to result"), self.zoom, "RPrimary"))
            buttons.append(_button(tr("Style"), self.style_result))
        again = tr("Run again") if hasattr(self.host, "run_again") else tr("Open again with the same settings")
        buttons.append(_button(again, self.run_again))
        if done and record.ticket.main_param and not record.ticket.in_place:
            buttons.append(_button(tr("Run it on another layer"), self.other_layer))
        holder = QVBoxLayout()
        self.v.addLayout(holder)
        self._flow(holder, buttons)
        holder.addWidget(_button(tr("Details and log"), self.toggle_log, "RLink"), 0, Qt.AlignmentFlag.AlignLeading)
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.log_box.setPlainText(record.log)
        self.log_box.setMinimumHeight(160)
        self.log_box.hide()
        holder.addWidget(self.log_box)

    def _how(self):
        rows = self.record.ticket.settings
        if not rows:
            return
        self.v.addWidget(_label(tr("How it was made"), "RHead"))
        grid_holder = QWidget()
        grid = QGridLayout(grid_holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        rows = [(tr("Tool"), self.record.ticket.name)] + rows
        for i, (label, text) in enumerate(rows):
            grid.addWidget(_label(label, "RDim"), i, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(_label(soft(text)), i, 1, Qt.AlignmentFlag.AlignTop)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 3)
        self.v.addWidget(grid_holder)

    # -- totals -----------------------------------------------------------------------------------------------
    def _start_totals(self):
        if not self.record.ok or self.record.cancelled:
            return
        items = []
        for i, out in enumerate(self.record.outputs):
            layer = safe.layer(out["lid"])
            if not isinstance(layer, QgsVectorLayer) or i not in self._totals_labels:
                continue
            kind = layer.geometryType()
            if kind not in (Qgis.GeometryType.Line, Qgis.GeometryType.Polygon):
                continue
            crs = layer.crs()
            plain = None
            if not crs.isValid() or metres.is_local(crs, layer.extent()):
                plain = metres.unit_metres(crs) or 1.0
            items.append((i, snapshot(layer).source, metres.measure(crs), plain,
                          kind == Qgis.GeometryType.Polygon))
        if not items:
            return
        self.jobs = JobRunner(self, 0)
        self.jobs.done.connect(self.show_totals)
        self.jobs.submit(_totals, items, [o["lid"] for o in self.record.outputs if o["lid"]])

    def show_totals(self, _generation, rows):
        for index, total, is_area, read, partial in rows or []:
            label = self._totals_labels.get(index)
            if label is None or (partial and not read):
                continue
            text = (tr("Sum of areas: {v}") if is_area else tr("Total length: {v}")).format(
                v=area_text(total) if is_area else length_text(total))
            if partial:
                text += " " + tr("(partial: the first {n} features)").format(n=latin(read))
            label.setText(aligned(text))
            label.show()

    # -- actions ----------------------------------------------------------------------------------------------
    def refresh_changes(self):
        try:
            token = self.record.ticket.undo
            now = undo_mod.report(token)
            for label, change in zip(self._change_labels, now):
                label.setText(aligned(change_text(change)))
            if self.undo_button is not None:
                self.undo_button.setVisible(undo_mod.can(token))
            if self.save_button is not None:
                layers = [safe.layer(c["lid"]) for c in now if c["state"] in ("unsaved", "partly")]
                self.save_button.setVisible(any(layer is not None and layer.isEditable() and layer.isModified()
                                                for layer in layers))
        except Exception as e:  # noqa: BLE001 - called by signals
            _warn(e)

    def take_back(self, _checked=False):
        try:
            undo_mod.undo(self.record.ticket.undo)
            self.refresh_changes()
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def save_edits(self, _checked=False):
        try:
            problem = undo_mod.save(self.record.ticket.undo)
            self.refresh_changes()
            if problem:
                box = self._frame("RBad")
                box.addWidget(_label(tr("The edits could not be saved:")))
                box.addWidget(_label(soft(isolate(problem))))
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def _map_layers(self):
        return [layer for layer in (safe.layer(o["lid"]) for o in self.record.outputs) if layer is not None]

    def zoom(self, _checked=False):
        try:
            canvas = utils.iface.mapCanvas()
            target = canvas.mapSettings().destinationCrs()
            box = QgsRectangle()
            box.setNull()
            for layer in self._map_layers():
                if isinstance(layer, QgsVectorLayer):
                    layer.updateExtents()
                extent = layer.extent()
                if extent.isNull():
                    continue
                if target.isValid() and layer.crs().isValid() and layer.crs() != target:
                    extent = QgsCoordinateTransform(layer.crs(), target, QgsProject.instance()).transformBoundingBox(
                        extent)
                box.combineExtentWith(extent)
            if not box.isNull():
                box.scale(1.1)
                canvas.setExtent(box)
                canvas.refresh()
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def style_result(self, _checked=False):
        try:
            layers = self._map_layers()
            if layers:
                utils.iface.showLayerProperties(layers[0])
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def run_again(self, _checked=False):
        try:
            if hasattr(self.host, "run_again"):
                self.host.run_again()
            else:
                runs.open_filled(self.record.ticket.alg_id, self.record.ticket.parameters)
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def other_layer(self, _checked=False):
        try:
            ticket = self.record.ticket
            if hasattr(self.host, "other_layer"):
                self.host.other_layer()
            else:
                params = {k: v for k, v in ticket.parameters.items() if k != ticket.main_param}
                runs.open_filled(ticket.alg_id, params)
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def toggle_log(self, _checked=False):
        self.log_box.setVisible(self.log_box.isHidden())

    def copy_details(self, _checked=False):
        found, _line = reason(self.record)
        head = [found["title"]] if found else []
        QApplication.clipboard().setText("\n".join([self.record.ticket.name] + head + ["", self.record.log]))

    def run_fix(self, _checked=False):
        try:
            found, _line = reason(self.record)
            if found and explain._instance is not None:
                explain._instance.run_action({"rule": {"action": found["action"]}, "path": found["path"]})
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def copy_path(self, _checked=False):
        QApplication.clipboard().setText(self.sender().property("path"))

    def open_folder(self, _checked=False):
        folder = os.path.dirname(self.sender().property("path"))
        if os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # -- look -------------------------------------------------------------------------------------------------
    def _restyle(self):
        t = tk.ambient()
        mode = tk.mode_of(t)
        if mode != self._mode:
            self._mode = mode
            self.setStyleSheet(_qss(t))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.ApplicationPaletteChange):
            self._restyle()


def _warn(error):
    from qgis.core import QgsMessageLog

    QgsMessageLog.logMessage(f"tool result: {error!r}", "Biruni GIS", Qgis.MessageLevel.Warning)


# ---- the message bar ----------------------------------------------------------------------------------------
class _BarLine(QObject):
    """The buttons of the message-bar line; lives as long as the line."""

    def __init__(self, record, item):
        super().__init__(item)
        self.record = record
        self.item = item
        token = record.ticket.undo
        self.undo_button = self.save_button = None
        if record.changes:
            self.undo_button = _button(tr("Undo"), self.take_back)
            self.save_button = _button(tr("Save"), self.save_edits)
            for button in (self.undo_button, self.save_button):
                item.layout().addWidget(button)
            token.changed.connect(self.refresh)
        item.layout().addWidget(_button(tr("Details"), self.details))
        self.refresh()

    def refresh(self):
        try:
            if self.undo_button is None:
                return
            token = self.record.ticket.undo
            self.undo_button.setVisible(undo_mod.can(token))
            self.save_button.setVisible(any(c["state"] in ("unsaved", "partly") for c in undo_mod.report(token)))
            self.item.setText(bar_text(summary_of(self.record, undo_mod.report(token))))
        except Exception as e:  # noqa: BLE001
            _warn(e)

    def take_back(self, _checked=False):
        undo_mod.undo(self.record.ticket.undo)

    def save_edits(self, _checked=False):
        problem = undo_mod.save(self.record.ticket.undo)
        self.refresh()
        if problem:
            self.item.setText(bar_text(tr("The edits could not be saved:") + " " + problem))

    def details(self, _checked=False):
        from qgis.PyQt.QtWidgets import QDialog

        dialog = QDialog(self.item.window())
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle(self.record.ticket.name)
        lay = QVBoxLayout(dialog)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(ResultCard(self.record, None))
        dialog.resize(460, 560)
        dialog.show()


def summary_of(record, changes):
    record.changes = changes
    return summary(record)


def announce(record, plugin):
    """-> the message-bar item, or None without a window to show it in."""
    iface = getattr(plugin, "iface", None) or getattr(utils, "iface", None)
    if iface is None:
        return None
    bar = iface.messageBar()
    item = bar.createMessage("", bar_text(summary(record)))
    _BarLine(record, item)
    good = record.ok and not record.cancelled and not record.missing
    level = Qgis.MessageLevel.Success if good else Qgis.MessageLevel.Warning
    bar.pushWidget(item, level, 0 if record.changes or not good else 15)
    return item
