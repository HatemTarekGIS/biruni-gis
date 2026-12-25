"""Theme-aware SVG icons (Tabler Icons, MIT - see resources/icons/LICENSE).

Icons are line SVGs using ``currentColor``; they are recoloured per theme and
rasterised lazily at the sizes requested. Unless the duotone switch is off
(env ``BIRUNI_ICONS=mono`` or setting ``biruni/icons/duotone`` = false), when the caller
asks for the theme ink, icons receive a brass or teal accent according to
``resources/icons/roles.json``, size-tuned stroke widths, state colours, and
RTL mirroring for flagged directional icons.
"""
import json
import logging
import os
import xml.etree.ElementTree as ET

from qgis.PyQt.QtCore import QByteArray, QSize, Qt
from qgis.PyQt.QtGui import QIcon, QIconEngine, QImage, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer
from qgis.PyQt.QtWidgets import QApplication, QStyleOption

from .theme import TOKENS

ICON_DIR = os.path.join(os.path.dirname(__file__), "resources", "icons")
BRANDING_DIR = os.path.join(os.path.dirname(__file__), "resources", "branding")
ROLES_PATH = os.path.join(ICON_DIR, "roles.json")
ALIASES_PATH = os.path.join(ICON_DIR, "aliases.json")
PLACEHOLDER_PATH = os.path.join(ICON_DIR, "placeholder.svg")
_SIZES = (16, 20, 24, 28, 32, 40, 48, 64, 96)
_SVG_NS = "http://www.w3.org/2000/svg"
_DRAWABLE_TAGS = frozenset({"path", "circle", "rect", "ellipse", "line", "polyline", "polygon"})
_VALID_ROLES = frozenset({"brass", "teal"})
_LITERAL_TEAL = "#12a594"
_FALLBACK_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
    'fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" '
    'stroke-linejoin="round"><rect x="4" y="4" width="16" height="16" rx="2"/></svg>'
)
_INK_TO_MODE = {
    TOKENS["light"]["icon"].lower(): "light",
    TOKENS["dark"]["icon"].lower(): "dark",
}

_log = logging.getLogger(__name__)
_raw = {}           # name -> monochrome SVG (stroke-width="2" -> "1.75", identical to legacy)
_raw_disk = {}      # name -> untouched SVG as read from disk
_is_placeholder = set()
_cache = {}
_engines = {}       # the engine of each cached icon (its pictures can be dropped)
_duo_templates = {}  # (name, rtl, roles_gen) -> (template_str, role) or None
_logged_once = set()

_duotone = None
_roles = None
_roles_ok = False
_roles_gen = 0
_aliases = None
_aliases_gen = 0
_alias_resolved = {}

ET.register_namespace("", _SVG_NS)


def _warn_once(tag, message):
    if tag in _logged_once:
        return
    _logged_once.add(tag)
    _log.warning(message)
    try:
        from qgis.core import Qgis, QgsMessageLog
        QgsMessageLog.logMessage(message, "Biruni", Qgis.MessageLevel.Warning)
    except Exception:
        pass


def _read_duotone_switch():
    env = os.environ.get("BIRUNI_ICONS", "").strip().lower()
    if env == "duo":
        return True
    if env == "mono":
        return False
    try:
        from qgis.core import QgsSettings
        val = QgsSettings().value("biruni/icons/duotone", True)
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in ("1", "true", "yes", "on", "duo")
        return bool(val)
    except Exception:
        return True


def duotone_enabled():
    """Return True when the duotone icon engine is switched on (cached after first read)."""
    global _duotone
    if _duotone is None:
        _duotone = _read_duotone_switch()
    return _duotone


def reload_duotone():
    """Re-read the duotone switch from ``BIRUNI_ICONS`` or ``biruni/icons/duotone``."""
    global _duotone
    _duotone = _read_duotone_switch()
    return _duotone


