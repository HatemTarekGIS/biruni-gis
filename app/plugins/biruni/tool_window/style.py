"""The look of the window: Biruni's colours on the engine's own skeleton. Every padding is symmetric, so right to left
needs no rule of its own. Combo boxes and spin boxes keep the style's drawing (a sheet would take their arrows)."""


def qss(t):
    r = "#QgsProcessingDialogBase"
    return f"""
{r} {{ background: {t['window']}; color: {t['text']}; }}
{r} QScrollArea {{ background: transparent; border: none; }}
{r} QScrollArea > QWidget > QWidget {{ background: transparent; }}

{r} QFrame#biruniHeader {{ background: transparent; border: none; border-bottom: 1px solid {t['brass']}; }}
{r} QLabel#biruniTitle {{ font-size: 13pt; font-weight: 700; color: {t['text']}; }}
{r} QLabel#biruniSubtitle {{ color: {t['text_dim']}; }}
{r} QTextBrowser#biruniHelp {{ background: {t['alt_base']}; border: 1px solid {t['border']}; border-radius: 8px;
    padding: 4px 6px; }}
{r} QToolButton#biruniTool {{ background: transparent; border: 1px solid transparent; border-radius: 6px; padding: 4px; }}
{r} QToolButton#biruniTool:hover {{ background: {t['hover']}; }}
{r} QToolButton#biruniTool:focus {{ border-color: {t['accent']}; }}
{r} QToolButton#biruniTool::menu-indicator {{ image: none; width: 0; }}
{r} QPushButton#biruniLink {{ background: transparent; border: none; border-radius: 4px; color: {t['accent']};
    padding: 2px 4px; min-height: 16px; }}
{r} QPushButton#biruniLink:hover {{ background: {t['hover']}; }}
{r} QPushButton#biruniLink:focus {{ background: {t['accent_soft']}; }}

{r} QLabel#biruniSection {{ font-weight: 700; color: {t['brass_text']}; }}
{r} QFrame#biruniRule {{ background: {t['border']}; border: none; min-height: 1px; max-height: 1px; }}
{r} QWidget#biruniCheck, {r} QWidget#biruniNotes {{ background: transparent; }}
{r} QLabel#biruniSummary {{ color: {t['text_dim']}; }}

{r} QTabWidget::pane {{ border: none; border-top: 1px solid {t['border']}; }}
{r} QTabBar::tab {{ background: transparent; color: {t['text_dim']}; padding: 6px 14px; border: none;
    border-bottom: 2px solid transparent; }}
{r} QTabBar::tab:hover {{ color: {t['text']}; }}
{r} QTabBar::tab:selected {{ color: {t['text']}; font-weight: 600; border-bottom: 2px solid {t['accent']}; }}

{r} QPushButton {{ background: {t['button']}; color: {t['text']}; border: 1px solid {t['control_border']};
    border-radius: 6px; padding: 5px 9px; min-height: 18px; }}
{r} QPushButton:hover {{ background: {t['hover']}; }}
{r} QPushButton:pressed {{ background: {t['pressed']}; }}
{r} QPushButton:focus {{ border-color: {t['accent']}; }}
{r} QPushButton:disabled {{ background: {t['window']}; color: {t['text_disabled']}; border-color: {t['border']}; }}
{r} QPushButton[biruniPrimary="true"] {{ background: {t['accent']}; color: {t['accent_text']};
    border-color: {t['accent']}; font-weight: 700; padding: 5px 22px; }}
{r} QPushButton[biruniPrimary="true"]:hover {{ background: {t['accent_hover']}; border-color: {t['accent_hover']}; }}
{r} QPushButton[biruniPrimary="true"]:disabled {{ background: {t['mid']}; color: {t['text_disabled']};
    border-color: {t['mid']}; }}

{r} QLineEdit, {r} QPlainTextEdit {{ background: {t['base']}; color: {t['text']};
    border: 1px solid {t['control_border']}; border-radius: 6px; padding: 3px 6px; }}
{r} QLineEdit:focus, {r} QPlainTextEdit:focus {{ border-color: {t['accent']}; }}
{r} QLineEdit:disabled {{ background: {t['window']}; color: {t['text_disabled']}; border-color: {t['border']}; }}
{r} QAbstractSpinBox QLineEdit, {r} QComboBox QLineEdit {{ border: none; background: transparent; padding: 0; }}
{r} QTextBrowser#txtLog {{ background: {t['alt_base']}; border: 1px solid {t['border']}; border-radius: 8px;
    padding: 6px 8px; }}

{r} QLabel#lblProgress {{ color: {t['text_dim']}; }}
{r} QProgressBar {{ background: {t['hover']}; border: none; border-radius: 4px; text-align: center; color: {t['text']};
    min-height: 14px; max-height: 14px; }}
{r} QProgressBar::chunk {{ background: {t['accent_soft']}; border-radius: 4px; }}

{r} QFrame#biruniCard {{ background: {t['accent_soft']}; border: 1px solid {t['accent']}; border-radius: 8px; }}
{r} QLabel#biruniBig {{ font-size: 12pt; font-weight: 700; color: {t['text']}; }}
{r} QLabel#biruniDim {{ color: {t['text_dim']}; }}
"""
