"""The Style panel: cards that show what a style looks like, the colours, the classes, quick sliders, undo.

It holds the id of one layer (never the layer), reads what it needs when it needs it, and gives every change to the
renderer through one throttled step (80 ms), after one undo snapshot."""
import time
from collections import OrderedDict

from qgis.core import QgsProject
from qgis.gui import QgsColorDialog
from qgis.PyQt.QtCore import QDateTime, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QKeySequence, QShortcut
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .. import row_count
from ..i18n import tr
from ..ui_kit import fmt, safe, sources, stats
from ..ui_kit import tokens as tk
from ..ui_kit.banner import Banner
from ..ui_kit.cards import CardGrid
from ..ui_kit.chips import Chip
from ..ui_kit.dock import GAP, KitDock
from ..ui_kit.flow import FlowLayout
from ..ui_kit.jobs import JobRunner
from ..ui_kit.section import Section
from ..ui_kit.sentence import Slot
from ..ui_kit.states import Spinner, StateStack
from . import apply, cards, categories, classes, copy, guard, raster, sets, sliders, suggest, undo

THROTTLE_MS = 80
CACHE = 40
NUMBER_SECONDS = 120       # the number cards read the whole layer; a newer choice cancels the reading
PROP_SET = "biruni/style/set"
KIND_WORD = {"point": "Points", "line": "Lines", "polygon": "Polygons"}
FIELD_CARDS = ("type", "color", "size")


def _signature(layer):
    """What makes cached values stale: another source, another number of features, another filter."""
    return (layer.source(), layer.featureCount(), layer.subsetString() if hasattr(layer, "subsetString") else "")


