"""Light / dark appearance.

A full QPalette makes every QGIS dialog follow the theme, Qt's colour-scheme
hint switches native title bars, and a small application stylesheet modernises
the window chrome (docks, menus, scrollbars, tooltips, status bar).
"""
from qgis.core import QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QGuiApplication, QPalette
from qgis.PyQt.QtWidgets import QApplication

MODES = ("system", "light", "dark")
SETTING = "biruni/theme"

TOKENS = {
    "light": {
        "window": "#F3F5F7", "base": "#FFFFFF", "alt_base": "#F6F8FA", "button": "#FAFBFC",
        "text": "#1E252B", "text_dim": "#5B6670", "text_disabled": "#A3ACB4", "placeholder": "#8A949D",
        "light": "#FFFFFF", "midlight": "#EEF1F4", "mid": "#C9D0D6", "dark": "#A9B2BA", "shadow": "#7D8790",
        "highlight": "#0E7C74", "highlight_text": "#FFFFFF",
        "accent": "#0E7C74", "accent_hover": "#0A635D", "accent_soft": "#E8F6F4", "accent_text": "#FFFFFF",
        "tooltip": "#1E252B", "tooltip_text": "#F3F5F7",
        "border": "#DDE2E7", "control_border": "#7D8790", "panel": "#FFFFFF", "ribbon": "#FFFFFF",
        "hover": "#EDF2F5", "pressed": "#E0E7EC", "icon": "#33414C", "icon_disabled": "#B5BDC4",
        "caption": "#66717B", "scroll": "#C5CDD4", "scroll_hover": "#A7B1BA", "menu": "#FFFFFF",
        "start_bg": "#F3F5F7", "card": "#FFFFFF", "card_hover": "#F4FAF9", "amber": "#C2410C",
        "brass": "#9A6E12", "brass_text": "#7A560C", "umber": "#4A3520", "parchment": "#F4EDDD",
        "warning": "#C2410C", "danger": "#B42318", "success": "#23763B", "info": "#1D5FA8",
        "warning_soft": "#FEF3E2", "danger_soft": "#FDE4E2", "success_soft": "#E7F5EC", "info_soft": "#E8F1FC",
    },
    "dark": {
        "window": "#1B1F24", "base": "#14171B", "alt_base": "#191D21", "button": "#262B31",
        "text": "#E4E8EC", "text_dim": "#A2ACB6", "text_disabled": "#5E6770", "placeholder": "#6F7983",
        "light": "#3A4047", "midlight": "#31363C", "mid": "#23272C", "dark": "#15181B", "shadow": "#0B0D0F",
        "highlight": "#0F857B", "highlight_text": "#FFFFFF",
        "accent": "#2CC5B4", "accent_hover": "#4FD6C7", "accent_soft": "#173A3B", "accent_text": "#0B1F1D",
        "tooltip": "#E4E8EC", "tooltip_text": "#14171B",
        "border": "#2E343B", "control_border": "#6F7983", "panel": "#20252B", "ribbon": "#20252B",
        "hover": "#2B3138", "pressed": "#353C44", "icon": "#D3D9DF", "icon_disabled": "#5A636C",
        "caption": "#8892A0", "scroll": "#3B434B", "scroll_hover": "#505A64", "menu": "#22272D",
        "start_bg": "#16191D", "card": "#20252B", "card_hover": "#252C33", "amber": "#FF8A3D",
        "brass": "#DDB25C", "brass_text": "#E6C27A", "umber": "#E8DFCE", "parchment": "#2A241B",
        "warning": "#FF8A3D", "danger": "#FF8A7A", "success": "#6CCB7A", "info": "#7DB7F0",
        "warning_soft": "#3B2412", "danger_soft": "#3A1717", "success_soft": "#16301F", "info_soft": "#152A43",
    },
}


def _dark_boxes(t):
    """An empty check box or radio button in dark: the style draws its frame from the window colour, so it
    vanished on a dark panel. Only the empty state is drawn here; the ticked one stays the style's own."""
    if t is not TOKENS["dark"]:
        return ""
    boxes = ("QCheckBox", "QGroupBox", "QAbstractItemView")

    def rule(widgets, state, radius, colour):
        names = ", ".join(f"{w}::indicator:unchecked{state}" for w in widgets)
        return (f"{names} {{ width: 13px; height: 13px; border: 1px solid {colour}; border-radius: {radius}px; "
                f"background: {t['base']}; }}\n")

    return "".join(rule(w, state, r, c) for w, r in ((boxes, 2), (("QRadioButton",), 7))
                   for state, c in (("", t["text_dim"]), (":disabled", t["text_disabled"])))


