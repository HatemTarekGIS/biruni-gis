"""The Select window: one dock, two tabs (location, data), one count, one button."""
import json

from qgis.core import Qgis, QgsCoordinateTransform, QgsExpression, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from .. import row_count, selection_sets
from ..i18n import tr
from ..ui_kit import fmt, safe, sources
from ..ui_kit.banner import Banner
from ..ui_kit.chips import Chip, Segmented
from ..ui_kit.count import CountBar
from ..ui_kit.dock import KitDock
from ..ui_kit.flow import FlowLayout
from ..ui_kit.jobs import JobRunner
from ..ui_kit.preview import Preview
from ..ui_kit.states import StateStack
from . import after, conditions, engine
from .data_tab import DataTab
from .location_tab import LocationTab
from .rows import fit_chip, short
from .spec import Group, Spec

BEHAVIOR = {"new": Qgis.SelectBehavior.SetSelection, "add": Qgis.SelectBehavior.AddToSelection,
            "remove": Qgis.SelectBehavior.RemoveFromSelection, "common": Qgis.SelectBehavior.IntersectSelection}


def _fields_of(group):
    """The fields the conditions of a saved tree name."""
    out = set()
    for item in group.items:
        out |= _fields_of(item) if isinstance(item, Group) else ({item.field} if item.field else set())
    return out


def _count_rows(args, feedback):
    """The layer's features counted in the task, for a layer whose own count cannot be trusted."""
    return {"rows": args["snap"].rows(feedback)}


