"""Reorder the provider's populated QMenu without taking ownership of its actions."""
from qgis.core import Qgis, QgsLayerTreeGroup, QgsMessageLog, QgsProject, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import QObject, Qt, QTimer
from qgis.PyQt.QtGui import QAction, QCursor, QGuiApplication

from ... import icons, theme
from ...astrolabe.disc import BRASS
from ...commands import CATALOG
from ...i18n import tr
from ..health import describe
from . import catalog, plate, rank

SETTING = "biruni/layers/classic-menu"
OWN = {"style": ("Classic menu", "menu-2"), "solo": ("Show only this layer", "layers/solo"),
       "charter": ("Data Charter…", "license"), "qfield_send": ("Send to the field", "device-mobile-up"),
       "copies_certificate": ("Fingerprint and certificate", "fingerprint")}
FIXES = ("repair", "save", "scale", "add", "remove", "crs")


def classic():
    return QgsSettings().value(SETTING, False, type=bool)


def toggle_style():
    QgsSettings().setValue(SETTING, not classic())


def shift_pressed():
    return bool(QGuiApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)


def screen_height():
    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    return screen.availableGeometry().height() if screen is not None else 1080


def compact_screen():
    return screen_height() < 768


ROW, HEADING, HEADER = 30, 27, 96   # pixels, as drawn
FOLD_ICONS = {"Data": "table", "Hand over": "share", "Add-ons": "puzzle", "Layer": "stack-2"}
KEEP = ("remove_layer", "properties", "remove_group")   # the daily ones stay in sight when their section folds
FOLD = ("Add-ons", "Layer", "Hand over", "Data")     # what moves into a submenu first when the screen is short


def folded(sections, height, keep=()):
    """The sections that become submenus so that the whole menu fits on the screen without scrolling."""
    rows = {name: sum(action.isVisible() for action in actions) for name, actions in sections.items()}
    need = HEADER + 2 * ROW + sum(HEADING + n * ROW for n in rows.values() if n)
    out = []
    for name in FOLD:
        if need <= height:
            break
        if rows.get(name, 0) > 1:
            out.append(name)
            kept = sum(action in keep for action in sections[name] if action.isVisible())
            need -= HEADING + (rows[name] - 1 - kept) * ROW
    return out


