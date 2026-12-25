"""Taking back a run that changed a layer in its edit buffer.

``mark`` before the run watches the layers the run may change; ``seal`` after it notes where their undo stacks stand.
The run can be taken back only while the stack stands exactly there: any later edit, undo, commit or rollback, or the
layer leaving the map, ends it for good. Counts come from the layers' own signals, so they are what really changed.
The stack's index and the identity of its top command are used, not the command's text."""
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, pyqtSignal

from ..ui_kit import safe


class _Watch(QObject):
    """One layer between ``mark`` and the end of the token's life."""

    changed = pyqtSignal()

    def __init__(self, layer, parent):
        super().__init__(parent)
        self.lid = layer.id()
        self.name = layer.name()
        self.was_modified = layer.isEditable() and layer.isModified()
        stack = layer.undoStack()
        self.before_index = stack.index()
        self.after_index = self.after_count = -1
        self.top = None
        self.sealed = False
        self.dead = False
        self.saved = self.discarded = False
        self._at_commit = ""
        self.added, self.removed, self.edited = set(), set(), set()
        self.fields_added = self.fields_removed = 0
        self._seen_index = stack.index()
        self.conns = safe.Connections()
        connect = self.conns.connect
        connect(layer.featureAdded, self._added)
        connect(layer.featureDeleted, self._removed)
        connect(layer.geometryChanged, self._edited)
        connect(layer.attributeValueChanged, self._edited)
        connect(layer.attributeAdded, self._field_added)
        connect(layer.attributeDeleted, self._field_removed)
        connect(layer.beforeCommitChanges, self._committing)
        connect(layer.afterCommitChanges, self._committed)
        connect(layer.afterRollBack, self._rolled_back)
        connect(layer.willBeDeleted, self._gone)
        connect(stack.indexChanged, self._moved)

    # -- what the run does ------------------------------------------------------------------------------------
    def _added(self, fid):
        if not self.sealed:
            self.added.add(fid)

    def _removed(self, fid):
        if self.sealed:
            return
        if fid in self.added:
            self.added.discard(fid)
        else:
            self.removed.add(fid)
            self.edited.discard(fid)

    def _edited(self, fid, *_value):
        if not self.sealed and fid not in self.added:
            self.edited.add(fid)

    def _field_added(self, _index):
        if not self.sealed:
            self.fields_added += 1

    def _field_removed(self, _index):
        if not self.sealed:
            self.fields_removed += 1

    # -- what ends the right to take it back --------------------------------------------------------------
    def _committing(self, *_stop):
        self._at_commit = self.state()          # the save empties the stack: look before it does

    def _committed(self):
        if self.saved or self.discarded:
            return
        self.dead = True
        if self._at_commit != "undone":          # changes the user had undone were not saved
            self.saved = True
        self.changed.emit()

    def _rolled_back(self):
        if self.saved or self.discarded or self._at_commit == "undone":
            return
        self.discarded = self.dead = True
        self.changed.emit()

    def _gone(self):
        self.dead = True
        self.changed.emit()

    def _moved(self, index):
        if not self.sealed:
            # the index not growing while commands are pushed: a command was merged into an earlier one, maybe
            # the user's own. It cannot be taken back alone.
            if index <= self._seen_index:
                self.dead = True
            self._seen_index = index
            return
        if index != self.after_index:
            self.dead = True
        self.changed.emit()

    # -- questions -----------------------------------------------------------------------------------------
    def touched(self):
        return bool(self.added or self.removed or self.edited or self.fields_added or self.fields_removed)

    def seal(self):
        self.sealed = True
        layer = safe.layer(self.lid)
        if layer is None:
            self.dead = True
            return
        stack = layer.undoStack()
        self.after_index, self.after_count = stack.index(), stack.count()
        if self.after_index > self.before_index:
            self.top = sip.unwrapinstance(stack.command(self.after_index - 1))

    def can(self):
        if self.dead or not self.sealed or self.top is None:
            return False
        layer = safe.layer(self.lid)
        if layer is None or not layer.isEditable():
            return False
        stack = layer.undoStack()
        return (stack.index() == self.after_index and stack.count() == self.after_count
                and sip.unwrapinstance(stack.command(self.after_index - 1)) == self.top)

    def state(self):
        """Where the run's changes are now: "unsaved", "saved", "discarded", "undone" (by any undo) or "partly"."""
        if self.saved:
            return "saved"
        if self.discarded:
            return "discarded"
        if self._at_commit == "undone":
            return "undone"
        layer = safe.layer(self.lid)
        if layer is None or self.top is None:
            return "unsaved"
        stack = layer.undoStack()
        if (stack.index() <= self.before_index or stack.count() < self.after_index
                or sip.unwrapinstance(stack.command(self.after_index - 1)) != self.top):
            return "undone"
        return "partly" if stack.index() < self.after_index else "unsaved"


class Token(QObject):
    """What a run changed. ``changed`` is emitted when what may be said about it changes."""

    changed = pyqtSignal()

    def __init__(self, watches=()):
        super().__init__()
        self.watches = []
        for layer in watches:
            watch = _Watch(layer, self)
            watch.changed.connect(self._relay)
            self.watches.append(watch)

    def _relay(self):
        self.changed.emit()

    def touched(self):
        return [w for w in self.watches if w.touched()]


def mark(layer_ids):
    """Before a run. -> token"""
    layers = []
    for lid in dict.fromkeys(layer_ids or ()):
        layer = safe.layer(lid)
        if layer is not None and hasattr(layer, "undoStack"):
            layers.append(layer)
    return Token(layers)


def seal(token):
    """After the run: from now on, whatever happens to the layers is not the run's."""
    for watch in token.watches if token is not None else ():
        if not watch.sealed:
            watch.seal()
            if not watch.touched():
                watch.conns.close()


def can(token):
    if token is None:
        return False
    touched = token.touched()
    return bool(touched) and all(w.can() for w in touched)


def undo(token):
    """-> how many layers were taken back"""
    if not can(token):
        return 0
    done = 0
    for watch in token.touched():
        layer = safe.layer(watch.lid)
        stack = layer.undoStack()
        watch.dead = True
        while stack.index() > watch.before_index:
            stack.undo()
        layer.triggerRepaint()
        done += 1
    token.changed.emit()
    return done


def report(token):
    """-> one dict for each layer the run changed: lid, name, edited, added, removed, fields_added,
    fields_removed, state (see _Watch.state) and had_edits (unsaved before the run)."""
    out = []
    for w in token.touched() if token is not None else ():
        layer = safe.layer(w.lid)
        out.append({"lid": w.lid, "name": layer.name() if layer is not None else w.name, "edited": len(w.edited),
                    "added": len(w.added), "removed": len(w.removed), "fields_added": w.fields_added,
                    "fields_removed": w.fields_removed, "state": w.state(), "had_edits": w.was_modified,
                    "gone": layer is None})
    return out


def save(token):
    """Saves the edits of the layers the run changed (all their unsaved edits). -> "" or what went wrong."""
    errors = []
    for watch in token.touched() if token is not None else ():
        layer = safe.layer(watch.lid)
        if layer is None or not layer.isEditable() or watch.state() not in ("unsaved", "partly"):
            continue
        if not layer.commitChanges(False):
            errors += [str(e) for e in layer.commitErrors()]
    return "\n".join(errors)


def release(token):
    """Stops watching. Safe to call twice."""
    for watch in token.watches if token is not None else ():
        watch.conns.close()