def _load_roles(path=None):
    global _roles, _roles_ok
    target = ROLES_PATH if path is None else path
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("roles manifest root must be a JSON object")
        _roles = data
        _roles_ok = True
    except Exception as exc:
        _warn_once(f"roles:{target}", f"icon roles manifest could not be loaded ({exc!r}); using monochrome fallback")
        _roles = {}
        _roles_ok = False
    return _roles


def _get_roles():
    if _roles is None:
        _load_roles()
    return _roles


def reload_roles(path=None):
    """Re-read ``roles.json`` (or ``path``) and invalidate prepared duotone templates."""
    global _roles_gen
    _roles_gen += 1
    _duo_templates.clear()
    return _load_roles(path)


def _load_aliases(path=None):
    global _aliases
    target = ALIASES_PATH if path is None else path
    if not os.path.exists(target):
        _aliases = {}
        return _aliases
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("aliases manifest root must be a JSON object")
        _aliases = data
    except Exception as exc:
        _warn_once(f"aliases:{target}", f"icon aliases manifest could not be loaded ({exc!r}); ignoring aliases")
        _aliases = {}
    return _aliases


def _get_aliases():
    if _aliases is None:
        _load_aliases()
    return _aliases


def reload_aliases(path=None):
    """Re-read ``aliases.json`` (or ``path``) and clear cached alias resolutions."""
    global _aliases_gen
    _aliases_gen += 1
    _alias_resolved.clear()
    return _load_aliases(path)


def resolve_alias(name):
    """Return the drawn icon target for ``name`` if aliased and present on disk, else ``name``."""
    cached = _alias_resolved.get(name)
    if cached is not None:
        return cached
    target = _get_aliases().get(name)
    if isinstance(target, str) and target and os.path.exists(os.path.join(ICON_DIR, target + ".svg")):
        resolved = target
    else:
        resolved = name
    _alias_resolved[name] = resolved
    return resolved


def _placeholder_disk():
    if "__placeholder__" not in _raw_disk:
        try:
            with open(PLACEHOLDER_PATH, encoding="utf-8") as f:
                _raw_disk["__placeholder__"] = f.read()
        except Exception as exc:
            _warn_once("placeholder", f"placeholder.svg missing or unreadable ({exc!r}); using inline fallback")
            _raw_disk["__placeholder__"] = _FALLBACK_SVG
    return _raw_disk["__placeholder__"]


def _read_disk(name):
    if name not in _raw_disk:
        path = os.path.join(ICON_DIR, name + ".svg")
        try:
            with open(path, encoding="utf-8") as f:
                _raw_disk[name] = f.read()
        except Exception:
            _warn_once(f"missing:{name}", f"missing icon '{name}'; falling back to placeholder.svg")
            _raw_disk[name] = _placeholder_disk()
            _is_placeholder.add(name)
    return _raw_disk[name]


def _svg(name):
    if name not in _raw:
        _raw[name] = _read_disk(name).replace('stroke-width="2"', 'stroke-width="1.75"')
    return _raw[name]


def _is_drawable(el):
    tag = el.tag.rsplit("}", 1)[-1]
    if tag not in _DRAWABLE_TAGS:
        return False
    if tag == "path" and el.attrib.get("stroke") == "none":
        d = " ".join(el.attrib.get("d", "").split())
        if d == "M0 0h24v24H0z":
            return False
    return True


def _stroke_for_size(side):
    if side <= 18:
        return "2"
    if side <= 22:
        return "1.9"
    if side <= 26:
        return "1.75"
    return "1.6"


def _is_int(val):
    return isinstance(val, int) and not isinstance(val, bool)


