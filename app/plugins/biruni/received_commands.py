"""Commands that arrive inside a layer (a project, a .qlr or .qml, a style kept in a GeoPackage) do not run until the
user allows them.

The engine's "never run embedded scripts" leaves Generic and Open URL layer actions working (one click starts any
program) and a QML widget of the attribute form (it opens a file by itself when the form shows). When a layer arrives
or takes a style, these are taken out and kept in the layer (saved with the project), one bar says so, and the user
reads the exact text before allowing it. Allowed commands are remembered by a fingerprint of their text; a command the
user typed in the action or QML editor, while this project is open, is the user's own.
"""
import hashlib
import html
import json
import os
import re

from qgis.core import (Qgis, QgsAction, QgsAttributeEditorContainer, QgsAttributeEditorQmlElement, QgsMessageLog,
                       QgsProject, QgsSettings, QgsVectorLayer)
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEvent, QObject, Qt, QTimer
from qgis.PyQt.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QPushButton,
                                 QVBoxLayout)
from qgis.PyQt.QtXml import QDomDocument

from .i18n import tr
from .version import APP_NAME
from .safe_text import bar_text

HELD = "biruni/held-actions"                 # the layer's property: what was taken out, as JSON
ALLOWED = "biruni/allowed-commands"          # <key>/<fingerprint> = the layer it was allowed for
SCOPES = ("Feature", "Canvas", "Field", "Layer")
WEB = ("http://", "https://", "mailto:")
# The only two dialogs in which a user writes what runs. Never the layer, project or program properties: their
# abstract, notes, map tip and metadata fields hold whatever text the sender put there.
ACTION_EDITOR = "QgsAttributeActionPropertiesDialog"       # its class
QML_EDITOR = "QML Form Configuration Widget"               # its object name
_typed = set()       # command texts the user wrote in those dialogs, while this project is open
_passed = set()      # (kind, command) the user allowed or wrote while this project is open: kept through "Save As"


def can_start_programs(kind, command):
    """``kind``: the action's type. Web and mail addresses only open the browser or the mail program."""
    if kind in (Qgis.AttributeActionType.OpenUrl, Qgis.AttributeActionType.SubmitUrlEncoded,
                Qgis.AttributeActionType.SubmitUrlMultipart):
        return not command.strip().lower().startswith(WEB)
    return True


def _name(kind):
    return str(getattr(kind, "name", kind))


def fingerprint(kind, command, layer):
    """Of the command's text and type. A command that takes part of itself from the data or from where the project
    lies (``[% "url" %]``, ``@project_folder``) starts something else elsewhere, so there the folders count too."""
    where = ""
    if re.search(r"\[%|@(project|layer)", command):
        name = QgsProject.instance().fileName()
        where = os.path.normcase(os.path.dirname(name)) + "|" + os.path.normcase(os.path.dirname(layer.source()))
    return hashlib.sha256("\0".join((_name(kind), command, where)).encode("utf-8", "replace")).hexdigest()


def _remember(kind, command, layer):
    _passed.add((_name(kind), command))
    QgsSettings().setValue(f"{ALLOWED}/{fingerprint(kind, command, layer)}", layer.name())


def _allowed(kind, command, layer):
    if command.strip() in _typed:
        _remember(kind, command, layer)
        return True
    if not QgsSettings().contains(f"{ALLOWED}/{fingerprint(kind, command, layer)}"):
        return False
    _passed.add((_name(kind), command))
    return True


def _action_from(xml):
    doc = QDomDocument()
    doc.setContent(xml)
    action = QgsAction()
    action.readXml(doc.documentElement().firstChildElement("actionsetting"))
    return action


def _action_xml(action):
    doc = QDomDocument()
    root = doc.createElement("a")
    doc.appendChild(root)
    action.writeXml(root)
    return doc.toString()


