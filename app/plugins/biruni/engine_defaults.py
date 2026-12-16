"""Defaults that the engine reads only from the user's own profile.

QGIS 4.2 keeps part of its settings in a "settings tree" that ignores the file given with --globalsettingsfile
(qgis/QGIS #67600, fixed in 4.4), so the lines of app/config/qgis_global_settings.ini for them have no effect. They are
stored in the profile once, at start, and only where the user has made no choice.
"""
from qgis.core import QgsSettingsTree
from qgis.PyQt.QtCore import QSettings

# node, setting, value: snapping on for new projects, within 12 pixels. To corners, the engine's own default: its
# setting default-snap-type takes one type only, and any other text (two types, a wrong name) means no snapping at all.
TREE = (("digitizing", "default-snap-enabled", True), ("digitizing", "default-snapping-tolerance", 12.0),
        ("digitizing", "default-snapping-tolerance-unit", "Pixels"))
# the two requests QGIS sends by itself at start. On a slow line each ends in a "timed out" message that says nothing
# about the user's work. The Plugin Manager still looks for new versions whenever it is opened by hand.
PLAIN = (("plugin-manager/automatically-check-for-updates", False),
         ("app/news-feed/items/httpsfeedqgisorg/disabled", True))


def apply():
    """-> the names of the settings written now."""
    wrote = []
    for node, name, value in TREE:
        try:
            entry = QgsSettingsTree.node(node).childSetting(name)
            if not entry.exists():
                entry.setVariantValue(value)
                wrote.append(name)
        except Exception:  # noqa: BLE001 - another engine version
            continue
    own = QSettings()   # the profile's file only: QgsSettings would also find the ineffective global line
    for key, value in PLAIN:
        if not own.contains(key):
            own.setValue(key, value)
            wrote.append(key)
    return wrote


def status_words(main_window):
    """Two words of the engine's status bar that its Arabic translation leaves in English or gets wrong."""
    from qgis.PyQt.QtWidgets import QCheckBox, QLabel

    from .i18n import tr

    bar = main_window.statusBar()
    for label in bar.findChildren(QLabel):
        if label.text().strip() == "Magnifier":
            label.setText(tr("Magnifier"))
    box = bar.findChild(QCheckBox, "mRenderSuppressionCBox")
    if box is not None:
        box.setText(tr("Render"))
