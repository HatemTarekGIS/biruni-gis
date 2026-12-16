"""What a stylesheet cannot reach in the engine's windows, set when a window is first opened and again when the theme
changes: the help text of a tool (dark grey on dark), the grey bands in the list of functions, and the colours of the
code editors (white in dark windows), for which the engine gets two colour schemes of ours."""
from qgis.core import QgsSettings
from qgis.gui import QgsCodeEditorColorScheme, QgsGui
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QObject, Qt, QTimer
from qgis.PyQt.QtGui import QBrush, QColor, QPalette
from qgis.PyQt.QtWidgets import QApplication, QComboBox, QMessageBox, QTextBrowser, QTreeView, QWidget

from . import engine_pages, icons
from . import window_icons
from .i18n import tr
from .theme import TOKENS

SCHEME = "gui/codeEditor/colorScheme"
IDS = {"light": "biruni_light", "dark": "biruni_dark"}
HELP_INKS = ("#555555", "#666666")        # the engine's colours of a tool's help text
BOX_ICONS = {"Question": ("help-circle", "accent"), "Information": ("info-circle", "accent"),
             "Warning": ("alert-triangle", "warning"), "Critical": ("alert-octagon", "danger")}
INKS = tuple(QColor(t["text"]) for t in TOKENS.values())


def code_scheme(mode):
    t, role = TOKENS[mode], QgsCodeEditorColorScheme.ColorRole
    scheme = QgsCodeEditorColorScheme(IDS[mode], "Biruni - " + (tr("Dark") if mode == "dark" else tr("Light")))
    ink = {"Default": "text", "Identifier": "text", "Operator": "text", "Cursor": "text", "Keyword": "accent",
           "Class": "info", "Method": "info", "Decoration": "brass", "Number": "amber", "Comment": "text_dim",
           "CommentLine": "text_dim", "CommentBlock": "text_dim", "SingleQuote": "success", "DoubleQuote": "success",
           "TripleSingleQuote": "success", "TripleDoubleQuote": "success", "QuotedOperator": "text",
           "QuotedIdentifier": "brass", "Tag": "accent", "UnknownTag": "danger", "Background": "base",
           "CaretLine": "alt_base", "MarginBackground": "window", "MarginForeground": "text_dim",
           "SelectionBackground": "highlight", "SelectionForeground": "highlight_text",
           "MatchedBraceBackground": "accent_soft", "MatchedBraceForeground": "accent", "Edge": "border", "Fold": "window",
           "Error": "danger", "ErrorBackground": "danger_soft", "FoldIconForeground": "text_dim", "FoldIconHalo": "window",
           "IndentationGuide": "border", "SearchMatchBackground": "warning_soft"}
    for name, token in ink.items():
        if hasattr(role, name):
            scheme.setColor(getattr(role, name), QColor(t[token]))
    return scheme


class WindowLook(QObject):
    def __init__(self, plugin):
        super().__init__(plugin.iface.mainWindow())
        self.plugin, self.main = plugin, plugin.iface.mainWindow()
        self.later = QTimer(self, singleShot=True, interval=0)
        self.later.timeout.connect(self.again)
        for mode in IDS:
            QgsGui.codeEditorColorSchemeRegistry().addColorScheme(code_scheme(mode))
        QApplication.instance().focusWindowChanged.connect(self.on_window)
        plugin.theme.on_change(self.refresh)
        self.refresh()

    def refresh(self):
        s = QgsSettings()
        if str(s.value(SCHEME, "") or "default") in ("default", *IDS.values()):      # a choice of the user's own stays
            s.setValue(SCHEME, IDS["dark" if self.plugin.theme.is_dark() else "light"])
        for w in QApplication.topLevelWidgets():
            if w.windowHandle() is not None and w.windowHandle().property("biruniLook"):
                self.dress(w)
        window_icons.refresh(self, self.main, self.plugin.theme)

    def on_window(self, win):
        """`win`: the QWindow that got the focus, once per window."""
        if win is None or win.property("biruniLook"):
            return
        win.setProperty("biruniLook", True)
        w = QWidget.find(int(win.winId()))
        if w is not None and w is not self.main and not type(w).__module__.startswith("biruni"):
            self.dress(w)

    def dress(self, window):
        t = self.plugin.theme.tokens()
        engine_pages.tidy(window, self.later.start)
        self.mark(window, t)
        window.setWindowIcon(QApplication.windowIcon())      # two windows of the engine bring an icon of their own
        window_icons.dress(window, self.plugin.theme)
        for view in window.findChildren(QTextBrowser, "textShortHelp"):
            self.ink_help(view, t)
        for tree in window.findChildren(QTreeView, "mExpressionTreeView"):
            model = tree.model()
            for row in range(model.rowCount()):
                index = model.index(row, 0)
                if index.data(Qt.ItemDataRole.BackgroundRole) is not None:
                    model.setData(index, QBrush(QColor(t["hover"])), Qt.ItemDataRole.BackgroundRole)
                    model.setData(index, QBrush(QColor(t["text"])), Qt.ItemDataRole.ForegroundRole)

        self.ink_pickers(window, t)

    @staticmethod
    def mark(box, t):
        """Windows' own blue and red signs in a question or a message become ours."""
        if not isinstance(box, QMessageBox):
            return
        kind = box.property("biruniKind") or BOX_ICONS.get(box.icon().name)
        if kind:
            box.setProperty("biruniKind", list(kind))
            box.setIconPixmap(icons.icon(kind[0], t[kind[1]]).pixmap(36, 36))

    def ink_pickers(self, window, t):
        """The box that picks a feature writes the feature's name in plain black, each time one is chosen."""
        for combo in window.findChildren(QComboBox):
            edit = combo.lineEdit()
            if edit is None or edit.palette().color(QPalette.ColorRole.Text) not in (QColor("#000000"), *INKS):
                continue
            if not edit.property("biruniInk"):
                edit.setProperty("biruniInk", True)
                edit.textChanged.connect(self.later.start)
            p = edit.palette()
            p.setColor(QPalette.ColorRole.Text, QColor(t["text"]))
            edit.setPalette(p)

    def again(self):
        for w in QApplication.topLevelWidgets():
            if w.isVisible() and w.windowHandle() is not None and w.windowHandle().property("biruniLook") and w is not self.main:
                self.ink_pickers(w, self.plugin.theme.tokens())
                engine_pages.tidy(w)

    @staticmethod
    def ink_help(view, t):
        html, ink = view.toHtml(), t["text"].lower()
        new = html
        for was in (*HELP_INKS, *(c.name() for c in INKS)):
            new = new.replace("color:" + was, "color:" + ink)
        if new != html:
            view.document().setDefaultStyleSheet("")
            view.setHtml(new)

    def remove(self):
        listeners = self.plugin.theme._listeners
        if self.refresh in listeners:
            listeners.remove(self.refresh)
        QApplication.instance().focusWindowChanged.disconnect(self.on_window)
        s = QgsSettings()
        if s.value(SCHEME, "") in IDS.values():
            s.setValue(SCHEME, "default")
        for scheme_id in IDS.values():
            QgsGui.codeEditorColorSchemeRegistry().removeColorScheme(scheme_id)
        if not sip.isdeleted(self):
            self.deleteLater()


def install(plugin):
    return WindowLook(plugin).remove
