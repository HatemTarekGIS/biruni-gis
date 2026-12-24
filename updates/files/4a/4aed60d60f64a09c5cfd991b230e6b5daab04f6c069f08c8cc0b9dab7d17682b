"""Open a dialog and let go of it afterwards; keep its buttons on the screen and Enter on the right one."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QGuiApplication
from qgis.PyQt.QtWidgets import QFrame, QPushButton, QScrollArea, QStyle, QVBoxLayout, QWidget

from .safe import alive

TITLE_BAR = 48          # what the window frame takes of the screen's free height


def run_dialog(dlg):
    """``exec()`` the dialog, then let it go when the caller lets go of it.

    A dialog with the main window as its parent lives until Biruni closes when nobody deletes it: every opening
    costs memory. After exec() the dialog loses its parent, so it belongs to Python and is deleted as soon as the
    caller's last reference to it goes. Not deleteLater(): any later event loop before the caller has read the
    values (a "save the current project?" question, another message box) would delete the dialog under the caller
    ("wrapped C/C++ object ... has been deleted"). Only for a dialog that is made, shown once and forgotten - not for
    one that is returned, stored or shown again."""
    try:
        return dlg.exec()
    finally:
        try:
            dlg.setParent(None)
        except RuntimeError:     # already deleted by something else: nothing left to let go of
            pass


def only_primary(dlg, primary=None):
    """Enter presses ``primary`` and no other button; with no ``primary`` it presses nothing."""
    for b in dlg.findChildren(QPushButton):
        b.setAutoDefault(False)
        b.setDefault(False)
    if primary is not None:
        primary.setAutoDefault(True)
        primary.setDefault(True)


def screen_room(widget):
    """The height a window may have on its screen."""
    screen = widget.screen() or QGuiApplication.primaryScreen()
    return screen.availableGeometry().height() - TITLE_BAR


def fit_screen(dlg):
    """A window taller than the screen (a laptop with Windows scaling) gets a body that scrolls, so that the last row
    of its layout, the buttons, stays in view. A window that fits is not touched. -> True when it was changed."""
    lay = dlg.layout()
    if lay is None or lay.count() < 2:
        return False
    lay.activate()
    width = max(dlg.width() if dlg.testAttribute(Qt.WidgetAttribute.WA_Resized) else dlg.sizeHint().width(),
                dlg.minimumWidth())
    need = lay.totalMinimumSize().height()
    if lay.hasHeightForWidth():
        need = max(need, lay.totalHeightForWidth(width))
    room = screen_room(dlg)
    if need <= room:
        return False
    margins, spacing = lay.contentsMargins(), lay.spacing()
    last = lay.takeAt(lay.count() - 1)
    body = QWidget()
    body.setObjectName("PlainBody")
    body.setLayout(lay)                 # Qt moves the layout, and the widgets in it, to the new parent
    area = QScrollArea()
    area.setObjectName("Plain")
    area.setProperty("biruniFit", True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidgetResizable(True)
    area.setWidget(body)
    area.viewport().setAutoFillBackground(False)
    body.setAutoFillBackground(False)
    bar = area.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
    area.setMinimumWidth(body.minimumSizeHint().width() + bar)
    outer = QVBoxLayout(dlg)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(spacing if spacing >= 0 else 6)
    outer.addWidget(area, 1)
    if last.widget() is not None:
        foot = QVBoxLayout()
        side = 0 if last.widget().objectName() == "KitFooter" else 1
        foot.setContentsMargins(margins.left() * side, 0, margins.right() * side, margins.bottom() * side)
        foot.addWidget(last.widget())
        outer.addLayout(foot)
    else:
        row = last.layout()
        row.setParent(None)
        row.setContentsMargins(margins.left(), 0, margins.right(), margins.bottom())
        outer.addLayout(row)
    dlg.setMinimumHeight(0)
    dlg.resize(max(width, dlg.minimumSizeHint().width()), room)
    return True


def keep_one(owner, attr, dlg):
    """Keep a window that stays open beside the map; the one kept before it is freed once it has been closed."""
    old = getattr(owner, attr, None)
    if old is not None and old is not dlg and alive(old) and not old.isVisible():
        old.deleteLater()
    setattr(owner, attr, dlg)
