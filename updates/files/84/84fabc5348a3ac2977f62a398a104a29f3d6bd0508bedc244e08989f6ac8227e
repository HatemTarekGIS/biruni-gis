"""Biruni look for QGIS's own main-window actions and icon theme.

Two independent channels:

1. ``install(plugin) -> undo`` substitutes icons on QGIS main-window ``QAction``
   objects (by ``objectName``), combining the action mappings already declared in
   ``commands.CATALOG`` with ``EXTRA_ACTION_ICONS`` for the remaining classic
   toolbar and menu actions that map with certainty. Every original ``QIcon`` is
   backed up before substitution and restored verbatim on ``undo()``.
   ``refresh()`` updates icons for live light/dark theme switches and catches any
   mapped actions created after initial install.

2. ``install_theme() -> undo`` syncs the bimodal SVGs from
   ``resources/engine_theme/`` into ``<profile>/themes/Biruni/icons/`` and calls
   ``QgsApplication.setThemeName("Biruni")``. This never modifies the engine
   folder, never touches the application stylesheet, palette or font, and takes
   < 1 ms after the first copy. It overrides every uncached engine icon fetched
   through ``QgsApplication.getThemeIcon`` (layer types, Layers-panel indicators,
   Browser sub-items, message icons).

Memory-safety rule: no lambda or closure holds any engine-made Qt object
(``QAction``, ``QToolBar``, ``QMenu``, etc.). State lives on one long-lived
controller instance whose bound methods are passed to listeners and returned as
``undo``; every access to an engine action guards with ``sip.isdeleted``.
"""
import os
import shutil

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt import sip
from qgis.PyQt.QtGui import QAction

from . import icons
from .commands import CATALOG
from .theme import TOKENS

THEME_NAME = "Biruni"
ENGINE_THEME_DIR = os.path.join(os.path.dirname(__file__), "resources", "engine_theme")

# Actions already owned by layers_panel/toolbar.py (ToolbarLook); never touch them here
# so neither installer backs up the other's icon or clobbers its restore.
_SKIP_ACTIONS = frozenset({
    "mActionRemoveLayer",
    "mActionStyleDock",
})

# Additional engine actions (not in commands.CATALOG with action=...) mapped with certainty.
# Actions whose meaning has no unmistakable Biruni icon are intentionally left stock.
EXTRA_ACTION_ICONS = {
    # ---- Project / File toolbar ----
    "mActionSaveProject": "device-floppy",
    # ---- Data Source Manager & Manage Layers toolbars ----
    "mActionDataSourceManager": "biruni/add-data",
    "mActionAddMeshLayer": "biruni/data-mesh",
    "mActionNewMeshLayer": "biruni/data-mesh",
    "mActionAddVirtualLayer": "layers-linked",
    "mActionAddPointCloudLayer": "biruni/data-pointcloud",
    "mActionAddVectorTileLayer": "biruni/data-tiles",
    # ---- Map Navigation toolbar ----
    "mActionTemporalController": "clock-play",
    # ---- Attributes / Processing / Help toolbars ----
    "toolboxAction": "tools",
    "mActionHelpContents": "help-circle",
    # ---- Digitizing & Advanced Digitizing toolbars ----
    "mActionAllEdits": "edit",
    "mEnableAction": "ruler-3",
    "mActionChamferFillet": "edit/fillet",
    # ---- Label toolbar ----
    "mActionPinLabels": "pin",
    "mActionMoveLabel": "hand-move",
    # ---- GPS toolbar ----
    "mConnectAction": "biruni/gps-fix",
    "mRecenterAction": "crosshair",
    "mShowInfoAction": "info-circle",
    # ---- Classic menus (unmistakable matches) ----
    "mActionDuplicateLayer": "duplicate",
    "mActionCopyLayer": "copy",
    "mActionPasteLayer": "clipboard",
    "mActionCustomProjection": "biruni/crs",
    "mActionDecorationNorthArrow": "biruni/north",
    "mActionDecorationScaleBar": "biruni/scale-bar",
    "mActionDecorationGrid": "biruni/map-grid",
    "mActionDecorationImage": "photo",
    "mActionDeselectActiveLayer": "deselect",
    "mActionShowBookmarkManager": "bookmarks",
    "mActionSaveAllEdits": "device-floppy",
    "mActionSaveEdits": "device-floppy",
    "mActionQueryHistory": "history",
    "mActionHideAllLayers": "eye-off",
    "mActionShowAllLayers": "stops/eye",
    # ---- Processing Vector menu entries matching CATALOG algorithms ----
    "mProcessingUserMenu_native:buffer": "biruni/buffer",
    "mProcessingUserMenu_native:clip": "biruni/clip",
    "mProcessingUserMenu_native:intersection": "biruni/intersect",
    "mProcessingUserMenu_native:union": "biruni/union",
    "mProcessingUserMenu_native:difference": "biruni/difference",
    "mProcessingUserMenu_native:dissolve": "biruni/dissolve",
    "mProcessingUserMenu_native:centroids": "point",
    "mProcessingUserMenu_native:reprojectlayer": "biruni/crs",
    "mProcessingUserMenu_native:checkvalidity": "shield-check",
    "mProcessingUserMenu_native:selectbylocation": "map-search",
    "mProcessingUserMenu_native:joinattributesbylocation": "link",
    "mProcessingUserMenu_native:mergevectorlayers": "stack-push",
}