def _qml_elements(container, path=()):
    """(path, element) of every QML widget. The caller keeps the form's configuration alive while using them."""
    for i, element in enumerate(container.children()):
        # the engine hands a form read from a file back as plain elements: cast by their own type
        if element.type() == Qgis.AttributeEditorType.QmlElement:
            yield list(path) + [i], sip.cast(element, QgsAttributeEditorQmlElement)
        elif element.type() == Qgis.AttributeEditorType.Container:
            yield from _qml_elements(sip.cast(element, QgsAttributeEditorContainer), path + (i,))


def _on_layer(layer):
    """(kind, text) of every action and QML code that is on the layer now."""
    for action in layer.actions().actions():
        if can_start_programs(action.type(), action.command()):
            yield action.type(), action.command()
    form = layer.editFormConfig()
    for _path, element in _qml_elements(form.invisibleRootContainer()):
        if element.qmlCode().strip():
            yield "qml", element.qmlCode()


def held(layer):
    """What is kept out of ``layer``: [{"action": xml, "default": [scopes]} or {"qml": code, "path", "name"}]."""
    try:
        items = json.loads(layer.customProperty(HELD, "") or "[]")
        return [i for i in items if isinstance(i, dict) and ("action" in i or "qml" in i)]
    except (TypeError, ValueError):
        return []


def described(item):
    """(name, kind, exact text) of a held item, read from the very data that "Allow" puts back."""
    if "qml" in item:
        return str(item.get("name", "")), "QML", str(item["qml"])
    action = _action_from(item["action"])
    return action.name(), action.type().name, action.command()


def _keep(layer, items):
    if items:
        layer.setCustomProperty(HELD, json.dumps(items, ensure_ascii=False))
    elif layer.customProperty(HELD, None) is not None:
        layer.removeCustomProperty(HELD)


def _put_back(layer, items):
    """Give back the held items the user allowed. -> those still held."""
    left, form, qml = [], None, None
    for item in items:
        if "action" in item:
            action = _action_from(item["action"])
            if not _allowed(action.type(), action.command(), layer):
                left.append(item)
                continue
            if all(a.id() != action.id() for a in layer.actions().actions()):
                layer.actions().addAction(action)
                for scope in item.get("default") or []:
                    layer.actions().setDefaultAction(scope, action.id())
        else:
            if not _allowed("qml", str(item["qml"]), layer):
                left.append(item)
                continue
            if form is None:
                form = layer.editFormConfig()
                qml = list(_qml_elements(form.invisibleRootContainer()))
            place = next((e for path, e in qml if path == item.get("path") and e.name() == item.get("name")), None)
            if place is None or place.qmlCode() not in ("", item["qml"]):
                left.append(item)          # the form changed since: the code stays held, not thrown away
                continue
            place.setQmlCode(item["qml"])
    if form is not None:
        layer.setEditFormConfig(form)
    return left


def gate(layer):
    """Hold what the user did not allow, give back what the user did. -> how many items are held."""
    if not isinstance(layer, QgsVectorLayer):
        return 0
    items = held(layer)
    if items:
        items = _put_back(layer, items)
    manager = layer.actions()
    defaults = {s: manager.defaultAction(s).id() for s in SCOPES} if manager.actions() else {}
    for action in list(manager.actions()):
        if can_start_programs(action.type(), action.command()) and not _allowed(action.type(), action.command(), layer):
            item = {"action": _action_xml(action), "default": [s for s, i in defaults.items() if i == action.id()]}
            manager.removeAction(action.id())
            if item not in items:
                items.append(item)
    form = layer.editFormConfig()
    changed = False
    for path, element in _qml_elements(form.invisibleRootContainer()):
        code = element.qmlCode()
        if code.strip() and not _allowed("qml", code, layer):
            item = {"qml": code, "path": path, "name": element.name()}
            element.setQmlCode("")
            changed = True
            if item not in items:
                items.append(item)
    if changed:
        layer.setEditFormConfig(form)
    _keep(layer, items)
    return len(items)


