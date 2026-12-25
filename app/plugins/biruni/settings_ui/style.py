"""The window's style sheet, from the theme's colours (lane A). Nothing names left or right: Qt mirrors the layouts."""
from ..project_ui.base import extra_qss
from ..ui_kit.numbers import plain_qss
from ..ui_kit.qss import kit_qss


def sheet(t, root):
    r = f"#{root}"
    return kit_qss(t, root) + extra_qss(t, root) + plain_qss(r) + f"""
{r} {{ background: {t['base']}; }}
{r} QFrame#SHead {{ background: {t['panel']}; border: none; border-bottom: 1px solid {t['brass']}; }}
{r} QLabel#SHeadTitle {{ font-size: 13pt; font-weight: 700; color: {t['text']}; }}
{r} QWidget#SBody, {r} QScrollArea#SScroll, {r} QWidget#SContent {{ background: {t['base']}; border: none; }}
{r} QListWidget#SNav {{ background: {t['alt_base']}; border: none; border-radius: 0; padding: 8px 6px; outline: 0; }}
{r} QListWidget#SNav::item {{ padding: 7px 6px; border-radius: 6px; margin-bottom: 2px; color: {t['text']}; }}
{r} QListWidget#SNav::item:hover {{ background: {t['hover']}; }}
{r} QListWidget#SNav::item:selected {{ background: {t['accent_soft']}; color: {t['text']}; font-weight: 600; }}
{r} QFrame#SRule {{ background: {t['border']}; border: none; max-height: 1px; min-height: 1px; }}
{r} QFrame#SSide {{ background: {t['border']}; border: none; max-width: 1px; min-width: 1px; }}
{r} QLabel#SPage {{ font-size: 12pt; font-weight: 700; color: {t['text']}; }}
{r} QLabel#SGroup {{ font-weight: 700; color: {t['brass_text']}; }}
{r} QFrame#SRow {{ background: transparent; border: none; border-bottom: 1px solid {t['border']}; }}
{r} QFrame#SRow[found="true"] {{ background: {t['accent_soft']}; }}
{r} QLabel#RowName {{ font-weight: 600; color: {t['text']}; }}
{r} QLabel#Effect {{ color: {t['brass_text']}; }}
{r} QLabel#Problem {{ color: {t['warning']}; }}
{r} QLabel#Badge {{ color: {t['text_dim']}; border: 1px solid {t['border']}; border-radius: 9px; padding: 1px 8px; }}
{r} QFrame#ChangedDot {{ background: {t['brass']}; border: none; border-radius: 4px; }}
{r} QPushButton#Link {{ background: transparent; border: 1px solid transparent; color: {t['accent']}; padding: 1px 2px;
    min-height: 0; }}
{r} QPushButton#Link:hover {{ text-decoration: underline; background: transparent; }}
{r} QPushButton#Link:focus {{ border-color: {t['accent']}; border-radius: 4px; }}
{r} QFrame#SNote {{ border: 1px solid {t['info']}; border-radius: 8px; background: {t['info_soft']}; }}
{r} QFrame#SNote[level="warning"] {{ border-color: {t['warning']}; background: {t['warning_soft']}; }}
{r} QFrame#SNote QLabel {{ background: transparent; color: {t['text']}; }}
{r} QComboBox {{ min-height: 24px; }}
{r} QAbstractSpinBox {{ min-height: 24px; background: {t['base']}; color: {t['text']};
    border: 1px solid {t['control_border']}; border-radius: 4px; padding: 1px 6px; }}
{r} QAbstractSpinBox:focus {{ border: 2px solid {t['accent']}; padding: 0 5px; }}
{r} QAbstractSpinBox:disabled {{ background: {t['window']}; color: {t['text_disabled']}; border-color: {t['border']}; }}
{r} QLineEdit#SSearch {{ min-height: 22px; }}
"""
