"""What a project remembers: decisions about operations, the ones in use when it was saved, and their history.

Nothing here changes a stored number on opening a project. Entries are written when the user clicks, and when the
project is saved (the operation each pair of systems is converted with, so a later open can tell that it differs)."""
import html
import json
import math

from qgis.core import (Qgis, QgsCoordinateTransform, QgsCoordinateTransformContext, QgsMessageLog, QgsPointXY,
                       QgsProject)
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QPushButton

from ..i18n import tr
from ..safe_text import bar_text

SCOPE = "Biruni"
RULES, HISTORY, USED, DECIDED = "crs/rules", "crs/history", "crs/used", "crs/decided"
HISTORY_MAX = 200
SAME_M = 0.01


def read(project, key, default):
    text, ok = project.readEntry(SCOPE, key, "")
    if ok and text:
        try:
            value = json.loads(text)
        except ValueError:
            return default
        if isinstance(value, type(default)):
            return value
    return default


def write(project, key, value):
    """Writes an entry only when it differs (a write marks the project as changed)."""
    text = json.dumps(value, ensure_ascii=False)
    old, ok = project.readEntry(SCOPE, key, "")
    if (old if ok else "") == text or (not ok and not value):
        return
    project.writeEntry(SCOPE, key, text)


def rules(project):
    """-> [{"a": datum, "b": datum, "key", "name", "from", "before": [...]}]"""
    return [r for r in read(project, RULES, []) if isinstance(r, dict) and r.get("a") and r.get("b")]


def set_rules(project, value):
    write(project, RULES, value)


def rule_for(project, src, dst):
    from . import operations

    wanted = {operations.datum_id(src), operations.datum_id(dst)}
    return next((r for r in rules(project) if {r["a"], r["b"]} == wanted), None)


def history(project):
    """-> [{"when", "who", "from", "to", "metres", "what"}], newest first"""
    return list(reversed(read(project, HISTORY, [])))


def add_history(project, what, before, after, metres):
    from . import operations

    line = {"when": operations.now(), "who": operations.who(), "from": before, "to": after,
            "metres": None if metres is None else round(metres, 3), "what": what}
    write(project, HISTORY, (read(project, HISTORY, []) + [line])[-HISTORY_MAX:])


# ---- the operation in use ------------------------------------------------------------------------
def _cross_pairs(project):
    """{(source id, target id): (layer system, map system, a layer of it)} where the datums differ."""
    from . import operations

    target = project.crs()
    out = {}
    if not target.isValid():
        return out
    there = operations.datum_id(target)
    for layer in operations._layers(project):
        crs = layer.crs()
        if operations.datum_id(crs) != there:
            out.setdefault((operations.crs_id(crs), operations.crs_id(target)), (crs, target, layer))
    return out


def _convert(project, src, dst, point):
    p = QgsCoordinateTransform(src, dst, project.transformContext()).transform(QgsPointXY(*point))
    return [p.x(), p.y()]


def _apart(dst, a, b):
    from . import operations

    return operations.offset(operations.to_lonlat(dst, *a), operations.to_lonlat(dst, *b))


def _measure(project, src, dst, layer):
    """What converts this pair now: a test point, where it lands, and the operation. None when it cannot be told."""
    from . import operations

    place = operations.layer_place(layer)
    if place is None:
        return None
    try:
        point = list(operations.from_lonlat(src, *place))
        out = _convert(project, src, dst, point)
        use = operations.in_use(src, dst, project, [place])
    except Exception:  # noqa: BLE001 - a point outside what the systems hold
        return None
    if use.operation is None:
        return None
    return {"in": point, "out": out, "proj": use.operation.proj, "name": use.operation.name, "key": use.operation.key}


