"""The four states of a panel body: content, empty, loading, error."""
from qgis.PyQt.QtCore import QEvent, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QPainter, QPen
from qgis.PyQt.QtWidgets import QLabel, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from .. import icons
from ..i18n import tr
from . import tokens as tk
from .draw import StatusGlyph, Themed, smooth

CONTENT, EMPTY, LOADING, ERROR = "content", "empty", "loading", "error"


class Spinner(Themed, QWidget):
    """A ring with a moving arc. It turns only while it is shown and started: no timer runs when it is not."""

    STEP = 30

    def __init__(self, size=28, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._running = False
        self._timer = QTimer(self)
        self._timer.setInterval(70)
        self._timer.timeout.connect(self._tick)

    def start(self):
        self._running = True
        self._sync()

    def stop(self):
        self._running = False
        self._sync()

    def running(self):
        return self._timer.isActive()

    def _sync(self):
        if self._running and self.isVisible():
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
        self._angle = (self._angle + self.STEP) % 360
        self.update()

    def paintEvent(self, _event):
        t = self.tk()
        p = QPainter(self)
        smooth(p)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t["border"]), 2.5))
        p.drawEllipse(r)
        p.setPen(QPen(QColor(t["accent"]), 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(r, int(-self._angle * 16), int(-100 * 16))


def _centered(parent_layout, widget, stretch=0):
    parent_layout.addWidget(widget, stretch, Qt.AlignmentFlag.AlignHCenter)


class StateStack(QStackedWidget):
    """The body of a panel: your content, or an empty page (a drawing, a title, a hint, one button), a loading
    page (spinner, text, Cancel) or an error page (sign, text, Try again). ``act``, ``cancel`` and ``retry``
    are the three buttons."""

    act = pyqtSignal()
    cancel = pyqtSignal()
    retry = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._state = CONTENT
        self._icon_name = ""
        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.addWidget(self.content)
        self._empty_icon, self._empty_title, self._empty_hint, self._empty_btn = self._empty_page()
        self._spinner = Spinner(32)
        self._load_text, self._cancel_btn = self._loading_page()
        self._err_glyph = StatusGlyph("danger", 32)
        self._err_text, self._retry_btn = self._error_page()

    # -- pages ----------------------------------------------------------------------------------------------
    def _empty_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(8)
        col.addStretch(1)
        pic = QLabel()
        pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pic.setFixedHeight(48)
        col.addWidget(pic)
        title = QLabel()
        title.setObjectName("StateTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setWordWrap(True)
        col.addWidget(title)
        hint = QLabel()
        hint.setObjectName("StateHint")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        col.addWidget(hint)
        btn = QPushButton()
        btn.setObjectName("Primary")
        btn.clicked.connect(self._emit_act)
        _centered(col, btn)
        col.addStretch(2)
        self.addWidget(page)
        return pic, title, hint, btn

    def _emit_act(self, _checked=False):
        self.act.emit()

    def _emit_cancel(self, _checked=False):
        self.cancel.emit()

    def _emit_retry(self, _checked=False):
        self.retry.emit()

    def _loading_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(12)
        col.addStretch(1)
        _centered(col, self._spinner)
        text = QLabel()
        text.setObjectName("StateHint")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setWordWrap(True)
        col.addWidget(text)
        btn = QPushButton(tr("Cancel"))
        btn.setObjectName("Secondary")
        btn.clicked.connect(self._emit_cancel)
        _centered(col, btn)
        col.addStretch(2)
        self.addWidget(page)
        return text, btn

    def _error_page(self):
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(24, 24, 24, 24)
        col.setSpacing(12)
        col.addStretch(1)
        _centered(col, self._err_glyph)
        text = QLabel()
        text.setObjectName("StateHint")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setWordWrap(True)
        col.addWidget(text)
        btn = QPushButton(tr("Try again"))
        btn.setObjectName("Secondary")
        btn.clicked.connect(self._emit_retry)
        _centered(col, btn)
        col.addStretch(2)
        self.addWidget(page)
        return text, btn

    # -- the API --------------------------------------------------------------------------------------------
    def set_content(self, widget):
        self.content_layout.addWidget(widget)

    def state(self):
        return self._state

    def _go(self, state, index):
        self._state = state
        self._spinner.stop()
        self.setCurrentIndex(index)
        if state == LOADING:
            self._spinner.start()

    def show_content(self):
        self._go(CONTENT, 0)

    def show_empty(self, icon, title, hint="", button=""):
        self._icon_name = icon
        self._empty_title.setText(title)
        self._empty_hint.setText(hint)
        self._empty_hint.setVisible(bool(hint))
        self._empty_btn.setText(button)
        self._empty_btn.setVisible(bool(button))
        self._paint_icon()
        self._go(EMPTY, 1)

    def show_loading(self, text, cancelable=True):
        self._load_text.setText(text)
        self._cancel_btn.setVisible(cancelable)
        self._go(LOADING, 2)

    def show_error(self, text, retry=True):
        self._err_text.setText(text)
        self._retry_btn.setVisible(retry)
        self._go(ERROR, 3)

    def _paint_icon(self):
        if self._icon_name and self._empty_icon is not None:
            t = tk.ambient(self)
            self._empty_icon.setPixmap(icons.icon(self._icon_name, t["text_disabled"]).pixmap(
                QSize(40, 40), self.devicePixelRatioF()))

    def changeEvent(self, event):
        if event.type() == QEvent.Type.PaletteChange:
            self._paint_icon()
        super().changeEvent(event)
