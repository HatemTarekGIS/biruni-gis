"""A number box with a frame of ours and no arrows (the arrow keys and the wheel still step it).

Never ``ButtonSymbols.NoButtons`` together with a style sheet frame: on Windows the style then leaves the text one pixel
of width and the box looks empty. The arrows are taken off by the style sheet instead."""


def plain_qss(root):
    """The rule that takes the arrows off; ``root`` is the window's selector, with its ``#``."""
    return (f"{root} QAbstractSpinBox::up-button, {root} QAbstractSpinBox::down-button "
            "{ width: 0; height: 0; border: none; }\n")


def plain(spin):
    """The digits keep away from the frame."""
    spin.lineEdit().setTextMargins(6, 0, 6, 0)
    return spin


def squeezed(root):
    """The number boxes under ``root`` whose text has no room: [(accessible name, text width, box width)] (tests)."""
    from qgis.PyQt.QtWidgets import QAbstractSpinBox

    return [(s.accessibleName(), s.lineEdit().width(), s.width()) for s in root.findChildren(QAbstractSpinBox)
            if s.isVisible() and s.lineEdit() is not None and s.lineEdit().width() < s.width() * 0.6]