class LayerMenu(QObject):
    def __init__(self, panel):
        super().__init__(panel.view)
        self.panel = panel
        self.view = panel.view
        self.actions = {}
        self.pending = []
        self.ids = ()
        self.open_menu = None
        self.failures = 0
        self.closed = False
        catalog.reverse_map()
        for key in (*OWN, *FIXES):
            action = QAction(self)
            action.setData(key)
            action.setObjectName("biruniLayerMenu_" + key)
            action.triggered.connect(self._triggered)
            self.actions[key] = action
        self._reset_charter()
        self.refresh_theme()
        self.registered = hasattr(panel.iface, "addCustomActionForLayerType")
        if self.registered:
            panel.iface.addCustomActionForLayerType(self.actions["charter"], "", Qgis.LayerType.Vector, True)
        self.view.contextMenuAboutToShow.connect(self.prepare)
        QgsProject.instance().layersWillBeRemoved.connect(self._removing)

    def refresh_theme(self):
        colours = self._colours()
        glyphs = {glyph for _, glyph in plate.KINDS.values()} | {"stack", "folder", "shape", "layers/kind-raster"}
        self.glyphs = {name: icons.icon(name, colours["accent"]).pixmap(18, 18) for name in glyphs}
        self.fold_icons = {name: icons.icon(glyph, colours["icon"]) for name, glyph in FOLD_ICONS.items()}
        self.native_icons = {key: icons.icon(name, colours["icon"]) for key, name in catalog.ICONS.items()}
        for key, (_, name) in OWN.items():
            self.actions[key].setIcon(icons.icon(name, colours["icon"]))
        for key, name in (("save", "device-floppy"), ("repair", "replace"), ("scale", "ruler"),
                          ("add", "plus"), ("remove", "trash"), ("crs", "world")):
            self.actions[key].setIcon(icons.icon(name, colours["accent"]))

    def _reset_charter(self):
        self.actions["charter"].setText(tr("Data Charter…"))

    def _hidden(self):
        self.open_menu = None
        self._reset_charter()

    def _removing(self, ids):
        if self.open_menu is not None and set(self.ids).intersection(ids):
            self.open_menu.close()

    def _triggered(self):
        key = self.sender().data()
        ids = self.ids
        if key == "charter" and (self.failures >= 3 or len(ids) != 1):
            current = self.view.currentLayer()
            ids = (current.id(),) if current is not None else ()
        self.pending.append((key, ids))
        QTimer.singleShot(0, self._run_pending)

    def _run_pending(self):
        if self.closed or not self.pending:
            return
        key, ids = self.pending.pop(0)
        if key == "style":
            toggle_style()
            return
        layers = [QgsProject.instance().mapLayer(lid) for lid in ids]
        if not layers or None in layers:
            self.panel._say(tr("Layer no longer available."))
            return
        if key == "solo":
            self.panel.toggle_solo(layers)
        elif key in FIXES:
            self.panel.health.run_fix(ids[0], key)
        else:
            self.panel.iface.setActiveLayer(layers[0])
            if key == "charter":
                self.panel.plugin.open_layer_charter()
            elif key in CATALOG:
                self.panel.plugin.runner.execute(CATALOG[key])

    def teardown(self):
        self.closed = True
        self.pending.clear()
        self.view.contextMenuAboutToShow.disconnect(self.prepare)
        QgsProject.instance().layersWillBeRemoved.disconnect(self._removing)
        if self.open_menu is not None:
            self.open_menu.close()
        if self.registered:
            self.panel.iface.removeCustomActionForLayerType(self.actions["charter"])
        self.setParent(None)
        self.deleteLater()

    def prepare(self, menu):
        if self.closed or self.failures >= 3:
            return
        snapshot = None
        try:
            state = menu.styleSheet(), menu.accessibleName(), menu.separatorsCollapsible()
            snapshot = [(action, action.text(), action.icon()) for action in menu.actions()]
            node = self.view.currentNode()
            group = node if isinstance(node, QgsLayerTreeGroup) else None
            layers = self.view.selectedLayers() or []
            current = self.view.currentLayer()
            if group is not None:
                self.ids = tuple(child.layerId() for child in group.findLayers())
            else:
                if current is not None and current not in layers:
                    layers = [current]
                self.ids = tuple(layer.id() for layer in layers)
            self.open_menu = menu
            menu.aboutToHide.connect(self._hidden)
            menu.destroyed.connect(self._hidden)
            if shift_pressed():
                return
            if classic():
                self.actions["style"].setText(tr("Biruni menu"))
                menu.addAction(self.actions["style"])
            elif layers or group is not None:
                self._arrange(menu, layers, group)
        except Exception as error:  # noqa: BLE001
            self.failures += 1
            if snapshot is not None:
                for action in menu.actions():
                    menu.removeAction(action)
                for action, text, icon in snapshot:
                    if action.text() != text:
                        action.setText(text)
                    if action.icon().cacheKey() != icon.cacheKey():
                        action.setIcon(icon)
                    menu.addAction(action)
                menu.setStyleSheet(state[0])
                menu.setAccessibleName(state[1])
                menu.setSeparatorsCollapsible(state[2])
            if self.failures == 1:
                QgsMessageLog.logMessage(f"Layer menu: {error!r}", "Biruni", Qgis.MessageLevel.Warning)

    def _colours(self):
        manager = getattr(self.panel.plugin, "theme", None)
        tokens = dict(theme.TOKENS["light"])
        if manager:
            tokens.update(manager.tokens())
        dark = tokens["menu"] == theme.TOKENS["dark"]["menu"]
        return dict(tokens, brass=BRASS["dark" if dark else "light"],
                    plate=tokens["window" if dark else "alt_base"])

    def _arrange(self, menu, layers, group):
        colours = self._colours()
        compact = compact_screen()
        layer = layers[0] if group is None and len(layers) == 1 else None
        vector = isinstance(layer, QgsVectorLayer)
        selected = layer.selectedFeatureCount() if vector and layer.isValid() else 0
        modified = vector and layer.isEditable() and layer.isModified()
        info = plate.summary(layers, group, selected)
        for key, (text, _) in OWN.items():
            self.actions[key].setText(tr(text))
        sections = {name: [] for name in catalog.SECTIONS}
        candidates = {}
        keep = []
        separators = []
        for action in menu.actions():
            menu.removeAction(action)
            if action is self.actions["charter"]:
                sections["Data"].append(action)
                continue
            if action.isSeparator():
                separators.append(action)
                continue
            key = catalog.classify(action)
            if not key:
                sections["Add-ons"].append(action)
                continue
            section = catalog.ROWS[key][0]
            sections[section].append(action)
            if key in KEEP:
                keep.append(action)
            submenu = action.menu()
            if action.parent() is menu or (submenu is not None and action.parent() is submenu
                                           and submenu.parent() is menu):
                action.setText(catalog.label(key, action.text(), selected=selected))
                if action.icon().isNull() and key in catalog.ICONS:
                    action.setIcon(self.native_icons[key])
            if action.isEnabled() and action.isVisible():
                candidates[key] = action
        if layer is not None:
            sections["Look"].insert(0, self.actions["solo"])
        if vector:
            status = tr("attached") if layer.customProperty("biruni/charter", "") else tr("not attached")
            charter = self.actions["charter"]
            charter.setText(f"{tr('Data Charter…')}  ·  {status}")
            if charter not in sections["Data"]:
                sections["Data"].insert(0, charter)
            for key in ("qfield_send", "copies_certificate"):
                if key in CATALOG:
                    sections["Hand over"].append(self.actions[key])
        menu.setStyleSheet("""
            QMenu {{ menu-scrollable: 1; font-family: "Segoe UI"; font-size:14px;
                     background:{menu}; color:{text}; border:1px solid {border}; padding:0 0 4px; }}
            QMenu::item {{ padding:5px 26px 5px 12px; }}
            QMenu::icon {{ padding:0 12px; }}
            QMenu::item:selected {{ background:{accent_soft}; color:{text}; }}
            QMenu::item:disabled {{ color:{text_disabled}; }}
        """.format(**colours))
        plate.header(menu, info, colours, compact, self.glyphs)
        health = self.panel.health
        if layer is not None and health is not None:
            for problem in health.problems.get(layer.id(), ()):
                text = describe(problem, layer, health.render_times.get(layer.id()), QgsProject.instance().crs())
                plate.heading(menu, text, colours, problem=True)
                fixes = health.fixes(layer, [problem])
                if fixes:
                    label, key = fixes[0]
                    action = self.actions[key]
                    action.setText(plate.isolate_codes(label))
                    menu.addAction(action)
        if layer is not None:
            keys = rank.next_keys(candidates, modified=modified, selected=bool(selected),
                                  memory=layer.providerType() == "memory", broken=not layer.isValid())
            for key in keys:
                action = candidates[key]
                sections[catalog.ROWS[key][0]].remove(action)
                sections["Next for this layer"].append(action)
        short = catalog.SECTIONS[-2:] if compact else folded(sections, screen_height() - 40, keep)
        for section, actions in sections.items():
            if not any(action.isVisible() for action in actions):
                menu.addActions(actions)
                continue
            target = menu
            if section in short:
                target = menu.addMenu(tr(section))
                target.setIcon(self.fold_icons[section])
                target.addActions([action for action in actions if action not in keep])
                menu.addActions([action for action in actions if action in keep])
                continue
            else:
                plate.heading(menu, tr(section), colours)
            target.addActions(actions)
        menu.setSeparatorsCollapsible(True)
        menu.addActions(separators)
        menu.addAction(self.actions["style"])