class SelectDock(KitDock):
    def __init__(self, plugin):
        super().__init__(plugin, "BiruniSelect", tr("Select"), glyph="select", subtitle="")
        self.spec = Spec()
        self._tab = "location"
        self._layers = []                   # [(lid, name, has_geometry)]
        self._kinds = {}                    # field -> kind of the target
        self._last_ref = {}                 # target id -> the reference used with it last
        self._ids = None                    # ids of the last finished count
        self._fresh = False                 # that count is for what the tabs say now
        self._counted_ref = None            # the selected reference ids it used ("only the selected")
        self._blocked = None                # (why, signature) of a saved selection not restored whole
        self._watched = {}                  # ids of the layers whose edits make it old
        self._last = (0, 0)
        self._busy_view = False
        canvas = plugin.iface.mapCanvas()
        self._canvas = canvas
        self._jobs = JobRunner(self)
        self._conns.connect(self._jobs.done, self._on_counted)
        self._conns.connect(self._jobs.failed, self._on_failed)
        self.preview = Preview(canvas)

        # ---- body -----------------------------------------------------------------------------------------------
        self.empty = StateStack()
        self.empty.setMinimumHeight(240)
        self.empty.act.connect(self._add_data)
        self.empty.show_empty("map", tr("Add a vector layer first"), "", tr("Add data"))
        self.add(self.empty)
        self.main = QWidget()
        mv = QVBoxLayout(self.main)
        mv.setContentsMargins(0, 0, 0, 0)
        mv.setSpacing(12)
        self.tabs = Segmented()
        self.tabs.set_items([("location", tr("Location")), ("data", tr("Data"))])
        self.tabs.changed.connect(self._tab_changed)
        mv.addWidget(self.tabs)
        self.pages = QStackedWidget()
        self.location_tab = LocationTab()
        self.data_tab = DataTab()
        self.pages.addWidget(self.location_tab)
        self.pages.addWidget(self.data_tab)
        mv.addWidget(self.pages)
        self._show_tab("location")
        self.after = after.AfterBar()
        mv.addWidget(self.after)
        self.add(self.main)
        self.body.addStretch(1)

        lt = self.location_tab
        lt.target_chosen.connect(self._target_chosen)
        lt.reference_chosen.connect(self._reference_chosen)
        lt.relation_chosen.connect(self._relation_chosen)
        lt.distance_changed.connect(self._distance_changed)
        lt.only_selected_toggled.connect(self._only_selected)
        lt.in_view_toggled.connect(self._in_view)
        dt = self.data_tab
        dt.changed.connect(self._data_changed)
        dt.target_chosen.connect(self._target_chosen)
        dt.released.connect(self._released)
        af = self.after
        af.zoom.connect(self._zoom)
        af.table.connect(self._table)
        af.save_layer.connect(self._save_layer)
        af.save_conditions.connect(self._save_conditions)
        af.load_saved.connect(self._load_saved)
        af.delete_saved.connect(self._delete_saved)
        af.expression_edited.connect(self._expression_edited)

        # ---- footer ---------------------------------------------------------------------------------------------
        foot = QVBoxLayout()
        foot.setSpacing(8)
        self.chips = QWidget()
        self.chips_flow = FlowLayout(self.chips)
        self.chips_flow.setContentsMargins(0, 0, 0, 0)
        foot.addWidget(self.chips)
        self.banner = Banner("danger", "")
        self.banner.hide()
        foot.addWidget(self.banner)
        self.count = CountBar()
        self.count.cancel.connect(self._cancel_count)
        foot.addWidget(self.count)
        self.how = Segmented()
        self.how.set_items([("new", tr("New"), tr("New selection")), ("add", tr("Add"), tr("Add to the selection")),
                            ("remove", tr("Remove"), tr("Remove from the selection")),
                            ("common", tr("Common"), tr("Keep only what is common"))])
        self.how.changed.connect(self._how_changed)
        foot.addWidget(self.how)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.show_map = Chip(tr("Show on the map"), checkable=True)
        self.show_map.setChecked(True)
        self.show_map.toggled.connect(self._show_map_toggled)
        row.addWidget(self.show_map)
        row.addStretch(1)
        self.select_btn = QPushButton(tr("Select"))
        self.select_btn.setObjectName("Primary")
        self.select_btn.clicked.connect(self._apply)
        row.addWidget(self.select_btn)
        foot.addLayout(row)
        self.why = QLabel()                 # why Select is off: a tooltip alone is not seen
        self.why.setObjectName("Hint")
        self.why.setWordWrap(True)
        self.why.hide()
        foot.addWidget(self.why)
        self.add_footer(foot)

        self._conns.connect(canvas.selectionChanged, self._on_selection)
        self._conns.connect(canvas.extentsChanged, self._on_extent)
        proj = QgsProject.instance()
        self._conns.connect(proj.layersAdded, self._layers_changed)
        self._conns.connect(proj.layersRemoved, self._layers_changed)
        self._conns.connect(proj.cleared, self._layers_changed)
        self._conns.connect(self.visibilityChanged, self._on_visible)
        self._refresh_layers()

    # ==== opening ===============================================================================================
    def open_tab(self, tab="location", layer_id=None):
        """Show a tab (and make the layer the target). A tab that is asked for by its own command also switches its
        part on: a person who opens Select by location wants a location."""
        self._refresh_layers()
        lid = layer_id or self._active_vector() or (self._layers[0][0] if self._layers else "")
        if lid and lid != self.spec.target:
            self._set_target(lid)
        elif not self.spec.target and lid:
            self._set_target(lid)
        tab = tab if tab in ("location", "data") else "location"
        if tab == "location" and self._has_geometry(self.spec.target):
            self.spec.location = True
        self._show_tab(tab)
        self._summary()
        self._recount_later()

    def _active_vector(self):
        lyr = getattr(self.plugin.iface, "activeLayer", lambda: None)()
        lid = lyr.id() if isinstance(lyr, QgsVectorLayer) else ""
        lyr = None
        return lid

    def _show_tab(self, tab):
        self._tab = tab
        self.tabs.set_current(tab)
        shown = self.location_tab if tab == "location" else self.data_tab
        for page in (self.location_tab, self.data_tab):      # a stack is as tall as its tallest page unless the others are ignored
            page.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred if page is shown
                               else QSizePolicy.Policy.Ignored)
        self.pages.setCurrentWidget(shown)
        if tab == "data":
            self.data_tab.ensure_one()

    def _tab_changed(self, key):
        self._show_tab(key)

    # ==== the layers =============================================================================================
    def _refresh_layers(self):
        if self._closed:
            return
        root = QgsProject.instance().layerTreeRoot()
        out = []
        for node in root.findLayers():
            lyr = node.layer()
            if isinstance(lyr, QgsVectorLayer) and lyr.isValid():
                out.append((lyr.id(), lyr.name(), lyr.isSpatial()))
        lyr = None
        self._layers = out
        have = bool(out)
        self.empty.setVisible(not have)
        self.main.setVisible(have)
        self.footer_frame.setVisible(have)
        if not have:
            self.spec.target = ""
            self.preview.clear()
            self._jobs.cancel()
            self.set_header(title=tr("Select"), subtitle="")
            return
        if self.spec.target not in [x[0] for x in out]:
            self._set_target(self._active_vector() or out[0][0])
        else:
            self._push()

    def _layers_changed(self, *_args):
        self.later.call("_refresh_layers")

    def _has_geometry(self, lid):
        return any(k == lid and g for k, _n, g in self._layers)

    def _name_of(self, lid):
        return next((n for k, n, _g in self._layers if k == lid), "")

    def _set_target(self, lid):
        lyr = safe.layer(lid)
        if lyr is None:
            return
        self._kinds = {f.name(): sources.kind_of(f) for f in lyr.fields()}
        fields = [(f.name(), sources.kind_of(f), lyr.attributeDisplayName(i)) for i, f in enumerate(lyr.fields())]
        name = lyr.name()
        spatial = lyr.isSpatial()
        lyr = None
        changed = lid != self.spec.target
        self.spec.target = lid
        if changed:
            self.spec.data.items = []
            self.spec.expression = ""
            self.spec.only_selected = False
            self.spec.reference = self._last_ref.get(lid) or self._default_reference(lid)
            self._ids, self._fresh = None, False
        if not spatial:
            self.spec.location = False
        self.data_tab.set_locked(False)
        self.data_tab.set_target(lid, name, fields)
        if self._tab == "data":
            self.data_tab.ensure_one()
        self._push()

    def _default_reference(self, lid):
        refs = [k for k, _n, g in self._layers if g and k != lid]
        return refs[0] if refs else (lid if self._has_geometry(lid) else "")

    def _target_chosen(self, lid):
        if lid != self.spec.target:
            self._set_target(lid)
            self._summary()
            self._recount_later()

    def _reference_chosen(self, lid):
        self.spec.reference = lid
        self._last_ref[self.spec.target] = lid
        self.spec.location = True
        self.spec.only_selected = False
        self._push()
        self._changed()

    def _relation_chosen(self, key):
        self.spec.relation = key
        self.spec.location = True
        self._push()
        self._changed()

    def _distance_changed(self, metres):
        self.spec.distance = metres
        if self.spec.relation == "near":
            self._changed()

    def _only_selected(self, on):
        self.spec.only_selected = on
        self._changed()

    def _in_view(self, on):
        self.spec.in_view = on
        self._changed()

    # ==== the state of the tabs ==================================================================================
    def _push(self):
        """Tell the Location tab what the spec says, and refresh the header."""
        sp = self.spec
        geo = [(k, n) for k, n, g in self._layers if g]
        ref_selected, ref_name = 0, self._name_of(sp.reference)
        tl = safe.layer(sp.target)
        total = row_count.shown(tl) if tl is not None else 0
        sel = tl.selectedFeatureCount() if tl is not None else 0
        tl = None
        rl = safe.layer(sp.reference)
        if rl is not None:
            ref_selected = rl.selectedFeatureCount()
        rl = None
        no_geo = "" if self._has_geometry(sp.target) else tr("This table has no shapes, so it can only be selected by data.")
        self.location_tab.apply({
            "targets": geo, "refs": geo, "target": sp.target, "reference": sp.reference,
            "relation": sp.relation if sp.location else "", "distance": sp.distance, "only_selected": sp.only_selected,
            "ref_selected": ref_selected, "ref_name": ref_name, "in_view": sp.in_view, "no_geometry": no_geo,
            "target_count": total if sp.target else None})
        self.data_tab.set_layers([(k, n) for k, n, _g in self._layers], sp.target)
        self.set_header(title=tr("Select"), subtitle="" if not sp.target else self._name_of(sp.target) if total is None
                        else f"{self._name_of(sp.target)} · {tr('{n} features').format(n=fmt.count(total))}")
        self.after.set_selection(sel)
        self.after.layer_default = self._name_of(sp.target)
        self._refresh_saved()

    def _data_changed(self):
        if not self.data_tab.locked():
            self.spec.expression = ""
        self._changed()

    def _how_changed(self, key):
        self.spec.behavior = key

    def _show_map_toggled(self, on):
        if on:
            self._recount_later()
        else:
            self.preview.clear()

    def _changed(self):
        """Something the user chose changed: refresh the summary and count again."""
        self._fresh = False
        self.banner.hide()
        self._summary()
        self._select_state()        # the reason under the button must not wait for the count
        self._recount_later()

    # ---- what the tabs say, as text --------------------------------------------------------------------------
    def _data_expression(self):
        if self.spec.expression:
            return self.spec.expression
        return conditions.to_expression(self.data_tab.group(), self._kinds.get)

    def _location_active(self):
        sp = self.spec
        return sp.location and bool(sp.reference) and self._has_geometry(sp.target)

    def _summary(self):
        """Chips, hint and the expression text under the tabs."""
        for chip in self.chips.findChildren(Chip):
            self.chips_flow.removeWidget(chip)
            chip.hide()
            chip.deleteLater()
        self._chip_data = self._chip_loc = None
        group = self.data_tab.group()
        n = group.count()
        expr = self._data_expression()
        if self.spec.expression:
            desc = tr("A custom expression")
        elif n == 1:
            desc = tr("One condition")
        else:
            desc = tr("{n} conditions").format(n=fmt.count(n))
        if expr:
            self._chip_data = fit_chip(Chip(f"{tr('Data')}: {desc}", removable=True))
            self._chip_data.clicked.connect(self._chip_data_clicked)
            self._chip_data.removed.connect(self._chip_data_removed)
            self.chips_flow.addWidget(self._chip_data)
        if self._location_active():
            self._chip_loc = fit_chip(Chip(f"{tr('Location')}: {short(self._name_of(self.spec.reference), 30)}", removable=True))
            self._chip_loc.clicked.connect(self._chip_loc_clicked)
            self._chip_loc.removed.connect(self._chip_loc_removed)
            self.chips_flow.addWidget(self._chip_loc)
        self.chips.setVisible(bool(self.chips_flow.count()))
        err = ""
        if expr:
            e = QgsExpression(expr)
            err = e.parserErrorString() if e.hasParserError() else ""
        self.after.set_expression(expr, err)

    def _chip_data_clicked(self, _checked=False):
        self._show_tab("data")

    def _chip_loc_clicked(self, _checked=False):
        self._show_tab("location")

    def _chip_data_removed(self):
        self.spec.expression = ""
        self.data_tab.set_locked(False)
        self.data_tab.clear()

    def _chip_loc_removed(self):
        self.spec.location = False
        self._push()
        self._changed()

    # ==== advanced text ==========================================================================================
    def _expression_edited(self, text):
        text = text.strip()
        tree = conditions.to_expression(self.data_tab.group(), self._kinds.get) if not self.spec.expression else ""
        if not text:
            self.spec.expression = ""
            self.data_tab.set_locked(False)
        elif text == tree:
            return
        else:
            e = QgsExpression(text)
            if e.hasParserError():
                self.after.set_expression(text, e.parserErrorString())
                return
            group = conditions.parse(text, self._kinds.get)
            if group is not None:
                self.spec.expression = ""
                self.data_tab.set_locked(False)
                self.data_tab.set_group(group)
            else:
                self.spec.expression = text
                self.data_tab.set_locked(True)
        self._changed()

    def _released(self):
        self.spec.expression = ""
        self.data_tab.set_locked(False)
        self._changed()

    # ==== counting ===============================================================================================
    def _recount_later(self):
        self.later.call("_recount")

    def _recount(self):
        if self._closed or not self.spec.target:
            return
        sp = self.spec
        lyr = safe.layer(sp.target)
        if lyr is None:
            self._refresh_layers()
            return
        total = row_count.shown(lyr)
        expr = self._data_expression()
        loc = self._location_active()
        view = self._view_for(lyr) if self.show_map.isChecked() and self.isVisible() else None
        snap = sources.snapshot(lyr)
        context = engine.expression_context(lyr) if expr else None
        lyr = None
        self._counted_ref = None
        if not expr and not loc:
            self._jobs.cancel()
            if total is None:       # only reading says it: in a task
                self.preview.clear()
                self._ids, self._fresh = None, False
                self._watch([sp.target])
                self.count.set_counting()
                self._jobs.submit(_count_rows, {"snap": snap}, (sp.target,))
                self._select_state()
                return
            self.preview.clear()
            self._ids, self._fresh = None, False
            self.count.set_result(total, total)
            self._select_state()
            return
        if expr:
            e = QgsExpression(expr)
            if e.hasParserError():
                return self._fail(tr("The count could not be completed: {e}").format(e=e.parserErrorString()))
            unknown = [c for c in e.referencedColumns() if c not in self._kinds and c != "*"]
            if unknown:
                return self._fail(tr("The count could not be completed: {e}").format(e=", ".join(unknown)))
        args = {"snap": snap, "expression": expr, "loc": None, "view": view, "context": context}
        self._watch([sp.target, sp.reference] if loc else [sp.target])
        ids = [sp.target]
        if loc:
            rl = safe.layer(sp.reference)
            if rl is None:
                return self._fail(tr("The layer is no longer in the map"))
            args["loc"] = {"relation": sp.relation, "distance": sp.distance}
            args["ref"] = sources.snapshot(rl)
            if sp.only_selected:
                self._counted_ref = set(rl.selectedFeatureIds())
                if self._counted_ref:
                    args["ref_ids"] = list(self._counted_ref)
            if sp.in_view:
                args["ref_view"] = self._extent_in(rl)
            ids.append(sp.reference)
            rl = None
        self.banner.hide()
        self.count.set_counting()
        self._fresh = False
        self._select_state()
        self._jobs.submit(engine.select_work, args, tuple(ids))

    def _extent_in(self, layer):
        """The map's visible extent in the CRS of ``layer`` as (x0, y0, x1, y1)."""
        canvas = self._canvas
        ctx = QgsProject.instance().transformContext()
        ct = QgsCoordinateTransform(canvas.mapSettings().destinationCrs(), layer.crs(), ctx)
        try:
            r = ct.transformBoundingBox(canvas.extent())
        except Exception:  # noqa: BLE001 - a transform that fails gives no view limit
            return None
        return (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum())

    def _view_for(self, layer):
        if not layer.isSpatial():
            return None
        box = self._extent_in(layer)
        if box is None:
            return None
        ms = self._canvas.mapSettings()
        return {"rect": box, "map_crs_wkt": ms.destinationCrs().toWkt(), "mupp": self._canvas.mapUnitsPerPixel()}

    def _on_counted(self, _gen, result):
        if self._closed or not isinstance(result, dict):
            return
        if "rows" in result:
            if result["rows"] >= 0:
                self._last = (result["rows"], result["rows"])
                self.count.set_result(*self._last)
            self._select_state()
            return
        n, total = result["n"], result["total"]
        if total < n:
            total = n
        self._last = (n, total)
        self._ids, self._fresh = result["ids"], True
        self.count.set_result(n, total, result["partial"])
        self.banner.hide()
        geoms = []
        if self.show_map.isChecked() and n <= engine.BIG:
            for wkb in result["geoms"]:
                g = QgsGeometry()
                g.fromWkb(wkb)
                geoms.append(g)
        if geoms:
            self.preview.show(geoms, "preview", self.spec.target)
        else:
            self.preview.clear()
        if len(geoms) >= engine.PREVIEW_MAX or n > engine.BIG:
            self._say("info", tr("The map shows the first {k} matching features in view").format(
                k=fmt.count(engine.PREVIEW_MAX)))
        self._select_state()

    def _on_failed(self, _gen, text):
        if self._closed:
            return
        if "ref_too_large" in text:
            msg = tr("The reference layer is too large. Select part of it first.")
        elif "no_reference" in text:
            msg = tr("Choose a reference layer.")
        elif text == tr("The layer is no longer in the map"):
            msg = text
        else:
            msg = tr("The count could not be completed: {e}").format(e=text.split(": ", 1)[-1])
        self._fail(msg)

    def _fail(self, msg):
        self._ids, self._fresh = None, False
        self.preview.clear()
        n, total = self._last
        self.count.set_result(n, total)
        self.count.set_dim(True)
        self._say("danger", msg)
        self._select_state()

    def _say(self, kind, text):
        self.banner.set_kind(kind)
        self.banner.set_text(text)
        self.banner.show()

    def _cancel_count(self):
        self._jobs.cancel()
        n, total = self._last
        self.count.set_result(n, total)
        self.count.set_dim(True)
        self._fresh = False
        self._select_state()

    def _on_extent(self):
        """The map moved: the picture of the matches is for the old view. A quick count refreshes it."""
        if self._closed:
            return
        if self.spec.in_view and self._location_active():
            self._outdated(700)             # the matches themselves depend on the view
            return
        if not self.show_map.isChecked() or not self.isVisible() or self._ids is None:
            return
        self.later.call("_recount", delay_ms=700)

    def _outdated(self, delay_ms=150):
        """What the count was made from changed: it must not be applied, and it is made again."""
        if self._fresh:
            self._fresh = False
            self._select_state()
        if self.isVisible():
            self.later.call("_recount", delay_ms=delay_ms)

    def _ref_selection_changed(self):
        """True when "only the selected features" is on and they are no longer the counted ones."""
        sp = self.spec
        if not sp.only_selected or not self._location_active() or self._counted_ref is None:
            return False
        rl = safe.layer(sp.reference)
        return rl is not None and set(rl.selectedFeatureIds()) != self._counted_ref

    def _watch(self, lids):
        """Follow the edits of the layers the count reads."""
        want = {lid for lid in lids if lid}
        for lid in [k for k in self._watched if k not in want]:
            self._unwatch(lid)
        for lid in want - set(self._watched):
            lyr = safe.layer(lid)
            if lyr is None:
                continue
            for name in ("layerModified", "dataChanged", "afterCommitChanges", "afterRollBack"):
                getattr(lyr, name).connect(self._on_edited)
            self._watched[lid] = True

    def _unwatch(self, lid):
        del self._watched[lid]
        lyr = safe.layer(lid)
        if lyr is None:
            return
        for name in ("layerModified", "dataChanged", "afterCommitChanges", "afterRollBack"):
            try:
                getattr(lyr, name).disconnect(self._on_edited)
            except (TypeError, RuntimeError):
                pass

    def _on_edited(self, *_args):
        if not self._closed:
            self._outdated()

    def _on_visible(self, visible):
        if self._closed:
            return
        if visible:
            self._refresh_layers()
            self._recount_later()
        else:
            self.preview.clear()
            self._jobs.cancel()

    # ==== selecting ==============================================================================================
    def _select_state(self):
        reason = self._blocked_reason()
        if reason:
            pass
        elif not self._data_expression() and not self._location_active():
            reason = tr("Nothing is chosen yet. Add a condition or choose how the layers relate.")
        elif self._jobs.busy():
            reason = tr("Counting…")
        elif not self._fresh or self._ids is None:
            reason = tr("The count is not ready.")
        elif len(self._ids) == 0:
            reason = tr("No feature matches.")
        self.select_btn.setEnabled(not reason)
        self.select_btn.setToolTip(reason)
        self.why.setText(reason)
        self.why.setVisible(bool(reason))

    def _apply(self, _checked=False):
        if not self._fresh or self._ids is None or len(self._ids) == 0 or self._blocked_reason():
            return
        if self._ref_selection_changed():
            return self._outdated(0)
        lyr = safe.layer(self.spec.target)
        if lyr is None:
            return self._fail(tr("The layer is no longer in the map"))
        lyr.selectByIds([int(i) for i in self._ids], BEHAVIOR[self.how.current()])
        selection_sets.note(lyr)
        n = lyr.selectedFeatureCount()
        lyr = None
        self.preview.clear()
        self._say("success", tr("{n} features selected.").format(n=fmt.count(n)))
        self.after.set_selection(n)

    def _on_selection(self, _layer=None):
        if not self._closed and self._ref_selection_changed():
            self._outdated()
        self.later.call("_after_state", delay_ms=60)

    def _after_state(self):
        if self._closed or not self.spec.target:
            return
        lyr = safe.layer(self.spec.target)
        n = lyr.selectedFeatureCount() if lyr is not None else 0
        lyr = None
        self.after.set_selection(n)
        if self._tab == "location":
            self._push()

    def _zoom(self):
        after.zoom_to(self._canvas, self.spec.target)

    def _table(self):
        after.open_table(self.plugin.iface, self.spec.target)

    def _save_layer(self, name):
        try:
            made = after.save_selected(self.plugin, self.spec.target, name)
        except Exception as e:  # noqa: BLE001 - the reason goes to the person
            return self._say("danger", tr("The layer could not be saved: {e}").format(e=str(e)))
        if made:
            self._say("success", tr("Layer saved: {name}").format(name=made))

    # ==== saved conditions =======================================================================================
    def _refresh_saved(self):
        lyr = safe.layer(self.spec.target)
        names = [s["name"] for s in selection_sets.sets(lyr) if s.get("spec") or s.get("expression")] if lyr is not None else []
        lyr = None
        self.after.set_saved(names)

    def _save_conditions(self, name):
        sp = self.spec
        expr = self._data_expression()
        if not expr and not self._location_active():
            return self._say("info", tr("Add a condition first."))
        lyr = safe.layer(sp.target)
        if lyr is None:
            return
        snap = Spec.from_dict(sp.to_dict())
        snap.data = self.data_tab.group()
        data = snap.to_dict()
        data["reference_name"] = self._name_of(sp.reference)    # the layer added again has a new id
        selection_sets.save_set(lyr, name, expression=expr or None, spec=data)
        lyr = None
        self._refresh_saved()
        self._say("success", tr("Selection saved: {s}").format(s=name))

    def _load_saved(self, name):
        lyr = safe.layer(self.spec.target)
        entry = next((s for s in selection_sets.sets(lyr) if s["name"] == name), None) if lyr is not None else None
        lyr = None
        if entry is None:
            return
        if entry.get("spec"):
            self.load_spec(entry["spec"])
        elif entry.get("expression"):
            self.load_spec({"target": self.spec.target, "expression": entry["expression"]})

    def load_spec(self, d):
        """Put a saved spec back in the tabs (the layers it names must still exist)."""
        sp = Spec.from_dict(d)
        if not self._has_layer(sp.target):
            return self._say("danger", tr("The layer is no longer in the map"))
        if sp.target != self.spec.target:
            self._set_target(sp.target)
        missing, reference = [], sp.reference
        if reference and not self._has_layer(reference):
            name = str(d.get("reference_name") or "")
            same = [k for k, n, g in self._layers if g and n == name and k != sp.target]
            reference = same[0] if name and len(same) == 1 else ""
            if not reference and sp.location:
                missing.append(name or tr("the reference layer"))
        if reference:
            self.spec.reference = reference
        self.spec.location = sp.location and self._has_geometry(sp.target)
        self.spec.relation, self.spec.distance = sp.relation, sp.distance
        self.spec.only_selected, self.spec.in_view = sp.only_selected, sp.in_view
        group = sp.data
        if sp.expression:
            parsed = conditions.parse(sp.expression, self._kinds.get)
            group = parsed if parsed is not None else None
        if group is not None:
            self.spec.expression = ""
            self.data_tab.set_locked(False)
            self.data_tab.set_group(group)
        else:
            self.spec.expression = sp.expression
            self.data_tab.set_locked(True)
        self._push()
        self._changed()
        self._check_restored(sp, missing)

    def _check_restored(self, sp, missing):
        """Part of what was saved cannot be applied: selecting waits until the person changes the conditions."""
        lyr = safe.layer(sp.target)
        known = set(lyr.fields().names()) if lyr is not None else set()
        lyr = None
        used = QgsExpression(sp.expression).referencedColumns() if sp.expression else _fields_of(sp.data)
        missing = missing + sorted(f for f in used if f and f not in known and not f.startswith("#"))
        self._blocked = None
        if missing:
            why = tr("This saved selection names what is no longer there: {what}. Change the conditions before "
                     "selecting.").format(what=", ".join(missing))
            self._blocked = why, self._signature()
            self._say("danger", why)
        self._select_state()

    def _signature(self):
        sp = self.spec
        return json.dumps([sp.target, self.data_tab.group().to_dict(), sp.location, sp.relation, sp.reference],
                          default=str)

    def _blocked_reason(self):
        if self._blocked and self._blocked[1] == self._signature():
            return self._blocked[0]
        return ""

    def _has_layer(self, lid):
        return any(k == lid for k, _n, _g in self._layers)

    def _delete_saved(self, name):
        lyr = safe.layer(self.spec.target)
        if lyr is not None:
            selection_sets.delete_set(lyr, name)
        lyr = None
        self._refresh_saved()

    # ==== the rest ===============================================================================================
    def _add_data(self):
        try:
            from ..commands import CATALOG

            CATALOG["add_data"].run(self.plugin)
        except Exception:  # noqa: BLE001 - the button does nothing when the command is not there
            pass

    def refresh_theme(self):
        super().refresh_theme()
        if not self._closed and safe.alive(getattr(self, "data_tab", None)):
            self.data_tab.recolor()

    def current_spec(self):
        """The spec of what the tabs say now (for tests and for saving)."""
        sp = Spec.from_dict(self.spec.to_dict())
        sp.data = self.data_tab.group()
        sp.behavior = self.how.current()
        return sp

    def shutdown(self):
        if self._closed:
            return
        for lid in list(self._watched):
            self._unwatch(lid)
        self._jobs.teardown()
        self.preview.teardown()
        self.data_tab.teardown()
        self.after.teardown()
        super().shutdown()
