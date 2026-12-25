"""The look of the merge window's own parts, from the theme's tokens, and the three line styles of the map."""
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor

from ...ui_kit.qss import kit_qss

HERE, THEIRS, BASE = "here", "copy", "base"
# (token of the colour, pen style, width): told apart by line style as well as by colour
LINES = {HERE: ("info", Qt.PenStyle.SolidLine, 2.6),
         THEIRS: ("amber", Qt.PenStyle.DashLine, 2.6),
         BASE: ("text_dim", Qt.PenStyle.DotLine, 2.2)}


def line_color(t, side):
    return QColor(t[LINES[side][0]])


def part_qss(t, root):
    """Cards, groups, tiles and choice buttons under the widget named ``root``."""
    r = f"#{root}"
    return f"""
{r} QFrame#Card {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; }}
{r} QFrame#Card[selected="true"] {{ border: 2px solid {t['accent']}; }}
{r} QFrame#Card QLabel {{ background: transparent; color: {t['text']}; }}
{r} QLabel#QuestionTitle {{ font-weight: 600; color: {t['text']}; }}
{r} QLabel#QuestionKey, {r} QFrame#Card QLabel#QuestionKey {{ color: {t['text_dim']}; }}
{r} QLabel#QuestionValue {{ color: {t['text']}; }}
{r} QLabel#QuestionNote, {r} QFrame#Card QLabel#QuestionNote {{ color: {t['text_dim']}; }}
{r} QLabel#GroupNote {{ color: {t['text_dim']}; }}
{r} QPushButton#Choice {{ background: {t['button']}; color: {t['text']}; border: 1px solid {t['control_border']};
    border-radius: 6px; padding: 4px 11px; }}
{r} QPushButton#Choice:hover {{ background: {t['hover']}; }}
{r} QPushButton#Choice:focus {{ border: 2px solid {t['accent']}; padding: 3px 10px; }}
{r} QPushButton#Choice:checked {{ background: {t['accent']}; color: {t['accent_text']}; border-color: {t['accent']};
    font-weight: 600; }}
{r} QPushButton#Choice:disabled {{ color: {t['text_disabled']}; border-color: {t['border']}; }}
{r} QPushButton#Choice:checked:disabled {{ background: {t['mid']}; color: {t['text']}; }}
{r} QPushButton#GroupHead {{ background: transparent; border: none; border-bottom: 1px solid {t['border']};
    color: {t['text']}; padding: 6px 2px; font-weight: 700; }}
{r} QPushButton#GroupHead:hover {{ background: {t['hover']}; }}
{r} QPushButton#GroupHead:focus {{ border-bottom: 2px solid {t['accent']}; }}
{r} QPushButton#Link {{ background: transparent; border: none; color: {t['accent']}; padding: 2px 4px;
    font-weight: 600; }}
{r} QPushButton#Link:focus {{ border: 1px solid {t['accent']}; border-radius: 4px; }}
{r} QPushButton#Link:disabled {{ color: {t['text_disabled']}; }}
{r} QPushButton#Tile {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; }}
{r} QPushButton#Tile:hover {{ background: {t['hover']}; border-color: {t['control_border']}; }}
{r} QPushButton#Tile:focus {{ border: 2px solid {t['accent']}; }}
{r} QPushButton#Tile QLabel {{ background: transparent; }}
{r} QLabel#TileNumber {{ font-size: 15pt; font-weight: 700; color: {t['text']}; }}
{r} QLabel#TileText {{ color: {t['text']}; }}
{r} QLabel#TileHint {{ color: {t['text_dim']}; font-size: 8pt; }}
{r} QLabel#Headline {{ font-weight: 700; color: {t['text']}; }}
{r} QLineEdit#Distance {{ background: {t['base']}; color: {t['text']}; border: 1px solid {t['control_border']};
    border-radius: 4px; padding: 2px 4px; }}
{r} QWidget#MergeBody, {r} QScrollArea#MergeScroll {{ background: transparent; border: none; }}
"""


def window_qss(t, root):
    return kit_qss(t, root) + part_qss(t, root)