_ACTIVE = {}       # id(plugin) -> _ActionIcons
_THEME_HANDLE = None


def action_icon_map():
    """Return ``{QAction objectName: biruni icon name}`` combining CATALOG and EXTRA_ACTION_ICONS."""
    mapping = {}
    for cmd in CATALOG.values():
        if cmd.action and cmd.action not in _SKIP_ACTIONS and cmd.action not in mapping:
            mapping[cmd.action] = cmd.icon
    for act_name, icon_name in EXTRA_ACTION_ICONS.items():
        if act_name not in _SKIP_ACTIONS and act_name not in mapping:
            mapping[act_name] = icon_name
    return mapping


def _theme_tokens(plugin):
    theme = getattr(plugin, "theme", None)
    if theme is not None and hasattr(theme, "tokens"):
        return theme.tokens()
    return TOKENS["light"]


class _ActionIcons:
    """Long-lived controller for one plugin's substituted engine actions."""

    def __init__(self, plugin):
        self._plugin_id = id(plugin)
        self._plugin = plugin
        self._mapping = action_icon_map()
        # list of (QAction, icon_name, original_QIcon); backed-up ids tracked in _seen
        self._entries = []
        self._seen = set()
        self._undone = False
        self._theme_hooked = False

    def _main_window(self):
        mw = getattr(self._plugin, "mw", None)
        if mw is None:
            iface = getattr(self._plugin, "iface", None)
            if iface is not None:
                mw = iface.mainWindow()
        if mw is None or sip.isdeleted(mw):
            return None
        return mw

    def _icon_for(self, icon_name, tokens):
        return icons.icon(icon_name, tokens["icon"], tokens["icon_disabled"], tokens["accent"])

    def apply(self):
        if self._undone:
            return 0
        mw = self._main_window()
        if mw is None:
            return 0
        tokens = _theme_tokens(self._plugin)
        # Discover any mapped actions not yet backed up (covers both initial install and late plugins)
        for act in mw.findChildren(QAction):
            if sip.isdeleted(act):
                continue
            name = act.objectName()
            if not name:
                continue
            icon_name = self._mapping.get(name)
            if icon_name is None:
                continue
            aid = id(act)
            if aid not in self._seen:
                self._seen.add(aid)
                self._entries.append((act, icon_name, act.icon()))

        alive = []
        applied = 0
        for act, icon_name, orig in self._entries:
            if sip.isdeleted(act):
                self._seen.discard(id(act))
                continue
            try:
                act.setIcon(self._icon_for(icon_name, tokens))
                alive.append((act, icon_name, orig))
                applied += 1
            except RuntimeError:
                self._seen.discard(id(act))
        self._entries = alive
        return applied

    def hook_theme(self):
        theme = getattr(self._plugin, "theme", None)
        if theme is not None and hasattr(theme, "on_change") and not self._theme_hooked:
            theme.on_change(self.refresh)
            self._theme_hooked = True

    def refresh(self):
        """Re-apply icons using the current theme tokens (bound method; safe for live switches)."""
        if self._undone:
            return 0
        return self.apply()

    def undo(self):
        """Restore every backed-up stock QIcon and detach from the theme listener."""
        if self._undone:
            return 0
        self._undone = True
        if self._theme_hooked:
            theme = getattr(self._plugin, "theme", None)
            listeners = getattr(theme, "_listeners", None)
            if isinstance(listeners, list):
                try:
                    listeners.remove(self.refresh)
                except ValueError:
                    pass
            self._theme_hooked = False
        restored = 0
        for act, _icon_name, orig in self._entries:
            if sip.isdeleted(act):
                continue
            try:
                act.setIcon(orig)
                restored += 1
            except RuntimeError:
                pass
        self._entries = []
        self._seen.clear()
        _ACTIVE.pop(self._plugin_id, None)
        return restored

    def mapped_count(self):
        return sum(1 for act, _n, _o in self._entries if not sip.isdeleted(act))


def install(plugin):
    """Apply Biruni icons to QGIS's main-window actions for ``plugin``. Returns ``undo``."""
    pid = id(plugin)
    ctrl = _ACTIVE.get(pid)
    if ctrl is None or ctrl._undone:
        ctrl = _ActionIcons(plugin)
        _ACTIVE[pid] = ctrl
    ctrl.apply()
    ctrl.hook_theme()
    return ctrl.undo


def refresh(plugin=None):
    """Refresh icons after a live theme change (for ``plugin``, or all installed plugins)."""
    if plugin is not None:
        ctrl = _ACTIVE.get(id(plugin))
        return ctrl.refresh() if ctrl is not None else 0
    total = 0
    for ctrl in list(_ACTIVE.values()):
        total += ctrl.refresh()
    return total


