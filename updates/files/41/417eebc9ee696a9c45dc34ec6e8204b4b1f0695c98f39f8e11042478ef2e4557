"""CountBar: how many features match, drawn as a graduated limb (the instrument motif), with Cancel while counting."""
import html

from qgis.PyQt.QtCore import QRectF, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import tr
from . import fmt
from .draw import Themed, smooth

LIMB_H = 16
IDLE, COUNTING, RESULT = "idle", "counting", "result"


class _Limb(Themed, QWidget):
    """A rule with ticks every 5 px (a long one every 50): filled to a fraction, or sweeping while counting."""

    SWEEP = 70

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fraction = 0.0
        self.open_end = False
        self.sweeping = False
        self.dim = False
        self._phase = 0
        self.setFixedHeight(LIMB_H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._timer = QTimer(self)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._tick)

    def set_sweeping(self, on):
        self.sweeping = on
        self._sync()
        self.update()

    def timer_active(self):
        return self._timer.isActive()

    def _sync(self):
        if self.sweeping and self.isVisible():
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._sync()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._sync()

    def _tick(self):
        self._phase = (self._phase + 12) % max(1, self.width() + 2 * self.SWEEP)
        self.update()

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        w = self.width()
        if self.isRightToLeft():
            p.translate(w, 0)
            p.scale(-1, 1)
        colour = QColor(t["text_disabled"] if self.dim else t["brass"])
        filled = round(w * self.fraction)
        p.setPen(Qt.PenStyle.NoPen)
        p.setOpacity(0.26)
        p.setBrush(colour)
        p.drawRect(QRectF(0, 13, w, 3))
        p.setOpacity(1)
        if not self.sweeping:
            p.drawRect(QRectF(0, 13, filled, 3))
            if self.open_end:       # more may come: the rest is dotted, not empty
                p.setOpacity(0.7)
                for x in range(filled + 3, w, 6):
                    p.drawRect(QRectF(x, 13, 2, 3))
        p.setPen(colour)
        centre = self._phase - self.SWEEP
        for x in range(0, w, 5):
            if self.sweeping:
                p.setOpacity(1.0 if abs(x - centre) < self.SWEEP / 2 else 0.3)
            else:
                p.setOpacity(1.0 if x <= filled else 0.35)
            p.drawLine(x, 2 if x % 50 == 0 else 7 if x % 10 == 0 else 10, x, 12)
        p.end()


class CountBar(QWidget):
    """``set_counting()`` while a count runs (a sweeping limb, Cancel shown); ``set_result(n, total, partial)``
    when it ends: "128 of 3,402 features match", "All 3,402 features", or "At least 5,000 so far" with a dotted end.
    ``cancel`` is emitted by the button. ``set_dim(True)`` greys the last good count (after an error)."""

    cancel = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = IDLE
        self._n = self._total = 0
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        self.label.setMinimumHeight(26)
        row.addWidget(self.label, 1)
        self.button = QPushButton(tr("Cancel"))
        self.button.setObjectName("Secondary")
        self.button.clicked.connect(self._cancel)
        self.button.hide()
        row.addWidget(self.button, 0, Qt.AlignmentFlag.AlignVCenter)
        col.addLayout(row)
        self.limb = _Limb()
        col.addWidget(self.limb)

    def state(self):
        return self._state

    def text(self):
        return self.label.text()

    def _cancel(self, _checked=False):
        self.cancel.emit()

    def set_counting(self):
        self._state = COUNTING
        self.label.setText(html.escape(tr("Counting…")))
        self.button.show()
        self.limb.dim = False
        self.label.setEnabled(True)
        self.limb.set_sweeping(True)

    def set_result(self, n, total, partial=False):
        self._state = RESULT
        self._n, self._total = n, total
        self.button.hide()
        self.limb.set_sweeping(False)
        self.limb.dim = False
        self.label.setEnabled(True)
        bold = {"n": f"<b>{fmt.count(n)}</b>", "total": fmt.count(total)}
        if partial:
            text = html.escape(tr("At least {n} so far")).format(**bold)
            self.limb.fraction = min(1.0, n / total) if total else 0.0
            self.limb.open_end = True
        else:
            template = "All {n} features" if n == total else "{n} of {total} features match"
            text = html.escape(tr(template)).format(**bold)
            self.limb.fraction = (n / total) if total else 0.0
            self.limb.open_end = False
        self.label.setText(text)
        self.limb.update()

    def set_dim(self, on):
        self.limb.dim = on
        self.label.setEnabled(not on)
        self.limb.update()
