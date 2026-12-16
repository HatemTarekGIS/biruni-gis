"""Theme tokens for the kit: always a full dict, light as the fallback, and listeners that never leak."""
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QApplication

from .. import theme


def tokens(plugin):
    """The plugin's current theme tokens over the light set. Never raises."""
    t = dict(theme.TOKENS["light"])
    try:
        t.update(plugin.theme.tokens())
    except Exception:  # noqa: BLE001 - a plugin without a theme manager (tests, early start) gets the light set
        pass
    return t


def mode_of(t):
    """'dark' or 'light' for a token dict."""
    return "dark" if t.get("window") == theme.TOKENS["dark"]["window"] else "light"


def ambient(widget=None):
    """The tokens that match the palette the widget (or the application) is using now. The theme manager builds
    the application palette from the tokens, so painted kit widgets follow a live switch without registering."""
    pal = widget.palette() if widget is not None else QApplication.palette()
    return theme.TOKENS["dark" if pal.color(pal.ColorRole.Window).lightness() < 128 else "light"]


def theme_listen(plugin, bound_method):
    """Run ``bound_method`` after every theme change (the theme manager keeps the plain list)."""
    try:
        plugin.theme.on_change(bound_method)
    except AttributeError:
        pass


def theme_unlisten(plugin, bound_method):
    listeners = getattr(getattr(plugin, "theme", None), "_listeners", None)
    if isinstance(listeners, list):
        while bound_method in listeners:
            listeners.remove(bound_method)


def mix(a, b, k):
    """Colour between a and b, k of the way to b (both hex text or QColor)."""
    a, b = QColor(a), QColor(b)
    return QColor(round(a.red() + (b.red() - a.red()) * k), round(a.green() + (b.green() - a.green()) * k),
                  round(a.blue() + (b.blue() - a.blue()) * k))


def alpha(color, a):
    c = QColor(color)
    c.setAlphaF(a)
    return c