def app_qss(t):
    """Global chrome only - widget colours come from the palette so QGIS dialogs
    and custom widgets keep their native behaviour."""
    return _dark_boxes(t) + f"""
QMainWindow::separator {{ background: {t['border']}; width: 1px; height: 1px; }}
QMainWindow::separator:hover {{ background: {t['accent']}; }}
QDockWidget {{ font-weight: 600; }}
QDockWidget::title {{ background: {t['panel']}; padding: 6px 8px; border-bottom: 1px solid {t['border']}; }}
QStatusBar {{ background: {t['panel']}; border-top: 1px solid {t['border']}; }}
QStatusBar::item {{ border: none; }}
QMenu {{ background: {t['menu']}; border: 1px solid {t['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 28px 6px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: {t['hover']}; color: {t['text']}; }}
QMenu::item:disabled {{ color: {t['text_disabled']}; }}
QMenu::separator {{ height: 1px; background: {t['border']}; margin: 4px 8px; }}
QToolTip {{ background: {t['tooltip']}; color: {t['tooltip_text']}; border: 1px solid {t['tooltip']}; padding: 4px 6px; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t['scroll']}; min-height: 28px; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t['scroll']}; min-width: 28px; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:hover {{ background: {t['scroll_hover']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def system_is_dark():
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def build_palette(t):
    pal = QPalette()
    R = QPalette.ColorRole
    G = QPalette.ColorGroup

    def put(role, color, disabled=None):
        pal.setColor(G.All, role, QColor(color))
        if disabled:
            pal.setColor(G.Disabled, role, QColor(disabled))

    put(R.Window, t["window"])
    put(R.WindowText, t["text"], t["text_disabled"])
    put(R.Base, t["base"], t["window"])
    put(R.AlternateBase, t["alt_base"])
    put(R.Text, t["text"], t["text_disabled"])
    put(R.Button, t["button"])
    put(R.ButtonText, t["text"], t["text_disabled"])
    put(R.BrightText, "#FFFFFF")
    put(R.Light, t["light"])
    put(R.Midlight, t["midlight"])
    put(R.Mid, t["mid"])
    put(R.Dark, t["dark"])
    put(R.Shadow, t["shadow"])
    put(R.Highlight, t["highlight"], t["mid"])
    put(R.HighlightedText, t["highlight_text"], t["text_disabled"])
    put(R.Link, t["accent"])
    put(R.LinkVisited, t["accent"])
    put(R.ToolTipBase, t["tooltip"])
    put(R.ToolTipText, t["tooltip_text"])
    put(R.PlaceholderText, t["placeholder"])
    if hasattr(R, "Accent"):
        put(R.Accent, t["accent"])
    return pal


_ROLES = [r for r in QPalette.ColorRole if r.name not in ("NoRole", "NColorRoles")]
_GROUPS = (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled)


def migrate_widget_palettes(old, new):
    """Many QGIS widgets copy the application palette into their own (explicit)
    palette when created, so they would not follow a theme switch. Move every
    colour that still equals the previous theme's colour to the new one, and
    leave intentionally customised colours alone."""
    # only the colours the switch changes are looked at (comparing all of them for every widget
    # was most of the start-up time of the theme; re-applying the same theme changes none)
    moves = [(g, role, old.color(g, role), new.color(g, role)) for g in _GROUPS for role in _ROLES
             if old.color(g, role) != new.color(g, role)]
    if not moves:
        return
    for w in QApplication.allWidgets():
        if not w.testAttribute(Qt.WidgetAttribute.WA_SetPalette):
            continue
        pal = w.palette()
        changed = False
        for g, role, was, now in moves:
            if pal.color(g, role) == was:
                pal.setColor(g, role, now)
                changed = True
        if changed:
            w.setPalette(pal)


class ThemeManager:
    def __init__(self, main_window):
        self.mw = main_window
        self._listeners = []

    # -- state ---------------------------------------------------------
    def mode(self):
        m = QgsSettings().value(SETTING, "system")
        return m if m in MODES else "system"

    def is_dark(self):
        m = self.mode()
        return m == "dark" or (m == "system" and system_is_dark())

    def tokens(self):
        return TOKENS["dark" if self.is_dark() else "light"]

    def on_change(self, fn):
        self._listeners.append(fn)

    # -- apply ---------------------------------------------------------
    def apply(self):
        dark = self.is_dark()
        t = self.tokens()
        app = QApplication.instance()
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "setColorScheme"):
            hints.setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        old = app.palette()
        new = build_palette(t)
        qss = app_qss(t)
        # nothing to do when the same theme is applied again and QGIS did not reset the stylesheet
        # (re-polishing every widget is the costly part of a theme switch)
        if old == new and app.styleSheet() == qss:
            for fn in list(self._listeners):
                fn()
            return
        app.setPalette(new)
        migrate_widget_palettes(old, new)
        # Setting the application stylesheet re-polishes every widget, which is
        # what makes stylesheet-styled QGIS panels pick up the new palette.
        app.setStyleSheet(qss)
        if old != new:   # with the same colours this would only polish the whole window a second time
            ss = self.mw.styleSheet()
            marker = "/* biruni-theme */"
            self.mw.setStyleSheet(ss.replace(marker, "") if marker in ss else ss + marker)
        for fn in list(self._listeners):
            fn()

    def set_mode(self, mode):
        QgsSettings().setValue(SETTING, mode)
        self.apply()
