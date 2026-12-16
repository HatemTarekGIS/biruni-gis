"""Shows the HTML answer of a map service. The text has been through ``htmlclean.sanitize`` already; on top of that
this browser loads nothing (no picture, no style sheet, no frame), runs nothing, and opens an address only when the
user clicks it and only through ``links.open_url`` (http, https, mailto)."""
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QFrame, QTextBrowser

MAX_HEIGHT = 420


class SafeBrowser(QTextBrowser):
    open_link = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("IdentifyHtml")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QTextBrowser#IdentifyHtml { background: transparent; border: none; }")
        self.anchorClicked.connect(self._clicked)

    def loadResource(self, _type, _name):
        return None                         # nothing is ever loaded, from the network or from the disk

    def set_safe_html(self, safe_html, t):
        self.document().setDefaultStyleSheet(
            f"a {{ color: {t['accent']}; }} th {{ font-weight: 600; }} "
            f"table {{ border-width: 1px; border-style: solid; border-color: {t['border']}; }} "
            f"td, th {{ padding: 3px; }}")
        self.setHtml(safe_html)
        self._fit()

    def _clicked(self, url):
        self.open_link.emit(url.toString())

    def _fit(self):
        doc = self.document()
        doc.setTextWidth(max(60, self.viewport().width()))
        h = min(MAX_HEIGHT, int(doc.size().height()) + 6)
        if h != self.height():
            self.setFixedHeight(h)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
