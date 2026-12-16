"""The kit's stylesheet: widgets.panel_qss plus the rules of the kit's own parts.

Chip, Segmented, Slot, PictureCard, Banner and CountBar are painted from the tokens (a stylesheet cannot mirror a
rounded corner or a bar for right to left), so what is here styles the plain parts around them: buttons, inputs,
headers, rows, state pages. Every padding is symmetric; nothing names left or right."""
from ..widgets import panel_qss


def kit_qss(t, root):
    r = f"#{root}"
    return panel_qss(t, root) + f"""
{r} QWidget#KitBody {{ background: {t['window']}; }}
{r} QScrollArea#KitScroll {{ background: {t['window']}; border: none; }}
{r} QFrame#KitHeader {{ background: {t['panel']}; border: none; border-bottom: 1px solid {t['border']}; }}
{r} QFrame#KitFooter {{ background: {t['panel']}; border: none; border-top: 1px solid {t['border']}; }}
{r} QFrame#KitTile {{ background: {t['hover']}; border: none; border-radius: 6px; }}
{r} QLabel#KitTitle {{ font-weight: 700; color: {t['text']}; }}
{r} QLabel#Section {{ font-weight: 700; color: {t['brass_text']}; }}
{r} QLabel#Caption {{ color: {t['caption']}; font-size: 8pt; }}
{r} QLabel#StateTitle {{ font-weight: 700; color: {t['text']}; }}
{r} QLabel#StateHint {{ color: {t['text_dim']}; }}
{r} QLabel#SentenceWord {{ color: {t['text']}; }}
{r} QFrame#Rule {{ background: {t['border']}; border: none; max-height: 1px; min-height: 1px; }}

{r} QPushButton#Primary {{ border: 2px solid transparent; padding: 5px 12px; }}
{r} QPushButton#Primary:focus {{ border-color: {t['text']}; }}
{r} QPushButton#Secondary {{ background: {t['button']}; color: {t['text']}; border: 1px solid {t['control_border']};
    border-radius: 6px; padding: 6px 13px; }}
{r} QPushButton#Secondary:hover {{ background: {t['hover']}; }}
{r} QPushButton#Secondary:pressed {{ background: {t['pressed']}; }}
{r} QPushButton#Secondary:focus {{ border: 2px solid {t['accent']}; padding: 5px 12px; }}
{r} QPushButton#Secondary:disabled {{ background: {t['window']}; color: {t['text_disabled']};
    border: 1px solid {t['border']}; }}
{r} QToolButton#Flat:focus {{ background: {t['hover']}; border: 2px solid {t['accent']}; padding: 1px; }}
{r} QToolButton#Flat:checked {{ background: {t['accent_soft']}; }}

{r} QLineEdit {{ background: {t['base']}; color: {t['text']}; border: 1px solid {t['control_border']};
    border-radius: 4px; padding: 4px 8px; selection-background-color: {t['highlight']};
    selection-color: {t['highlight_text']}; }}
{r} QLineEdit:hover {{ border-color: {t['text_dim']}; }}
{r} QLineEdit:focus {{ border: 2px solid {t['accent']}; padding: 3px 7px; }}
{r} QLineEdit:disabled {{ background: {t['window']}; color: {t['text_disabled']}; border-color: {t['border']}; }}
{r} QAbstractSpinBox QLineEdit, {r} QComboBox QLineEdit {{ background: transparent; border: none; padding: 0; }}

{r} QFrame#Row {{ background: transparent; border: none; border-radius: 6px; }}
{r} QFrame#Row:hover {{ background: {t['hover']}; }}
{r} QFrame#Row[selected="true"] {{ background: {t['accent_soft']}; }}
"""