def allow(shown):
    """The user read these (layer, held item) and allows them: nothing that arrived after they were shown."""
    layers = {}
    for layer, item in shown:
        if "qml" in item:
            kind, command = "qml", str(item["qml"])
        else:
            action = _action_from(item["action"])
            kind, command = action.type(), action.command()
        _remember(kind, command, layer)
        layers[layer.id()] = layer
    for layer in layers.values():
        _keep(layer, _put_back(layer, held(layer)))


def _visible(text):
    """Characters that reorder or hide text are written out, so the command reads as what it is."""
    return re.sub("[\x00-\x08\x0b-\x1f\x7f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]",
                  lambda m: f"<U+{ord(m.group()):04X}>", text)


class HeldDialog(QDialog):
    """The exact text of every held command; "Keep blocked" is the default."""

    def __init__(self, layers, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Commands held back"))
        self.resize(640, 460)
        box = QVBoxLayout(self)
        intro = QLabel(tr("These commands came with the data. They can start programs on this computer. Allow them "
                          "only if you know who sent the file and what they do."))
        intro.setWordWrap(True)
        box.addWidget(intro)
        self.shown = [(layer, item) for layer in layers for item in held(layer)]
        parts = []
        for layer, item in self.shown:
            name, kind, text = described(item)
            title = " ".join(f"{layer.name()} | {name} | {kind}".split())     # a name cannot fake a second entry
            parts.append(f"=== {_visible(title)}\n{_visible(text)}")
        self.text = QPlainTextEdit("\n\n".join(parts))
        self.text.setReadOnly(True)
        self.text.setLayoutDirection(Qt.LayoutDirection.LeftToRight)     # commands read left to right
        box.addWidget(self.text)
        buttons = QDialogButtonBox()
        self.keep = QPushButton(tr("Keep blocked"))
        self.allow = QPushButton(tr("Allow"))
        self.allow.setAutoDefault(False)
        buttons.addButton(self.keep, QDialogButtonBox.ButtonRole.RejectRole)
        buttons.addButton(self.allow, QDialogButtonBox.ButtonRole.ActionRole)
        self.keep.setDefault(True)
        self.keep.clicked.connect(self.reject)
        self.allow.clicked.connect(self._allow)
        box.addWidget(buttons)

    def _allow(self):
        allow(self.shown)
        self.accept()


class Gate(QObject):
    def __init__(self, iface, project):
        super().__init__()
        self.iface, self.project = iface, project
        self.bar = None
        self._hooked = {}          # layer id -> the undoing of its connections
        self._opened = {}          # an editor that is showing -> the texts it opened with

    def install(self):
        self.project.layersAdded.connect(self._added)
        self.project.readProject.connect(self._all)
        self.project.projectSaved.connect(self._saved)
        self.project.cleared.connect(self._cleared)
        QApplication.instance().installEventFilter(self)
        self._added(list(self.project.mapLayers().values()))

    def uninstall(self):
        for signal, slot in ((self.project.layersAdded, self._added), (self.project.readProject, self._all),
                             (self.project.projectSaved, self._saved), (self.project.cleared, self._cleared)):
            signal.disconnect(slot)
        for layer_id, undo in self._hooked.items():
            if self.project.mapLayer(layer_id) is not None:     # a deleted layer's signals must not be touched
                undo()
        self._hooked = {}
        QApplication.instance().removeEventFilter(self)
        self._drop_bar()

    def eventFilter(self, obj, event):  # noqa: N802
        kind = event.type()
        if kind not in (QEvent.Type.Show, QEvent.Type.Hide) or event.spontaneous() or not isinstance(obj, QDialog):
            return False
        if obj.metaObject().className() != ACTION_EDITOR and obj.objectName() != QML_EDITOR:
            return False
        if kind == QEvent.Type.Show:
            self._opened[sip.unwrapinstance(obj)] = self._texts(obj)
            return False
        # only what the user changed is the user's own: what the editor opened with may have come from anywhere
        before = self._opened.pop(sip.unwrapinstance(obj), None)
        if before is not None and obj.result() == QDialog.DialogCode.Accepted:
            _typed.update(self._texts(obj) - before)
        return False

    @staticmethod
    def _texts(editor):
        """The command or code text(s) of one of the two editors."""
        found = set()
        for child in editor.findChildren(QObject):
            read = child.text if child.inherits("QsciScintilla") else getattr(child, "toPlainText", None)
            if read is not None and read().strip():
                found.add(read().strip())
        return found

    def _cleared(self):
        _typed.clear()             # another project: its data must not inherit what was written for this one
        _passed.clear()
        self._drop_bar()

    def _saved(self):
        """After "Save As" the folder is another: what passed in this project stays allowed there."""
        for layer in self.project.mapLayers().values():
            if isinstance(layer, QgsVectorLayer):
                for kind, command in _on_layer(layer):
                    if (_name(kind), command) in _passed or command.strip() in _typed:
                        _remember(kind, command, layer)

    def _added(self, layers):
        for layer in layers:
            if isinstance(layer, QgsVectorLayer):
                self._hook(layer)
                self._gate(layer.id())

    def _all(self, *_):
        for layer in list(self.project.mapLayers().values()):
            self._gate(layer.id())

    def _hook(self, layer):
        """A style that arrives later (load or paste style, a style switched to, another data source)."""
        layer_id = layer.id()

        def now(*_):
            self._gate(layer_id)

        def soon(*_):              # this signal comes before the actions are read
            QTimer.singleShot(0, now)

        pairs = ((layer.styleLoaded, now), (layer.styleManager().currentStyleChanged, now),
                 (layer.styleChanged, soon), (layer.dataSourceChanged, soon))
        for signal, slot in pairs:
            signal.connect(slot)

        def undo():
            for signal, slot in pairs:
                signal.disconnect(slot)

        self._hooked[layer_id] = undo

    def _gate(self, layer_id):
        layer = self.project.mapLayer(layer_id)
        if layer is None:
            return
        try:
            count = gate(layer)
        except Exception as e:  # noqa: BLE001 - say so: the commands of this layer may still be there
            QgsMessageLog.logMessage(f"held commands: {layer.name()}: {e}", APP_NAME)
            return
        if count:
            QTimer.singleShot(0, self.show_bar)      # after whatever opening the project puts in the bar

    def holding(self):
        return [lyr for lyr in self.project.mapLayers().values() if isinstance(lyr, QgsVectorLayer) and held(lyr)]

    def _drop_bar(self, *_):
        if self.bar is not None:
            try:
                self.iface.messageBar().popWidget(self.bar)
            except RuntimeError:     # already closed
                pass
            self.bar = None

    def show_bar(self):
        layers = self.holding()
        self._drop_bar()
        if not layers:
            return
        count = sum(len(held(lyr)) for lyr in layers)
        names = html.escape(", ".join(lyr.name() for lyr in layers[:3]))
        bar = self.iface.messageBar().createMessage(
            tr("Commands held back"),
            bar_text(tr("{0} commands that can start programs came with these layers and do not run: {1}").format(count, names)))
        show = QPushButton(tr("Show"))
        show.clicked.connect(self.show_dialog)
        bar.layout().addWidget(show)
        self.iface.messageBar().pushWidget(bar, Qgis.MessageLevel.Warning)
        self.bar = bar

    def show_dialog(self):
        layers = self.holding()
        if layers:
            HeldDialog(layers, self.iface.mainWindow()).exec()
        self.show_bar()


def install(plugin):
    """-> the function that undoes it."""
    watcher = Gate(plugin.iface, QgsProject.instance())
    plugin.received_commands = watcher
    watcher.install()
    return watcher.uninstall
