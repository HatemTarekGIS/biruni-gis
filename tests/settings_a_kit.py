"""Shared set-up of lane A's offscreen tests of the Settings window: the kit's QgsApplication with its own empty
profile, the real theme manager behind a stand-in plugin, and the lanes' strings. Not a test."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "plugins"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from settings_a_lib import extra_strings  # noqa: E402


def boot(lang="en", mode="light"):
    """-> (FakePlugin, the settings_ui package)"""
    from biruni.ui_kit import testing

    testing.boot(lang)
    from biruni import i18n
    from biruni.settings_ui import model

    ar = i18n.load_strings("ar")
    for path in filter(None, extra_strings().split(";")):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        i18n._strings.update(data.get(i18n.current_code()) or data.get(i18n.lang()) or {}
                             if i18n.lang() != "en" else {})
        ar.update(data.get("ar") or {})
    model._cache["ar"] = ar
    import biruni.settings_ui as settings_ui

    return testing.FakePlugin(mode), settings_ui


def profile():
    """Every key of the profile's own file with its value."""
    from qgis.core import QgsSettings
    from qgis.PyQt.QtCore import QSettings

    QgsSettings().sync()
    q = QSettings(QgsSettings().fileName(), QSettings.Format.IniFormat)
    return {k: repr(q.value(k)) for k in q.allKeys()}
