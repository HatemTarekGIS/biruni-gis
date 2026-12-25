"""Shared look for Biruni panels and dialogs: cards, primary buttons, hints.

Give the panel's root widget an objectName and call ``panel_qss(tokens, name)``
from its refresh_theme(); then use the objectNames below on child widgets."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QFormLayout, QFrame, QLabel, QRadioButton, QSizePolicy, QVBoxLayout


def panel_qss(t, root):
    r = f"#{root}"
    return f"""
{r} QFrame#Card {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; }}
{r} QLabel#Hint {{ color: {t['text_dim']}; }}
{r} QLabel#Key {{ color: {t['text_dim']}; }}
{r} QLabel#Value {{ font-weight: 600; color: {t['text']}; }}
{r} QLabel#Big {{ font-size: 12pt; font-weight: 700; color: {t['accent']}; }}
{r} QLabel#Title {{ font-size: 11pt; font-weight: 700; color: {t['text']}; }}
{r} QLabel#Error, {r} QLabel#PubMapWarning {{ color: {t['danger']}; }}
{r} QPushButton#Primary {{ background: {t['accent']}; color: {t['accent_text']}; border: none;
    border-radius: 6px; padding: 7px 14px; font-weight: 600; }}
{r} QPushButton#Primary:hover {{ background: {t['accent_hover']}; }}
{r} QPushButton#Primary:disabled {{ background: {t['mid']}; color: {t['text_disabled']}; }}
{r} QToolButton#Flat {{ border: none; padding: 3px; border-radius: 4px; }}
{r} QToolButton#Flat:hover {{ background: {t['hover']}; }}
"""


def set_qss(widget, qss):
    """setStyleSheet, unless the widget has this very text: Qt goes over every child again each time, and at start the
    same theme is applied twice (the engine resets the stylesheet of the program in between)."""
    if widget.styleSheet() != qss:
        widget.setStyleSheet(qss)


def rtl_labels(root):
    """In a right-to-left panel every label starts at the right, whatever its words are.

    Qt places a label by the direction of its own text, so a title such as "Google Drive" went to the left between
    Arabic titles. Centred labels, labels placed on purpose and left-to-right parts of a panel stay as they are."""
    side = Qt.AlignmentFlag
    for lab in ([root] if isinstance(root, QLabel) else root.findChildren(QLabel)):
        a = lab.alignment()
        if lab.isRightToLeft() and not a & (side.AlignRight | side.AlignHCenter | side.AlignJustify | side.AlignAbsolute):
            lab.setAlignment(side.AlignRight | side.AlignAbsolute | (a & side.AlignVertical_Mask))


def fit_rail(rail, least):
    """A list of sections at the side of a window: as wide as its longest name in this language, never scrolled
    sideways. Call it after the window's style sheet is set (the rows' padding counts)."""
    rail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    rail.ensurePolished()
    rail.setFixedWidth(max(least, rail.sizeHintForColumn(0) + 2 * rail.frameWidth() + 24))


def fit_narrow(root):
    """Lets a form live in a dock of any width: a label goes above its field when both do not fit, and a list or a tick
    box may be narrower than its longest text (the whole text is then in its tip) instead of pushing the form out of sight."""
    for form in root.findChildren(QFormLayout):
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    for box in root.findChildren(QComboBox):
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(8)
        box.setMinimumWidth(80)
    for lab in root.findChildren(QLabel):
        if lab.wordWrap():                  # a path has no place to wrap
            lab.setMinimumWidth(60)
    for b in root.findChildren(QCheckBox) + root.findChildren(QRadioButton):
        b.setMinimumWidth(60)
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if not b.toolTip():
            b.setToolTip(b.text())


def card(parent_layout=None):
    f = QFrame()
    f.setObjectName("Card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(6)
    if parent_layout is not None:
        parent_layout.addWidget(f)
    return f, lay


def hint(text):
    lab = QLabel(text)
    lab.setObjectName("Hint")
    lab.setWordWrap(True)
    return lab


def title(text):
    lab = QLabel(text)
    lab.setObjectName("Title")
    return lab
