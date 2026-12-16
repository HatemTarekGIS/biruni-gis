"""The panel's own undo: style XML strings per layer id (symbology, labels and rendering only), kept as text."""
from collections import OrderedDict, deque

from qgis.core import QgsMapLayer, QgsReadWriteContext
from qgis.PyQt.QtXml import QDomDocument

SC = QgsMapLayer.StyleCategory
CATEGORIES = SC.Symbology | SC.Labeling | SC.Rendering
COPY_CATEGORIES = SC.Symbology | SC.Labeling
STEPS = 30                   # per layer
STEP_BYTES = 2_000_000       # a bigger snapshot is not kept
TOTAL_BYTES = 20_000_000


def export(layer, categories=CATEGORIES):
    """The style of a layer as XML text, or None when it cannot be exported."""
    doc = QDomDocument("qgis")
    root = doc.createElement("qgis")
    doc.appendChild(root)
    try:
        layer.exportNamedStyle(doc, QgsReadWriteContext(), categories)
    except (RuntimeError, TypeError):
        return None
    return doc.toString()


def load(layer, xml, categories=CATEGORIES):
    """Put XML text from ``export`` back on a layer. -> (ok, message)."""
    doc = QDomDocument()
    ok = doc.setContent(xml)
    if not ok:
        return False, "the saved style could not be read"
    done, message = layer.importNamedStyle(doc, categories)
    return bool(done), message or ""


class UndoStore:
    """Plain text steps. ``push`` before a change, ``pop`` to take the last one back."""

    def __init__(self, steps=STEPS, step_bytes=STEP_BYTES, total_bytes=TOTAL_BYTES):
        self._steps = steps
        self._step_bytes = step_bytes
        self._total_bytes = total_bytes
        self._by_layer = {}
        self._order = deque()          # layer ids, oldest step first, one entry per step
        self._bytes = 0
        self.skipped = 0               # snapshots that were too big

    def push(self, layer):
        """Save the layer's style. -> "ok", or "big" when the snapshot is over the size limit (nothing is kept)."""
        xml = export(layer)
        if xml is None:
            return "none"
        size = len(xml.encode("utf-8"))
        if size > self._step_bytes:
            self.skipped += 1
            return "big"
        lid = layer.id()
        stack = self._by_layer.setdefault(lid, deque())
        if stack and stack[-1] == xml:
            return "ok"
        stack.append(xml)
        self._order.append(lid)
        self._bytes += size
        while len(stack) > self._steps:
            self._drop_oldest(lid)
        while self._bytes > self._total_bytes and self._order:
            self._drop_oldest(self._order[0])
        return "ok"

    def _drop_oldest(self, lid):
        stack = self._by_layer.get(lid)
        if not stack:
            return
        old = stack.popleft()
        self._bytes -= len(old.encode("utf-8"))
        try:
            self._order.remove(lid)
        except ValueError:
            pass
        if not stack:
            self._by_layer.pop(lid, None)

    def depth(self, lid):
        return len(self._by_layer.get(lid) or ())

    def pop(self, lid):
        stack = self._by_layer.get(lid)
        if not stack:
            return None
        xml = stack.pop()
        self._bytes -= len(xml.encode("utf-8"))
        for i in range(len(self._order) - 1, -1, -1):
            if self._order[i] == lid:
                del self._order[i]
                break
        if not stack:
            self._by_layer.pop(lid, None)
        return xml

    def forget(self, lid):
        stack = self._by_layer.pop(lid, None)
        if stack:
            self._bytes -= sum(len(x.encode("utf-8")) for x in stack)
            self._order = deque(i for i in self._order if i != lid)

    def clear(self):
        self._by_layer.clear()
        self._order.clear()
        self._bytes = 0

    def total_bytes(self):
        return self._bytes

    def layers(self):
        return list(self._by_layer)