def _prepare_duotone(name, rtl):
    """Build and cache the placeholder-parameterised SVG template once per (name, rtl)."""
    tkey = (name, rtl, _roles_gen)
    if tkey in _duo_templates:
        return _duo_templates[tkey]

    raw = _read_disk(name)
    if name in _is_placeholder:
        _duo_templates[tkey] = None
        return None

    roles = _get_roles()
    if not _roles_ok:
        _duo_templates[tkey] = None
        return None
    entry = roles.get(name)
    if entry is not None and not isinstance(entry, dict):
        _warn_once(f"badentry:{name}", f"invalid roles.json entry for '{name}'; using monochrome fallback")
        _duo_templates[tkey] = None
        return None

    try:
        root = ET.fromstring(raw)
    except Exception as exc:
        _warn_once(f"parse:{name}", f"SVG parse failed for '{name}' ({exc!r}); using monochrome fallback")
        _duo_templates[tkey] = None
        return None

    role = None
    accent_indices = []
    fill_indices = []
    mirror = False

    if entry is not None:
        role = entry.get("role")
        if role is not None and role not in _VALID_ROLES:
            _warn_once(f"badrole:{name}", f"invalid role '{role}' for '{name}'; using monochrome fallback")
            _duo_templates[tkey] = None
            return None

        raw_acc = entry.get("accent")
        if raw_acc is not None:
            if not isinstance(raw_acc, list) or not all(_is_int(i) for i in raw_acc):
                _warn_once(f"badacc:{name}", f"invalid accent list for '{name}'; using monochrome fallback")
                _duo_templates[tkey] = None
                return None
            accent_indices = raw_acc

        raw_fill = entry.get("fill")
        if raw_fill is not None:
            if _is_int(raw_fill):
                fill_indices = [raw_fill]
            elif isinstance(raw_fill, list) and all(_is_int(i) for i in raw_fill):
                fill_indices = raw_fill
            else:
                _warn_once(f"badfill:{name}", f"invalid fill value for '{name}'; using monochrome fallback")
                _duo_templates[tkey] = None
                return None

        mirror = bool(entry.get("rtl", False))

    drawables = [el for el in root.iter() if _is_drawable(el)]
    n_draw = len(drawables)

    # Validate indices
    for idx in accent_indices:
        if idx < 0 or idx >= n_draw:
            _warn_once(f"oob:{name}", f"accent index {idx} out of range ({n_draw}) for '{name}'; using monochrome fallback")
            _duo_templates[tkey] = None
            return None
    for idx in fill_indices:
        if idx < 0 or idx >= n_draw:
            _warn_once(f"foob:{name}", f"fill index {idx} out of range ({n_draw}) for '{name}'; using monochrome fallback")
            _duo_templates[tkey] = None
            return None

    has_literal_teal = _LITERAL_TEAL in raw.lower()
    if (accent_indices or fill_indices) and role is None:
        _warn_once(f"norole:{name}", f"missing role for accented icon '{name}'; using monochrome fallback")
        _duo_templates[tkey] = None
        return None
    if has_literal_teal and role is None:
        role = "teal"

    # Replace currentColor and literal #12A594 across all elements first
    for el in root.iter():
        for attr in ("stroke", "fill"):
            val = el.attrib.get(attr)
            if val is None:
                continue
            low = val.strip().lower()
            if low == "currentcolor":
                el.attrib[attr] = "__BIRUNI_INK__"
            elif low == _LITERAL_TEAL:
                el.attrib[attr] = "__BIRUNI_ACC__"

    # Apply manifest accent indices
    for idx in accent_indices:
        el = drawables[idx]
        st = el.attrib.get("stroke")
        fl = el.attrib.get("fill")
        if st != "none":
            el.attrib["stroke"] = "__BIRUNI_ACC__"
        if fl not in (None, "none"):
            el.attrib["fill"] = "__BIRUNI_ACC__"
        elif st == "none":
            el.attrib["fill"] = "__BIRUNI_ACC__"

    # Apply optional 16% fill (only activated at >= 24 px)
    for idx in fill_indices:
        el = drawables[idx]
        el.attrib["fill"] = "__BIRUNI_FILL__"
        el.attrib["fill-opacity"] = "0.16"

    # Parameterise root stroke-width for size-tuned rendering
    if "stroke-width" in root.attrib:
        root.attrib["stroke-width"] = "__BIRUNI_SW__"

    # RTL mirroring around vertical centre (viewBox is 0 0 24 24)
    if rtl and mirror:
        children = list(root)
        g = ET.Element(f"{{{_SVG_NS}}}g", {"transform": "matrix(-1 0 0 1 24 0)"})
        for child in children:
            root.remove(child)
            g.append(child)
        root.append(g)

    try:
        template = ET.tostring(root, encoding="unicode")
    except Exception as exc:
        _warn_once(f"ser:{name}", f"SVG serialization failed for '{name}' ({exc!r}); using monochrome fallback")
        _duo_templates[tkey] = None
        return None

    result = (template, role or "brass")
    _duo_templates[tkey] = result
    return result