class _Watch(QObject):
    """Follows the project: asks once about drift and about Ain el Abd meeting WGS 84, keeps the rules applied to new
    layers, and records the operations in use when the project is saved."""

    def __init__(self, plugin, project):
        super().__init__()
        self.plugin, self.project = plugin, project
        self.loading = False
        self.pending = {}       # pairs whose change was not answered: {pair: (old record, where the point lands now)}
        self.asked = set()      # what was already asked about this project
        self.bars = []
        self.meeting = None     # the question about Ain el Abd that is on screen
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.check)
        self.loaded = QTimer(self)
        self.loaded.setSingleShot(True)
        self.loaded.timeout.connect(self.not_loading)
        self.opened = False
        self.links = ((project.cleared, self.on_cleared), (project.readProject, self.on_read),
                      (project.layersAdded, self.on_changed), (project.crsChanged, self.on_changed),
                      (project.layersRemoved, self.on_changed), (project.writeProject, self.on_write), (project.transformContextChanged, self.on_context))
        for signal, slot in self.links:
            signal.connect(slot)

    def log(self, what, error):
        QgsMessageLog.logMessage(f"{what}: {type(error).__name__}: {error}", "Biruni", Qgis.MessageLevel.Warning)

    def close(self):
        for signal, slot in self.links:
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self.timer.stop()
        self.loaded.stop()
        self.drop_bars()

    def drop_bars(self):
        for item in self.bars:
            try:
                self.plugin.iface.messageBar().popWidget(item)
            except (RuntimeError, AttributeError):
                pass
        self.bars, self.meeting = [], None

    def on_context(self):
        """Chosen elsewhere (the panel, the doctor, the engine's own options): the question is answered."""
        try:
            item = self.meeting
            if item is None or self.loading or not item[0] in self.bars:
                return
            _bar, src, dst = item
            if rule_for(self.project, src, dst) or self.project.transformContext().calculateCoordinateOperation(src, dst):
                self.meeting = None
                self.bars.remove(item[0])
                self.plugin.iface.messageBar().popWidget(item[0])
        except Exception as e:  # noqa: BLE001 - called by Qt
            self.log("choice", e)

    def on_cleared(self):
        try:
            self.drop_bars()
            self.pending, self.asked, self.opened = {}, set(), False
            self.loading = True
            self.loaded.start(0)        # a new project is never "read"
        except Exception as e:  # noqa: BLE001 - called by Qt
            self.log("cleared", e)

    def not_loading(self):
        self.loading = False

    def on_read(self, *_):
        try:
            self.loading = False
            self.opened = True
            self.timer.start(0)
        except Exception as e:  # noqa: BLE001 - called by Qt
            self.log("open", e)

    def on_changed(self, *_):
        try:
            if self.loading:
                return
            from . import operations

            operations.apply_rules(self.project)
            self.timer.start(0)
        except Exception as e:  # noqa: BLE001 - called by Qt
            self.log("change", e)

    def on_write(self, *_):
        try:
            old = read(self.project, USED, {})
            new = {}
            for pair, (src, dst, layer) in _cross_pairs(self.project).items():
                name = " | ".join(pair)
                found = _measure(self.project, src, dst, layer)
                waiting = self.pending.get(name)
                if waiting and found and math.hypot(*_apart(dst, found["out"], waiting[1])) <= SAME_M:
                    found = waiting[0]      # not answered yet: ask again at the next opening
                if found or name in old:
                    new[name] = found or old[name]
            write(self.project, USED, new)
        except Exception as e:  # noqa: BLE001 - a save never fails because of this record
            self.log("save", e)

    def settle_meeting(self):
        """Takes the question away when the layer and the map no longer meet (another map system, the layer removed)."""
        if self.meeting is None:
            return
        from . import operations

        item, src, dst = self.meeting
        if (operations.crs_id(src), operations.crs_id(dst)) in _cross_pairs(self.project):
            return
        self.meeting = None
        self.asked.discard("meeting")
        if item in self.bars:
            self.bars.remove(item)
            self.plugin.iface.messageBar().popWidget(item)

    def check(self):
        try:
            self.settle_meeting()
            if self.opened:
                self.opened = False
                self.check_drift()
            self.check_meeting()
        except Exception as e:  # noqa: BLE001 - called by Qt
            self.log("check", e)

    def bar(self, text, level, buttons):
        bar = self.plugin.iface.messageBar()
        item = bar.createMessage(tr("Coordinates"), html.escape(text))
        for label, action in buttons:
            button = QPushButton(label)
            button.clicked.connect(lambda _=False, a=action, i=item: self.answer(a, i))
            item.layout().addWidget(button)
        self.bars.append(item)
        bar.pushWidget(item, level, 0)
        return item

    def answer(self, action, item):
        try:
            action()
            if item in self.bars:
                self.bars.remove(item)
                self.plugin.iface.messageBar().popWidget(item)
        except Exception as e:  # noqa: BLE001 - called by Qt
            self.log("answer", e)
            self.plugin.iface.messageBar().pushWarning(tr("Coordinates"), bar_text(str(e)))

    # ---- another operation than the one recorded ---------------------------------------------
    def check_drift(self):
        records = read(self.project, USED, {})
        pairs = _cross_pairs(self.project)
        changed = []
        for pair, (src, dst, layer) in pairs.items():
            name = " | ".join(pair)
            record = records.get(name)
            if not record:
                continue
            try:
                now = _convert(self.project, src, dst, record["in"])
                metres = math.hypot(*_apart(dst, record["out"], now))
            except Exception as e:  # noqa: BLE001 - this pair cannot be compared
                self.log("compare", e)
                continue
            if metres > SAME_M:
                self.pending[name] = (record, now)
                changed.append((name, src, dst, layer, record, metres))
        if not changed:
            return
        text = tr("Layer «{layer}» is now converted by another operation than when the project was saved ({name}). "
                  "It draws {d} m away from where it did.").format(
            layer=changed[0][3].name(), name=changed[0][4]["name"], d=f"{max(c[5] for c in changed):.1f}")
        self.bar(text, Qgis.MessageLevel.Warning, ((tr("Keep the previous one"), lambda: self.keep_previous(changed)),
                                                   (tr("Accept the new one"), lambda: self.accept_new(changed))))

    def keep_previous(self, changed):
        from . import operations

        context = QgsCoordinateTransformContext(self.project.transformContext())
        failed = []
        for name, src, dst, layer, record, metres in changed:
            operations.put_state(context, src, dst, (record["proj"], False, True))
            try:
                x, y, _z = operations._run(record["proj"], src, dst, *record["in"])
                if math.hypot(*_apart(dst, record["out"], [x, y])) > SAME_M:
                    raise ValueError(record["name"])
            except Exception:  # noqa: BLE001 - its grid is gone, say
                failed.append(record["name"])
        if failed:
            raise ValueError(tr("The previous operation cannot run on this computer: {name}").format(name=failed[0]))
        self.project.setTransformContext(context)
        for name, src, dst, layer, record, metres in changed:
            self.pending.pop(name, None)
            add_history(self.project, "keep previous", "", record["name"], metres)

    def accept_new(self, changed):
        records = read(self.project, USED, {})
        for name, src, dst, layer, record, metres in changed:
            found = _measure(self.project, src, dst, layer)
            if found:
                records[name] = found
                add_history(self.project, "accept new", record["name"], found["name"], metres)
            self.pending.pop(name, None)
        write(self.project, USED, records)

    # ---- Ain el Abd meets WGS 84 --------------------------------------------------------------
    def check_meeting(self):
        from . import operations

        if "meeting" in self.asked:
            return
        decided = read(self.project, DECIDED, [])
        for (_s, _d), (src, dst, layer) in _cross_pairs(self.project).items():
            if (operations.datum_id(src), operations.datum_id(dst)) != (operations.AIN_EL_ABD,
                                                                        operations.WGS84_DATUM):
                continue
            if operations.AIN_EL_ABD in decided or rule_for(self.project, src, dst) \
                    or self.project.transformContext().calculateCoordinateOperation(src, dst):
                continue
            place = operations.layer_place(layer)
            if place is None:
                continue
            use = operations.in_use(src, dst, self.project, [place]).operation
            here = [o for o in operations.candidates(src, dst, [place])
                    if o.available and o.inside and o.accuracy is not None]
            # asked only where a route is the best there is (in Kuwait, say, the national sets are better)
            better = here[0] if here and here[0].chain else None
            if use is None or better is None or use.accuracy is None or better.accuracy >= use.accuracy:
                continue
            metres = math.hypot(*operations.shift(use, better, src, dst, place))
            if metres < 0.5:
                continue
            text = tr("Layer «{layer}» uses Ain el Abd. The conversion to WGS 84 in use is stated as accurate to {a} m, "
                      "and there is a route through the Saudi national frame accurate to about {b} m. Here they differ "
                      "by {d} m.").format(layer=layer.name(), a=f"{use.accuracy:g}", b=f"{better.accuracy:g}",
                                          d=f"{metres:.1f}")
            self.asked.add("meeting")
            item = self.bar(text, Qgis.MessageLevel.Info,
                            ((tr("Compare and choose"), lambda lid=layer.id(): self.compare(lid)),
                             (tr("Keep the current one"), lambda n=use.name: self.keep_current(n))))
            self.meeting = (item, src, dst)
            return

    def compare(self, layer_id):
        from ..crs_ui import truth

        truth.open(self.plugin, layer=self.project.mapLayer(layer_id))

    def keep_current(self, name):
        from . import operations

        decided = read(self.project, DECIDED, [])
        write(self.project, DECIDED, decided + [operations.AIN_EL_ABD])
        add_history(self.project, "keep current", name, name, 0.0)


def install(plugin):
    """Watches projects as they open and are saved. -> undo"""
    watch = _Watch(plugin, QgsProject.instance())
    if watch.project.mapLayers():
        watch.timer.start(0)

    def undo():
        watch.close()

    undo.watch = watch
    return undo