def stats(plugin):
    """Return ``(mapped_count, unmapped_with_icon_count)`` for ``plugin``'s main window."""
    ctrl = _ACTIVE.get(id(plugin))
    mw = ctrl._main_window() if ctrl is not None else getattr(plugin, "mw", None)
    if mw is None or sip.isdeleted(mw):
        return (0, 0)
    mapping = action_icon_map()
    mapped = 0
    unmapped = 0
    for act in mw.findChildren(QAction):
        if sip.isdeleted(act) or act.isSeparator():
            continue
        name = act.objectName()
        if name and name in mapping:
            mapped += 1
        elif not act.icon().isNull():
            unmapped += 1
    return (mapped, unmapped)


class _ThemeHandle:
    """Long-lived handle for the profile icon theme installed by ``install_theme``."""

    def __init__(self, previous_theme):
        self._previous = previous_theme if previous_theme not in (None, "", THEME_NAME) else "default"
        self._undone = False

    def undo(self):
        if self._undone:
            return
        self._undone = True
        global _THEME_HANDLE
        if _THEME_HANDLE is self:
            _THEME_HANDLE = None
        QgsSettings().remove("UI/UITheme")
        QgsApplication.setThemeName(self._previous)


def _theme_files():
    """``{relative path with /: (size, mtime)}`` of every SVG in ``ENGINE_THEME_DIR`` (folders included)."""
    found = {}
    if not os.path.isdir(ENGINE_THEME_DIR):
        return found
    stack = [("", ENGINE_THEME_DIR)]
    while stack:
        prefix, path = stack.pop()
        with os.scandir(path) as it:
            for e in it:
                if e.is_dir():
                    stack.append((prefix + e.name + "/", e.path))
                elif e.name.endswith(".svg"):
                    st = e.stat()
                    found[prefix + e.name] = (st.st_size, int(st.st_mtime))
    return found


def _sync_theme_icons(dst_dir):
    """Copy the bimodal SVGs from ``ENGINE_THEME_DIR`` into ``dst_dir`` (folders kept) when they are new or changed.
    A stamp of all sizes and times makes the usual start one read of one small file."""
    files = _theme_files()
    os.makedirs(dst_dir, exist_ok=True)
    stamp_path = os.path.join(dst_dir, ".stamp")
    stamp = "%d:%d:%d" % (len(files), sum(v[0] for v in files.values()), max((v[1] for v in files.values()), default=0))
    try:
        with open(stamp_path, encoding="utf-8") as f:
            if f.read() == stamp:
                return 0
    except OSError:
        pass
    copied = 0
    for rel in files:
        src, dst = os.path.join(ENGINE_THEME_DIR, *rel.split("/")), os.path.join(dst_dir, *rel.split("/"))
        need = True
        if os.path.exists(dst):
            s_st, d_st = os.stat(src), os.stat(dst)
            if s_st.st_size == d_st.st_size and int(s_st.st_mtime) <= int(d_st.st_mtime):
                need = False
        if need:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            copied += 1
    for root, _dirs, names in os.walk(dst_dir):
        for name in names:
            rel = os.path.relpath(os.path.join(root, name), dst_dir).replace(os.sep, "/")
            if name.endswith(".svg") and rel not in files:
                try:
                    os.remove(os.path.join(root, name))
                except OSError:
                    pass
    try:
        with open(stamp_path, "w", encoding="utf-8") as f:
            f.write(stamp)
    except OSError:
        pass
    return copied


def keep_theme():
    """Put the icon theme back when the engine has gone back to its own (it does so once at start)."""
    if _THEME_HANDLE is not None and not _THEME_HANDLE._undone and QgsApplication.themeName() != THEME_NAME:
        QgsApplication.setThemeName(THEME_NAME)


def install_theme():
    """Install Biruni's bimodal engine icon overrides in the active QGIS profile.

    Syncs ``resources/engine_theme/*.svg`` into ``<userThemesFolder>/Biruni/icons/``
    and activates it with ``QgsApplication.setThemeName("Biruni")``. Leaves the
    engine folder, application stylesheet, palette and font untouched.
    Returns an ``undo`` bound method that restores the previous icon theme name.
    """
    global _THEME_HANDLE
    if _THEME_HANDLE is not None and not _THEME_HANDLE._undone:
        return _THEME_HANDLE.undo
    user_themes = QgsApplication.userThemesFolder()
    if not user_themes:
        return _ThemeHandle(QgsApplication.themeName()).undo
    dst_icons = os.path.join(user_themes, THEME_NAME, "icons")
    _sync_theme_icons(dst_icons)
    prev = QgsApplication.themeName() or "default"
    QgsApplication.setThemeName(THEME_NAME)
    # from the next start on the engine itself begins with this theme, so the icons it makes once and keeps
    # (the browser's tree, the coordinate systems, the data source pages) are ours as well
    if QgsSettings().value("UI/UITheme") != THEME_NAME:
        QgsSettings().setValue("UI/UITheme", THEME_NAME)
    _THEME_HANDLE = _ThemeHandle(prev)
    return _THEME_HANDLE.undo