def _render(data, size):
    renderer = QSvgRenderer(QByteArray(data.encode("utf-8")))
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p)
    p.end()
    return QPixmap.fromImage(img)


class _SvgEngine(QIconEngine):
    """Draws an icon only when Qt shows it, at the size it is shown, and keeps that one picture.
    (Drawing every icon at nine sizes up front cost seconds at start-up and many MB of pictures of
    buttons on ribbon tabs that are never opened.)"""

    def __init__(self, svgs):
        super().__init__()
        self.svgs = svgs  # (mode, state) -> recoloured SVG text
        self.pixmaps = {}

    def pixmap(self, size, mode, state):
        side = max(1, min(size.width(), size.height()))
        key = (side, mode, state)
        pm = self.pixmaps.get(key)
        if pm is None:
            normal = self.svgs[(QIcon.Mode.Normal, QIcon.State.Off)]
            svg = self.svgs.get((mode, state)) or self.svgs.get((mode, QIcon.State.Off))
            pm = _render(svg or self.svgs.get((QIcon.Mode.Normal, state)) or normal, side)
            if svg is None and mode == QIcon.Mode.Disabled and QApplication.instance() is not None:
                pm = QApplication.style().generatedIconPixmap(mode, pm, QStyleOption())  # Qt's greyed look
            self.pixmaps[key] = pm
        return pm

    def paint(self, painter, rect, mode, state):
        ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        painter.drawPixmap(rect, self.pixmap(QSize(round(rect.width() * ratio), round(rect.height() * ratio)),
                                             mode, state))

    def actualSize(self, size, mode, state):  # noqa: N802
        return size

    def availableSizes(self, mode=QIcon.Mode.Normal, state=QIcon.State.Off):  # noqa: N802
        return [QSize(s, s) for s in _SIZES]

    def clone(self):
        return _SvgEngine(self.svgs)


class _DuotoneEngine(QIconEngine):
    """Lazy duotone SVG engine: swaps stroke width and 16% fill once per rendered size and caches pixmaps."""

    def __init__(self, template, ink, accent, active, disabled, soft=False):
        super().__init__()
        self.soft = soft
        self.template = template
        self.ink = ink
        self.accent = accent
        self.active = active
        self.disabled = disabled
        self.pixmaps = {}

    def _pixmap_for(self, phys_side, logical_side, mode, state):
        key = (phys_side, logical_side, mode, state)
        pm = self.pixmaps.get(key)
        if pm is None:
            sw = _stroke_for_size(logical_side)
            if mode == QIcon.Mode.Disabled:
                ink_c, acc_c, fill_c = self.disabled, self.disabled, "none"
            elif mode == QIcon.Mode.Selected and not self.soft:
                ink_c, acc_c, fill_c = "#FFFFFF", "#FFFFFF", "none"
            elif state == QIcon.State.On:
                ink_c, acc_c = self.active, self.accent
                fill_c = self.accent if logical_side >= 24 else "none"
            else:
                ink_c, acc_c = self.ink, self.accent
                fill_c = self.accent if logical_side >= 24 else "none"
            svg = (self.template
                   .replace("__BIRUNI_SW__", sw)
                   .replace("__BIRUNI_INK__", ink_c)
                   .replace("__BIRUNI_ACC__", acc_c)
                   .replace("__BIRUNI_FILL__", fill_c))
            pm = _render(svg, phys_side)
            self.pixmaps[key] = pm
        return pm

    def pixmap(self, size, mode, state):
        side = max(1, min(size.width(), size.height()))
        return self._pixmap_for(side, side, mode, state)

    def paint(self, painter, rect, mode, state):
        ratio = painter.device().devicePixelRatioF() if painter.device() is not None else 1.0
        logical = max(1, min(rect.width(), rect.height()))
        phys = max(1, round(logical * ratio))
        painter.drawPixmap(rect, self._pixmap_for(phys, logical, mode, state))

    def actualSize(self, size, mode, state):  # noqa: N802
        return size

    def availableSizes(self, mode=QIcon.Mode.Normal, state=QIcon.State.Off):  # noqa: N802
        return [QSize(s, s) for s in _SIZES]

    def clone(self):
        return _DuotoneEngine(self.template, self.ink, self.accent, self.active, self.disabled, self.soft)