class StyleDock(KitDock):
    advanced = pyqtSignal()
    layer_changed = pyqtSignal(str)

    def __init__(self, plugin):
        super().__init__(plugin, "BiruniStyle", tr("Style"), glyph="palette")
        self._lid = ""
        self._kind = ""
        self._card = ""
        self._field = ""
        self._cards_kind = None
        self._fields = []
        self._look = apply.Look()
        self._undo = undo.UndoStore()
        self._cache = OrderedDict()
        self._watched = set()         # layers whose edits empty the cache
        self._edits = 0
        self._profile = {}
        self._counts = {}
        self._pending = None          # (card, field, generation) while a values job runs
        self._want = set()
        self._last_apply = 0.0
        self._replace_ok = set()
        self._dirty = True
        self._locked = False
        self._distinct = 0
        self._found = []
        self._color_row = -1
        self.applied = 0              # how many times the renderer was written (tests read it)
        self.last_error = ""

        self._values_jobs = JobRunner(self, debounce_ms=30)
        self._profile_jobs = JobRunner(self, debounce_ms=60)
        self._tick = QTimer(self)
        self._tick.setSingleShot(True)
        self._conns.connect(self._tick.timeout, self._on_tick)
        self._conns.connect(self._values_jobs.done, self._values_done)
        self._conns.connect(self._values_jobs.failed, self._values_failed)
        self._conns.connect(self._profile_jobs.done, self._profile_done)
        self._conns.connect(QgsProject.instance().layersWillBeRemoved, self._layers_removing)
        self._conns.connect(QgsProject.instance().layersAdded, self._layers_changed)
        self._conns.connect(QgsProject.instance().layersRemoved, self._layers_changed)
        iface_signal = getattr(plugin.iface, "currentLayerChanged", None)
        if iface_signal is not None:
            self._conns.connect(iface_signal, self._on_current_layer)
        self._build()
        self._undo_key = QShortcut(QKeySequence.StandardKey.Undo, self.root)
        self._undo_key.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._conns.connect(self._undo_key.activated, self._on_undo)
        self.refresh_theme()

    # ---- building the widgets ---------------------------------------------------------------------------
    def _build(self):
        self.content = QWidget()
        lay = QVBoxLayout(self.content)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(GAP)
        self.add(self.content)
        self.stack = StateStack()       # the pages for "no layer" and "another kind of layer"; the cards stay out of it
        self.add(self.stack, 1)

        self.lock_banner = Banner("info", tr("This layer has a detailed style. Choosing a card replaces it; a copy is "
                                             "kept so you can return to it."))
        self.lock_row = QWidget()
        row = QHBoxLayout(self.lock_row)
        row.setContentsMargins(0, 0, 0, 0)
        self.replace_btn = QPushButton(tr("Replace"))
        self.replace_btn.setObjectName("Primary")
        self.keep_btn = QPushButton(tr("Keep it"))
        self.keep_btn.setObjectName("Secondary")
        row.addWidget(self.replace_btn)
        row.addWidget(self.keep_btn)
        row.addStretch(1)
        self._conns.connect(self.replace_btn.clicked, self._on_replace)
        self._conns.connect(self.keep_btn.clicked, self._on_keep)
        self.note = Banner("warning", "")
        self.many = Banner("warning", "")
        self.many_chip = Chip(tr("By number: colour"))
        self._conns.connect(self.many_chip.clicked, self._on_many_chip)
        for w in (self.lock_banner, self.lock_row, self.note, self.many, self.many_chip):
            lay.addWidget(w)
            w.hide()

        self.parts = QWidget()
        pl = QVBoxLayout(self.parts)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(GAP)
        lay.addWidget(self.parts)

        self.sugg_section = Section(tr("Suggested for this layer"))
        self.sugg_holder = QWidget()
        self.sugg_flow = FlowLayout(self.sugg_holder, hspacing=6, vspacing=6)
        self.sugg_flow.setContentsMargins(0, 0, 0, 0)
        self.wait = QWidget()
        wl = QHBoxLayout(self.wait)
        wl.setContentsMargins(0, 0, 0, 0)
        self.spinner = Spinner(18)
        self.wait_text = QLabel(tr("Reading the values…"))
        self.wait_text.setObjectName("Hint")
        wl.addWidget(self.spinner)
        wl.addWidget(self.wait_text, 1)
        for w in (self.sugg_section, self.sugg_holder, self.wait):
            pl.addWidget(w)
        self.cards = CardGrid()
        self._conns.connect(self.cards.chosen, self._on_card)
        pl.addWidget(self.cards)

        self.field_row = QWidget()
        fl = QHBoxLayout(self.field_row)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(GAP)
        fl.addWidget(QLabel(tr("Field")))
        self.field_slot = Slot("")
        self._conns.connect(self.field_slot.chosen, self._on_field)
        fl.addWidget(self.field_slot)
        fl.addStretch(1)
        pl.addWidget(self.field_row)

        self.sets_section = Section(tr("Colours"))
        self.sets = cards.SetPicker()
        self._conns.connect(self.sets.chosen, self._on_set)
        pl.addWidget(self.sets_section)
        pl.addWidget(self.sets)

        self.cat_hint = QLabel(tr("Drag to reorder"))
        self.cat_hint.setObjectName("Hint")
        self.cat_view = categories.CategoryView()
        model = self.cat_view.model_()
        self._conns.connect(model.label_edited, self._on_row_label)
        self._conns.connect(model.shown_changed, self._on_row_shown)
        self._conns.connect(model.moved, self._on_row_moved)
        self._conns.connect(self.cat_view.color_requested, self._on_row_color)
        pl.addWidget(self.cat_hint)
        pl.addWidget(self.cat_view)

        self.quick = QWidget()
        ql = QVBoxLayout(self.quick)
        ql.setContentsMargins(0, 0, 0, 0)
        ql.setSpacing(4)
        self.colors_row = QWidget()
        cl = QHBoxLayout(self.colors_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(GAP)
        self.fill_label = QLabel(tr("Colour"))
        self.fill_swatch = sliders.ColorSwatch()
        self.edge_label = QLabel(tr("Outline"))
        self.edge_swatch = sliders.ColorSwatch()
        for w in (self.fill_label, self.fill_swatch):
            cl.addWidget(w)
        cl.addStretch(1)
        for w in (self.edge_label, self.edge_swatch):
            cl.addWidget(w)
        self._conns.connect(self.fill_swatch.picked, self._on_fill)
        self._conns.connect(self.fill_swatch.more, self._on_fill_more)
        self._conns.connect(self.edge_swatch.picked, self._on_edge_color)
        self._conns.connect(self.edge_swatch.more, self._on_edge_more)
        self._conns.connect(self.edge_swatch.automatic, self._on_edge_auto)
        ql.addWidget(self.colors_row)
        self.s_transp = sliders.SliderRow(tr("Transparency"), 0, 100, "%")
        self.s_size = sliders.SliderRow(tr("Size"), 4, 300, "mm", 0.1, 1)
        self.s_width = sliders.SliderRow(tr("Width"), 1, 100, "mm", 0.1, 1)
        self.s_edge = sliders.SliderRow(tr("Outline width"), 0, 40, "mm", 0.05, 2)
        self.s_bright = sliders.SliderRow(tr("Brightness"), -100, 100, "")
        self.s_contrast = sliders.SliderRow(tr("Contrast"), -100, 100, "")
        for row, slot in ((self.s_transp, self._on_transp), (self.s_size, self._on_size), (self.s_width, self._on_width),
                          (self.s_edge, self._on_edge), (self.s_bright, self._on_bright),
                          (self.s_contrast, self._on_contrast)):
            ql.addWidget(row)
            self._conns.connect(row.began, self._on_group_begin)
            self._conns.connect(row.edited, slot)
        pl.addWidget(self.quick)

        self.labels_row = QWidget()
        ll = QHBoxLayout(self.labels_row)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(GAP)
        ll.addWidget(QLabel(tr("Labels")))
        self.label_slot = Slot("")
        self._conns.connect(self.label_slot.chosen, self._on_label_field)
        ll.addWidget(self.label_slot)
        ll.addStretch(1)
        pl.addWidget(self.labels_row)
        pl.addStretch(1)

        foot = QWidget()
        fl2 = FlowLayout(foot, hspacing=6, vspacing=6)
        fl2.setContentsMargins(0, 0, 0, 0)
        self.advanced_btn = QPushButton(tr("Advanced options"))
        self.advanced_btn.setObjectName("Secondary")
        self.copy_slot = Slot(tr("Copy to another layer…"))
        self.undo_btn = QPushButton(tr("Undo"))
        self.undo_btn.setObjectName("Secondary")
        for w in (self.advanced_btn, self.copy_slot, self.undo_btn):
            fl2.addWidget(w)
        self._conns.connect(self.advanced_btn.clicked, self._on_advanced)
        self._conns.connect(self.copy_slot.chosen, self._on_copy)
        self._conns.connect(self.undo_btn.clicked, self._on_undo)
        self.add_footer(foot)
        self._conns.connect(self.stack.act, self._on_advanced)
        self._row_pal = sliders.PalettePopup(self)
        self._conns.connect(self._row_pal.picked, self._on_row_picked)
        self._conns.connect(self._row_pal.more, self._on_row_more)
        self.show_empty()

    # ---- the layer ---------------------------------------------------------------------------------------
    def layer_id(self):
        return self._lid

    def _layer(self):
        return safe.layer(self._lid)

    def set_layer(self, lid, force=False):
        """Show this layer. The work waits until the panel is on screen."""
        lid = lid or ""
        if lid == self._lid and not force and not self._dirty:
            return
        if lid != self._lid:
            self._cancel_jobs()
            self._counts = {}
            self._profile = {}
        self._lid = lid
        self._dirty = True
        if self.isVisible() or force:
            self.later.call("_load")

    def _on_current_layer(self, layer):
        self.set_layer(layer.id() if layer is not None else "")

    def reload_soon(self):
        self._dirty = True
        if self.isVisible():
            self.later.call("_load")

    def showEvent(self, event):
        super().showEvent(event)
        if self._dirty:
            self.later.call("_load")

    def hideEvent(self, event):
        super().hideEvent(event)
        self._cancel_jobs()

    def _layers_removing(self, ids):
        for lid in ids:
            self._undo.forget(lid)
            self._replace_ok.discard(lid)
        if self._lid in ids:
            self._cancel_jobs()
            self._lid = ""
            self._dirty = True
            self.later.call("_load")

    def _layers_changed(self, _layers):
        self.later.call("_fill_copy", delay_ms=150)

    def _cancel_jobs(self):
        self._values_jobs.cancel()
        self._profile_jobs.cancel()
        self._pending = None
        self.spinner.stop()

    # ---- loading a layer into the widgets ------------------------------------------------------------------
    def show_empty(self):
        self.header_set(tr("Style"), "")
        self._page(False)
        self.stack.show_empty("palette", tr("Choose a layer in the Layers panel"))
        self._enable_footer(False)

    def _show_other(self, layer):
        self.header_set(layer.name(), "")
        self._page(False)
        self.stack.show_empty("palette", tr("This kind of layer is styled in the advanced options"), "",
                              tr("Advanced options"))
        self._enable_footer(False)
        self.advanced_btn.setEnabled(True)

    def _page(self, content):
        """Either the controls or a page that says why there are none."""
        self.content.setVisible(content)
        self.stack.setVisible(not content)
        self.stack.setMinimumHeight(0 if content else 260)

    def _enable_footer(self, on):
        for w in (self.advanced_btn, self.copy_slot, self.undo_btn):
            w.setEnabled(on)

    def header_set(self, title, subtitle):
        self.set_header("palette", title, subtitle)

    def _subtitle(self, layer, kind):
        if kind == "raster":
            return tr("Raster") + " · " + tr("Bands: {n}").format(n=fmt.count(layer.bandCount()))
        word = {"point": tr("Points"), "line": tr("Lines"), "polygon": tr("Polygons")}[kind]
        n = row_count.shown(layer)
        return word if n is None else word + " · " + tr("{n} features").format(n=fmt.count(n))

    def _load(self):
        if self._closed:
            return
        self._dirty = False
        self._cancel_jobs()
        self._clear_notes()
        layer = self._layer()
        if layer is None:
            self._kind = ""
            self.show_empty()
            return
        kind = apply.kind_of(layer)
        if kind == "other":
            self._kind = kind
            self._show_other(layer)
            return
        self._kind = kind
        self._page(True)
        self._enable_footer(True)
        self.header_set(layer.name(), self._subtitle(layer, kind))
        verdict = guard.inspect_layer(layer)
        self._locked = not verdict.simple and self._lid not in self._replace_ok
        if kind == "raster":
            self._load_raster(layer)
        else:
            self._load_vector(layer)
        self._show_lock()
        self._sync_undo()
        self._fill_copy()
        self.layer_changed.emit(self._lid)

    def _watch(self, layer):
        """Counted values go stale when the features are edited, not only when their number changes."""
        if layer.id() in self._watched:
            return
        self._watched.add(layer.id())
        for signal in (layer.attributeValueChanged, layer.committedAttributeValuesChanges, layer.dataChanged):
            self._conns.connect(signal, self._values_stale)

    def _values_stale(self, *_args):
        self._edits += 1          # part of every cache key, so a job that is running now cannot put old values back
        self._cache.clear()

    def _load_vector(self, layer):
        self._watch(layer)
        self._fields = [(f.name(), sources.kind_of(f), layer.attributeDisplayName(i))
                        for i, f in enumerate(layer.fields())]
        key = layer.customProperty(PROP_SET) or sets.SAFE
        self._look = apply.read_look(layer, apply.Look(set_key=key if key in sets.KEYS else sets.SAFE))
        d = apply.describe(layer)
        self._card, self._field = d["card"], d["field"]
        if self._cards_kind != self._kind:
            self.cards.set_cards(cards.vector_cards(self._kind))
            self._cards_kind = self._kind
        self.cards.set_current(self._card)
        self._sync_all(layer)
        sig = (self._lid, _signature(layer), self._edits)
        got = self._cache.get(("profile",) + sig)
        if got is not None:
            self._profile = got
            self._show_suggestions()
        else:
            self._profile = {}
            self._clear_suggestions()
            self._show_wait(True)
            snap = sources.snapshot(layer)
            self._profile_jobs.submit(stats.field_profile, {"snap": snap, "max_features": 20000}, (self._lid,))
        if self._card == "type" and self._field:
            self._want_counts(layer)

    def _load_raster(self, layer):
        self._field = ""
        self._look = apply.Look(set_key=layer.customProperty(PROP_SET) or sets.SAFE)
        self._card = raster.mode_of(layer)
        self._cards_kind = None
        self.cards.set_cards(cards.raster_cards(layer))
        self.cards.set_current(self._card)
        self._clear_suggestions()
        self._show_wait(False)
        self._sync_all(layer)

    def _sync_all(self, layer):
        """The state of every control from the layer and ``self._card``."""
        kind, card = self._kind, self._card
        is_raster = kind == "raster"
        vector = not is_raster
        self.field_row.setVisible(vector and card in FIELD_CARDS)
        self._fill_field_slot()
        set_kind = {"type": "type", "color": "number", "heat": "heat"}.get(card)
        if is_raster and card == "color":
            set_kind = "number"
        self.sets_section.setVisible(bool(set_kind))
        self.sets.setVisible(bool(set_kind))
        if set_kind:
            self.sets.set_kind(set_kind)
        self.sets.set_current(self._look.set_key)
        show_cats = vector and card == "type"
        self.cat_hint.setVisible(show_cats)
        self.cat_view.setVisible(show_cats)
        self._fill_rows(layer)
        single_like = vector and card in ("single", "cluster")
        both_ok = vector and card != "heat"
        self.colors_row.setVisible(both_ok and (kind != "line" or card in ("single", "cluster")))
        self.fill_label.setVisible(single_like)
        self.fill_swatch.setVisible(single_like)
        self.edge_label.setVisible(both_ok and kind in ("polygon", "point"))
        self.edge_swatch.setVisible(both_ok and kind in ("polygon", "point"))
        self.s_transp.setVisible(True)
        self.s_size.setVisible(vector and kind == "point" and card != "heat")
        self.s_width.setVisible(vector and kind == "line")
        self.s_edge.setVisible(vector and kind == "polygon")
        self.s_bright.setVisible(is_raster)
        self.s_contrast.setVisible(is_raster)
        self.labels_row.setVisible(vector)
        self.quick.setVisible(True)
        if vector:
            self.s_transp.set_value(round((1.0 - layer.opacity()) * 100))
            self.s_size.set_value(round(self._look.size / 0.1))
            self.s_width.set_value(round(self._look.width / 0.1))
            self.s_edge.set_value(round(self._look.outline_w / 0.05))
            self.fill_swatch.set_color(self._look.color)
            own = self._look.outline or apply.chosen_outline(layer)
            self.edge_swatch.set_color(own or sets.darken(self._look.color, 0.4), auto=not own)
            palette = sets.type_colours(self._look.set_key, 8)
            self.fill_swatch.set_palette_colors(palette)
            self.edge_swatch.set_palette_colors(palette, allow_auto=True)
            self._fill_label_slot(layer)
        else:
            self.s_transp.set_value(raster.transparency(layer))
            self.s_bright.set_value(raster.brightness(layer))
            self.s_contrast.set_value(raster.contrast(layer))

    def _fill_field_slot(self):
        names = suggest.fields_for(self._card, self._fields, self._profile) if self._card in FIELD_CARDS else []
        alias = {n: a for n, _k, a in self._fields}
        items = [(n, alias.get(n) or n) for n in names]
        self.field_slot.set_items(items)
        if self._field in names:
            self.field_slot.set_current(self._field)
        else:
            self.field_slot.set_value(tr("Choose a field") if items else tr("No suitable field"), "")
        self.field_slot.setEnabled(bool(items))

    def _fill_label_slot(self, layer):
        items = [("", tr("Off"))] + [(n, a or n) for n, _k, a in self._fields]
        current = apply.label_value(layer)
        if current and current not in [n for n, _a in items]:
            items.append((current, tr("Expression")))      # made elsewhere: shown as it is, not as "Off"
        self.label_slot.set_items(items)
        self.label_slot.set_current(current)

    def _fill_rows(self, layer):
        rows = []
        for i, (value, label, color, shown, rest) in enumerate(apply.rows(layer)):
            rows.append({"value": value, "label": label, "color": color, "shown": shown, "rest": rest,
                         "count": self._counts.get(value) if not rest else self._rest_count()})
        self.cat_view.set_rows(rows)
        self._show_many()

    def _rest_count(self):
        return None

    def _fill_copy(self):
        items = copy.targets(self._lid) if self._lid else []
        self.copy_slot.set_items(items)
        self.copy_slot.set_value(tr("Copy to another layer…"))
        self.copy_slot.setEnabled(bool(items) and self._kind not in ("", "other"))
        self.copy_slot.setToolTip("" if items else tr("There is no other layer of the same kind"))

    # ---- suggestions -------------------------------------------------------------------------------------
    def _clear_suggestions(self):
        while self.sugg_flow.count():
            item = self.sugg_flow.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.sugg_section.setVisible(False)
        self.sugg_holder.setVisible(False)

    def _show_wait(self, on):
        self.wait.setVisible(on)
        if on:
            self.spinner.start()
        else:
            self.spinner.stop()

    def _profile_done(self, _gen, result):
        layer = self._layer()
        if layer is None or self._closed:
            return
        self._profile = result
        self._cache_put(("profile", self._lid, _signature(layer), self._edits), result)
        self._show_wait(False)
        self._show_suggestions()
        if self._card in FIELD_CARDS:
            self._fill_field_slot()

    def suggestions(self):
        layer = self._layer()
        if layer is None or self._kind in ("raster", "other", ""):
            return []
        n = row_count.shown(layer)
        if n is None:          # the advice only asks whether there are many: read no further than that
            n = row_count.exact(layer, limit=max(suggest.BIG_POINTS, 20000) + 1)
        return suggest.suggest(self._kind, self._profile, self._fields, n)

    def suggestion_text(self, s):
        alias = {n: a for n, _k, a in self._fields}
        name = fmt.isolate(alias.get(s.field) or s.field) if s.field else ""
        if s.card == "type":
            return tr("Colour by “{field}” ({n} types)").format(field=name, n=fmt.count(s.n))
        if s.card == "color":
            return tr("Colour by “{field}”").format(field=name)
        if s.card == "size":
            return tr("Size by “{field}”").format(field=name)
        return tr("Heat map") if s.card == "heat" else tr("Clusters")

    def _show_suggestions(self):
        self._clear_suggestions()
        found = self.suggestions()
        for i, s in enumerate(found):
            chip = Chip(self.suggestion_text(s))
            chip.setProperty("suggestion", i)
            chip.clicked.connect(self._on_suggestion)
            self.sugg_flow.addWidget(chip)
        self.sugg_section.setVisible(bool(found))
        self.sugg_holder.setVisible(bool(found))
        self._found = found

    def _on_suggestion(self, _checked=False):
        chip = self.sender()
        i = chip.property("suggestion") if chip is not None else None
        found = self._found
        if isinstance(i, int) and 0 <= i < len(found):
            s = found[i]
            self.choose(s.card, s.field)

    # ---- choosing -------------------------------------------------------------------------------------
    def _on_card(self, key):
        self.choose(key)

    def choose(self, card, field=""):
        """A card (and a field for the cards that need one). The one entry point of every card choice."""
        layer = self._layer()
        if layer is None or self._locked or self._closed:
            return False
        self._clear_notes()
        if self._pending is not None:       # an older reading must not paint over this choice when it ends
            self._values_jobs.cancel()
            self._pending = None
            self._show_wait(False)
        try:
            if self._kind == "raster":
                self._push_undo(layer)
                raster.apply(layer, card, self._look.set_key)
                self._card = card
                self._finish(layer)
                return True
            if card in FIELD_CARDS:
                field = field or self._best_field(card)
                if not field:
                    self.cards.set_current(self._card)
                    self._say("warning", tr("There is no suitable field in this layer for this style"))
                    return False
                self._card, self._field = card, field
                self._get_values(layer, card, field)
                return True
            if card not in ("single", "heat", "cluster"):
                return False
            self._push_undo(layer)
            self._card, self._field = card, ""
            if card == "single":
                self._look.color = self._look.color or apply.BASE_COLOUR
                apply.single(layer, self._look)
            elif card == "heat":
                apply.heat(layer, self._look)
            else:
                apply.cluster(layer, self._look)
            self._finish(layer)
            return True
        except (apply.ApplyError, ValueError, RuntimeError) as e:
            self._failed(layer, str(e))
            return False

    def _best_field(self, card):
        for s in self.suggestions():
            if s.card == card:
                return s.field
        names = suggest.fields_for(card, self._fields, self._profile)
        if self._field in names:
            return self._field
        if card == "type":
            ok = [n for n in names if self._profile.get(n, {}).get("distinct", 0) >= 2
                  and not self._profile.get(n, {}).get("unique")]
            names = ok or names
        return names[0] if names else ""

    def _on_field(self, name):
        if name and self._card in FIELD_CARDS and not self._locked:
            self.choose(self._card, name)

    # ---- values for the cards that read a field --------------------------------------------------------
    def _values_key(self, layer, card, field):
        return ("types" if card == "type" else "numbers", self._lid, _signature(layer), self._edits, field)

    def _get_values(self, layer, card, field, counts_only=False):
        key = self._values_key(layer, card, field)
        got = self._cache.get(key)
        if got is not None:
            self._cache.move_to_end(key)
            self._use_values(layer, card, field, got, counts_only)
            return
        self._show_wait(True)
        snap = sources.snapshot(layer)
        args = {"snap": snap, "field": field, "limit": 200}
        if card != "type":
            args["max_seconds"] = NUMBER_SECONDS      # a class range from part of the rows would hide the rest
        work = stats.distinct_counts if card == "type" else stats.number_summary
        gen = self._values_jobs.submit(work, args, (self._lid,))
        self._pending = (card, field, gen, counts_only, key)

    def _want_counts(self, layer):
        self._get_values(layer, "type", self._field, counts_only=True)

    def _values_done(self, gen, result):
        pend = self._pending
        layer = self._layer()
        if pend is None or pend[2] != gen or layer is None or self._closed:
            return
        card, field, _g, counts_only, key = pend
        self._pending = None
        self._show_wait(False)
        self._cache_put(key, result)
        self._use_values(layer, card, field, result, counts_only)

    def _values_failed(self, _gen, message):
        layer = self._layer()
        self._pending = None
        self._show_wait(False)
        if layer is not None and not self._closed:
            self._say("danger", message)
            self.cards.set_current(self._card)

    def _use_values(self, layer, card, field, data, counts_only):
        self._show_wait(False)
        if card == "type":
            self._counts = dict(data["values"])
            self._distinct = data["distinct"]
        if counts_only:
            self._fill_rows(layer)
            return
        try:
            self._push_undo(layer)
            kind = next((k for n, k, _a in self._fields if n == field), "text")
            if card == "type":
                apply.categorized(layer, field, data["values"], self._look, kind, data["nulls"], data["partial"])
            else:
                apply.graduated(layer, field, data, self._look, by=card)
        except (apply.ApplyError, ValueError, RuntimeError) as e:
            self._failed(layer, str(e))
            return
        self._card, self._field = card, field
        self._finish(layer)
        if card != "type":
            self._warn_numbers(data)

    def _warn_numbers(self, data):
        """Say what a number style could not place."""
        said = []
        if data.get("nulls"):
            said.append(tr("Features with no value in this field are not drawn: {n}").format(n=fmt.count(data["nulls"])))
        if data.get("partial"):
            said.append(tr("Not every value was read. The first and last classes also take the values beyond them."))
        if said:
            self._say("warning", "\n".join(said))

    def _cache_put(self, key, value):
        self._cache[key] = value
        self._cache.move_to_end(key)
        while len(self._cache) > CACHE:
            self._cache.popitem(last=False)

    # ---- after a change ----------------------------------------------------------------------------------
    def _finish(self, layer):
        """The renderer was replaced: repaint, show it everywhere, update the controls."""
        self._record_set(layer)
        self._refresh_views(layer)
        self._sync_all(layer)
        self._sync_undo()
        self.applied += 1
        self._last_apply = time.monotonic()
        self.cards.set_current(self._card)

    def _refresh_views(self, layer):
        layer.triggerRepaint()
        layer.emitStyleChanged()
        view = getattr(self.plugin.iface, "layerTreeView", None)
        try:
            tree = view() if view is not None else None
            if tree is not None:
                tree.refreshLayerSymbology(layer.id())
        except (RuntimeError, AttributeError, TypeError):
            pass

    def _record_set(self, layer):
        layer.setCustomProperty(PROP_SET, self._look.set_key)

    def _failed(self, layer, message):
        """Put the last style back and say what went wrong."""
        self.last_error = message
        if layer is not None:
            xml = self._undo.pop(layer.id())
            if xml is not None:
                undo.load(layer, xml)
                self._refresh_views(layer)
            self._load()
        self._say("danger", message or tr("This style cannot be applied"))

    # ---- sets, colours, sliders --------------------------------------------------------------------------
    def _on_set(self, key):
        layer = self._layer()
        if layer is None or self._locked:
            return
        self._push_undo(layer)
        self._look.set_key = key
        if self._kind == "raster":
            if not raster.recolor(layer, key):
                raster.apply(layer, "color", key)
        elif not apply.recolor(layer, self._look, key):
            self._undo.pop(self._lid)
            return
        self._record_set(layer)
        self._refresh_views(layer)
        self._sync_all(layer)
        self._sync_undo()

    def _on_group_begin(self):
        layer = self._layer()
        if layer is not None and not self._locked:
            self._push_undo(layer)

    def _on_transp(self, v):
        self._look_changed("opacity")

    def _on_size(self, v):
        self._look.size = v * 0.1
        self._look_changed("size")

    def _on_width(self, v):
        self._look.width = v * 0.1
        self._look_changed("width")

    def _on_edge(self, v):
        self._look.outline_w = v * 0.05
        self._look_changed("outline_w")

    def _on_bright(self, v):
        self._look_changed("bright")

    def _on_contrast(self, v):
        self._look_changed("contrast")

    def _look_changed(self, what):
        self._schedule(what)

    def _schedule(self, what):
        """One write to the layer per 80 ms: the newest values win."""
        self._want.add(what)
        if self._tick.isActive():
            return
        wait = THROTTLE_MS - (time.monotonic() - self._last_apply) * 1000
        if wait <= 0:
            self._on_tick()
        else:
            self._tick.start(int(wait) + 1)

    def _on_tick(self):
        if self._closed or not self._want:
            self._want.clear()
            return
        want, self._want = self._want, set()
        layer = self._layer()
        if layer is None:
            return
        if self._kind == "raster":
            if "opacity" in want:
                raster.set_transparency(layer, self.s_transp.value())
            if "bright" in want:
                raster.set_brightness(layer, self.s_bright.value())
            if "contrast" in want:
                raster.set_contrast(layer, self.s_contrast.value())
        else:
            if "opacity" in want:
                layer.setOpacity(1.0 - self.s_transp.value() / 100.0)
            parts = want & {"size", "width", "outline_w", "outline"}
            if parts:
                apply.restyle(layer, self._look, parts=parts)
            if "fill" in want:
                apply.set_color(layer, self._look, self._look.color)
        self._refresh_views(layer)
        self.applied += 1
        self._last_apply = time.monotonic()

    def _on_fill(self, color):
        layer = self._layer()
        if layer is None or self._locked:
            return
        self._push_undo(layer)
        self._look.color = color
        self.fill_swatch.set_color(color)
        if not self._look.outline and not apply.chosen_outline(layer):
            self.edge_swatch.set_color(sets.darken(color, 0.4), auto=True)
        self._schedule("fill")

    def _on_fill_more(self):
        c = QgsColorDialog.getColor(QColor(self._look.color), self, tr("Colour"))
        if c.isValid():
            self._on_fill(c.name())

    def _on_edge_color(self, color):
        layer = self._layer()
        if layer is None or self._locked:
            return
        self._push_undo(layer)
        self._look.outline = color
        self.edge_swatch.set_color(color or sets.darken(self._look.color, 0.4), auto=not color)
        self._schedule("outline")

    def _on_edge_more(self):
        c = QgsColorDialog.getColor(QColor(self._look.outline or "#444444"), self, tr("Outline"))
        if c.isValid():
            self._on_edge_color(c.name())

    def _on_edge_auto(self):
        self._on_edge_color("")

    def _on_label_field(self, name):
        layer = self._layer()
        if layer is None or self._locked or (name and name == apply.label_value(layer)):
            return
        self._push_undo(layer)
        try:
            apply.labels(layer, name)
        except apply.ApplyError as e:
            self._failed(layer, str(e))
            return
        self._refresh_views(layer)
        self._sync_undo()

    # ---- the class list ----------------------------------------------------------------------------------
    def _on_row_label(self, i, text):
        layer = self._layer()
        if layer is not None and not self._locked:
            self._push_undo(layer)
            apply.set_row_label(layer, i, text)
            self._after_rows(layer)

    def _on_row_shown(self, i, shown):
        layer = self._layer()
        if layer is not None and not self._locked:
            self._push_undo(layer)
            apply.set_row_shown(layer, i, shown)
            self._after_rows(layer)

    def _on_row_moved(self, src, dst):
        layer = self._layer()
        if layer is not None and not self._locked:
            self._push_undo(layer)
            apply.move_row(layer, src, dst)
            self._after_rows(layer)
            self.cat_view.setCurrentIndex(self.cat_view.model_().index(dst))

    def _on_row_color(self, i, rect):
        layer = self._layer()
        if layer is None or self._locked:
            return
        self._color_row = i
        rows = apply.rows(layer)
        current = rows[i][2] if 0 <= i < len(rows) else "#888888"
        self._row_pal.open(self.cat_view.viewport(), rect, sets.type_colours(self._look.set_key, 8), current)

    def _on_row_picked(self, color):
        self._apply_row_color(color)

    def _on_row_more(self):
        layer = self._layer()
        rows = apply.rows(layer) if layer is not None else []
        i = self._color_row
        start = QColor(rows[i][2]) if 0 <= i < len(rows) else QColor("#888888")
        c = QgsColorDialog.getColor(start, self, tr("Colour"))
        if c.isValid():
            self._apply_row_color(c.name())

    def _apply_row_color(self, color):
        i = self._color_row
        layer = self._layer()
        if layer is not None and not self._locked and i >= 0:
            self._push_undo(layer)
            apply.set_row_color(layer, i, color, self._look)
            self._after_rows(layer)

    def _after_rows(self, layer):
        self._refresh_views(layer)
        self._fill_rows(layer)
        self._sync_undo()
        self.applied += 1
        self._last_apply = time.monotonic()

    def _show_many(self):
        many = self._card == "type" and self._distinct > apply.MAX_SHOWN
        self.many.setVisible(many)
        has_number = bool(suggest.fields_for("color", self._fields))
        self.many_chip.setVisible(many and has_number)
        if many:
            self.many.set_text(tr("Too many types ({n}). Showing the {k} most common.").format(
                n=fmt.count(self._distinct), k=fmt.count(apply.MAX_SHOWN)))

    def _on_many_chip(self, _checked=False):
        self.choose("color")

    # ---- the lock for detailed styles --------------------------------------------------------------------
    def _show_lock(self):
        self.lock_banner.setVisible(self._locked)
        self.lock_row.setVisible(self._locked)
        self.parts.setEnabled(not self._locked)

    def _on_replace(self, _checked=False):
        layer = self._layer()
        if layer is None:
            return
        stamp = QDateTime.currentDateTime().toString("yyyy-MM-dd HH:mm")
        name = tr("Before Biruni style {date}").format(date=stamp)
        mgr = layer.styleManager()
        if not mgr.addStyleFromLayer(name):
            mgr.addStyleFromLayer(f"{name}:{QDateTime.currentDateTime().toString('ss')}")
        self._replace_ok.add(self._lid)
        self._locked = False
        self._show_lock()

    def _on_keep(self, _checked=False):
        self.hide()

    # ---- undo, copy, advanced -----------------------------------------------------------------------------
    def _push_undo(self, layer):
        result = self._undo.push(layer)
        if result == "big" and not self.note.isVisible():
            self._say("info", tr("This style is too large to be undone"))
        return result

    def _sync_undo(self):
        self.undo_btn.setEnabled(self._undo.depth(self._lid) > 0 and self._kind not in ("", "other"))

    def _on_undo(self, _checked=False):
        self.undo_last()

    def undo_last(self):
        layer = self._layer()
        if layer is None:
            return False
        xml = self._undo.pop(self._lid)
        if xml is None:
            return False
        ok, message = undo.load(layer, xml)
        if not ok:
            self._say("danger", message or tr("This style cannot be applied"))
            return False
        self._refresh_views(layer)
        self._load()
        return True

    def _on_copy(self, dst_lid):
        ok, message = copy.copy_style(self._lid, dst_lid, self._undo)
        self.copy_slot.set_value(tr("Copy to another layer…"))
        if ok:
            layer = safe.layer(dst_lid)
            self._say("success", tr("Style copied to {name}").format(name=layer.name() if layer is not None else ""))
            view = getattr(self.plugin.iface, "layerTreeView", None)
            try:
                if view is not None and layer is not None:
                    view().refreshLayerSymbology(dst_lid)
            except (RuntimeError, AttributeError, TypeError):
                pass
        else:
            self._say("danger", message)

    def _on_advanced(self, _checked=False):
        self.advanced.emit()

    # ---- messages ----------------------------------------------------------------------------------------
    def _say(self, kind, text):
        self.note.set_kind(kind)
        self.note.set_text(text)
        self.note.show()

    def _clear_notes(self):
        self.note.hide()

    # ---- theme and teardown ------------------------------------------------------------------------------
    def refresh_theme(self):
        super().refresh_theme()
        if hasattr(self, "cat_view"):
            self.cat_view.viewport().update()

    def shutdown(self):
        if self._closed:
            return
        self._tick.stop()
        self._want.clear()
        self._cancel_jobs()
        self._values_jobs.teardown()
        self._profile_jobs.teardown()
        self._row_pal.close()
        self._undo.clear()
        self._cache.clear()
        super().shutdown()
