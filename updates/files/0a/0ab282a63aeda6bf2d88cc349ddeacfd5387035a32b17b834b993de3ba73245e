"""Display-only widgets shared by engine and application menus."""
from dataclasses import dataclass
import re

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QPainter
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget, QWidgetAction

from .. import i18n, theme
from ..astrolabe.disc import BRASS


@dataclass(frozen=True)
class PlateFacts:
    glyph: str
    title: str
    parts: tuple = ()
    fraction: float | None = None
    caption: str = ""
    second_caption: str = ""
    problems: tuple = ()


def colours(manager):
    tokens = dict(theme.TOKENS["light"])
    if manager:
        tokens.update(manager.tokens())
    dark = tokens["menu"] == theme.TOKENS["dark"]["menu"]
    tokens.setdefault("brass", BRASS["dark" if dark else "light"])
    tokens.setdefault("plate", tokens["window" if dark else "alt_base"])
    return tokens


def isolate(value):
    return f"\u2066{value}\u2069"


def isolate_codes(text):
    return re.sub(r"(?:[A-Z]+:)?\d+(?:[.,:]\d+)*|[A-Za-z]:[\\/][^\n]+", r"⁦\g<0>⁩", text)


class Limb(QWidget):
    def __init__(self, fraction, brass):
        super().__init__()
        self.fraction = fraction
        self.brass = brass
        self.setFixedHeight(16)

    def paintEvent(self, event):
        painter = QPainter(self)
        width = self.width()
        if self.isRightToLeft():
            painter.translate(width, 0)
            painter.scale(-1, 1)
        filled = round(width * self.fraction)
        colour = QColor(self.brass)
        painter.setOpacity(0.26)
        painter.fillRect(0, 13, width, 3, colour)
        painter.setOpacity(1)
        painter.fillRect(0, 13, filled, 3, colour)
        painter.setPen(colour)
        for tick in range(0, width, 5):
            painter.setOpacity(1 if tick <= filled else 0.35)
            painter.drawLine(tick, 2 if tick % 50 == 0 else 7 if tick % 10 == 0 else 10, tick, 12)
        painter.end()


def display(menu, widget):
    action = QWidgetAction(menu)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    action.setDefaultWidget(widget)
    action.setEnabled(False)    # skipped by the keyboard
    menu.addAction(action)
    widget.setEnabled(True)     # but not drawn as switched off: the glyph would turn grey


class ElidedLabel(QLabel):
    def __init__(self, text, width):
        super().__init__()
        self.full_text = text
        self.setMaximumWidth(width)
        self.setToolTip(text)
        self.setAccessibleName(text)

    def sizeHint(self):
        # of the whole text: a hint of the shortened one would shrink the label again and again
        hint = super().sizeHint()
        hint.setWidth(min(self.maximumWidth(), self.fontMetrics().horizontalAdvance(self.full_text) + 4))
        return hint

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideMiddle, self.width()))


def label(text, colour, size, width=None, bold=False):
    widget = ElidedLabel(text, width) if width else QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setStyleSheet(f"color:{colour};font-size:{size}px;font-weight:{600 if bold else 400};")
    if i18n.is_rtl():    # a Latin name would otherwise drift to the far side of its space
        widget.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute | Qt.AlignmentFlag.AlignVCenter)
    widget.setText(text)
    return widget


class PlateHeader(QWidget):
    def __init__(self, menu, facts, colours, compact, glyphs):
        super().__init__(menu)
        title, detail, glyph = facts.title, " · ".join(facts.parts), facts.glyph
        fraction, caption = facts.fraction, facts.caption
        if glyph == "folder":
            menu.setAccessibleName(f"{title}: {caption}")
        else:
            menu.setAccessibleName(f"{title}: {detail}. {caption}")
        if compact and glyph in ("folder", "stack"):
            title = menu.accessibleName()
        widget = self
        widget.setObjectName("biruniPlate")
        widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        widget.setStyleSheet(f"#biruniPlate {{background:{colours['plate']};}}")
        if fraction is None:
            widget.setMinimumWidth(374)
        else:
            widget.setFixedWidth(374)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(14, 4 if compact else 10, 14, 4 if compact else 8)
        layout.setSpacing(3)
        row = QHBoxLayout()
        row.setSpacing(10)
        ring = QLabel()
        size = 30 if compact else 34
        ring.setFixedSize(size, size)
        ring.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ring.setStyleSheet(f"border:1px solid {colours['brass']};border-radius:{size // 2}px;")
        ring.setPixmap(glyphs[glyph])
        row.addWidget(ring)
        stack = QVBoxLayout()
        stack.setSpacing(0)
        stack.addWidget(label(title, colours["text"], 16, 300, True))
        row.addLayout(stack)
        row.addStretch(1)    # a wider menu must not move the glyph away from the edge
        layout.addLayout(row)
        if compact:
            widget.setFixedHeight(40)
        else:
            stack.addWidget(label(detail, colours["text_dim"], 12, 300))
            if fraction is not None:
                layout.addWidget(Limb(fraction, colours["brass"]))
            for line in (caption, facts.second_caption):
                if line:
                    layout.addWidget(label(line, colours["text_dim"], 12, 344))


def header(menu, info, colours, compact, glyphs):
    display(menu, PlateHeader(menu, info, colours, compact, glyphs))


class SectionLabel(QWidget):
    def __init__(self, menu, text, colours, problem=False):
        super().__init__(menu)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 14, 3)
        row.setSpacing(8)
        if problem:
            dot = QLabel()
            dot.setFixedSize(8, 8)
            dot.setStyleSheet(f"background:{colours['amber']};border-radius:4px;")
            row.addWidget(dot)
            # a warning is read whole: cut to one line it lost what it warns of, and a menu shows no tooltip
            notice = label(isolate_codes(text), colours["text"], 13)
            notice.setWordWrap(True)
            notice.setFixedWidth(326)
            notice.ensurePolished()
            notice.setFixedHeight(notice.heightForWidth(326))
            row.addWidget(notice)
            row.addStretch(1)
        else:
            row.addWidget(label(text, colours["brass"], 12, bold=True))
            rule = QWidget()
            rule.setFixedHeight(1)
            rule.setStyleSheet(f"background:{colours['border']};")
            row.addWidget(rule, 1)


def heading(menu, text, colours, problem=False):
    display(menu, SectionLabel(menu, text, colours, problem))


def style(menu, colours):
    menu.setStyleSheet("""
            QMenu {{ menu-scrollable: 1; font-family: "Segoe UI"; font-size:14px;
                     background:{menu}; color:{text}; border:1px solid {border}; padding:0 0 4px; }}
            QMenu::item {{ padding:5px 26px 5px 12px; }}
            QMenu::icon {{ padding:0 12px; }}
            QMenu::item:checked {{ background:{accent_soft}; color:{accent_hover}; }}
            QMenu::item:selected {{ background:{accent_soft}; color:{text}; }}
            QMenu::item:disabled {{ color:{text_disabled}; }}
        """.format(**colours))
