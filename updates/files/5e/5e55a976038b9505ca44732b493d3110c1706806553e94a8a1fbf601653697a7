"""The list of columns left out of the dashboard as personal, which the user may correct."""
from qgis.PyQt.QtWidgets import QDialog, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget, QHBoxLayout

from ...i18n import tr
from ...ui_kit import tokens as tk
from ...ui_kit.chips import Chip
from ...ui_kit.flow import FlowLayout
from ...ui_kit.qss import kit_qss
from ...safe_text import shown as safe_shown

ROOT = "BiruniDesignerReview"


class ReviewDialog(QDialog):
    """Per layer, its columns as chips; a ticked chip is personal and stays out of every card, page and picture."""

    def __init__(self, plugin, infos, parent=None):
        super().__init__(parent)
        self.setObjectName(ROOT)
        self.setWindowTitle(tr("Personal fields"))
        self.resize(560, 460)
        self.setStyleSheet(kit_qss(tk.tokens(plugin), ROOT))
        self._chips = {}
        col = QVBoxLayout(self)
        intro = QLabel(tr("Ticked fields are treated as personal: they are never read, shown or published. Untick one that is not personal."))
        intro.setWordWrap(True)
        intro.setObjectName("Hint")
        col.addWidget(intro)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        for lid, inf in infos.items():
            head = QLabel(safe_shown(inf.get("title") or lid))
            head.setObjectName("Section")
            lay.addWidget(head)
            box = QWidget()
            flow = FlowLayout(box)
            flow.setContentsMargins(0, 0, 0, 0)
            self._chips[lid] = []
            for name, _kind, alias in inf.get("all", []):
                c = Chip(alias or name, checkable=True)
                c.setChecked(name in inf.get("personal", ()))
                c.setProperty("field", name)
                flow.addWidget(c)
                self._chips[lid].append(c)
            lay.addWidget(box)
        lay.addStretch(1)
        scroll.setWidget(host)
        col.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton(tr("Cancel"))
        cancel.setObjectName("Secondary")
        cancel.clicked.connect(self.reject)
        ok = QPushButton(tr("Apply"))
        ok.setObjectName("Primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        col.addLayout(row)

    def result(self):
        return {lid: {c.property("field") for c in chips if c.isChecked()} for lid, chips in self._chips.items()}