def forget_pictures():
    """Drop the drawn pictures of every icon (they are drawn again when shown) - frees memory."""
    for engine in _engines.values():
        engine.pixmaps.clear()


def _is_rtl():
    app = QApplication.instance()
    return bool(app is not None and app.layoutDirection() == Qt.LayoutDirection.RightToLeft)


def _build_mono_engine(name, color, disabled, active):
    svg = _svg(name)
    svgs = {(QIcon.Mode.Normal, QIcon.State.Off): svg.replace("currentColor", color)}
    if disabled:
        svgs[(QIcon.Mode.Disabled, QIcon.State.Off)] = svg.replace("currentColor", disabled)
    if active:
        svgs[(QIcon.Mode.Normal, QIcon.State.On)] = svg.replace("currentColor", active)
    return _SvgEngine(svgs)


def icon(name, color, disabled=None, active=None, soft=False):
    """QIcon for ``name`` drawn in ``color`` (+ optional disabled/active colours).

    ``soft``: for a list whose chosen row is a light wash (accent_soft), not the accent: the drawing keeps its colours
    there; otherwise a chosen row draws it white."""
    duo = duotone_enabled()
    resolved = resolve_alias(name) if duo else name
    rtl = _is_rtl()
    theme_mode = _INK_TO_MODE.get((color or "").lower()) if duo else None
    use_duo = theme_mode is not None
    key = (name, color, disabled, active, use_duo, rtl if use_duo else False,
           _roles_gen if use_duo else 0, _aliases_gen if duo else 0, soft)
    if key in _cache:
        return _cache[key]

    engine = None
    if use_duo:
        try:
            prep = _prepare_duotone(resolved, rtl)
            if prep is not None:
                template, role = prep
                t = TOKENS[theme_mode]
                accent_c = t["brass"] if role == "brass" else t["accent"]
                active_c = active or t["accent"]
                disabled_c = disabled or t["icon_disabled"]
                engine = _DuotoneEngine(template, color, accent_c, active_c, disabled_c, soft)
        except Exception as exc:
            _warn_once(f"duo:{resolved}", f"duotone build failed for '{resolved}' ({exc!r}); using monochrome fallback")
            engine = None

    if engine is None:
        engine = _build_mono_engine(resolved, color, disabled, active)

    ic = QIcon(engine)
    _cache[key] = ic
    _engines[key] = engine
    return ic


def exists(name):
    return os.path.exists(os.path.join(ICON_DIR, name + ".svg"))


def logo_path(kind="svg"):
    return os.path.join(BRANDING_DIR, "logo.svg" if kind == "svg" else "logo-256.png")


def logo_pixmap(size):
    app = QApplication.instance()
    ratio = app.devicePixelRatio() if app is not None else 1.0
    phys = max(1, round(size * ratio))
    with open(logo_path(), encoding="utf-8") as f:
        pm = _render(f.read(), phys)
    if ratio != 1.0:
        pm.setDevicePixelRatio(ratio)
    return pm


def app_icon():
    ico = os.path.join(BRANDING_DIR, "biruni.ico")
    return QIcon(ico) if os.path.exists(ico) else QIcon(logo_path())
