"""Remember the last default we supplied across language changes."""
from qgis.core import QgsApplication, QgsSettings

from ..i18n import tr


def apply(settings=None):
    if settings is None:
        settings = QgsSettings()
    key = "biruni/tables/nullWord"
    current = settings.value("qgis/null-value", QgsApplication.nullRepresentation())
    legacy = settings.value("qgis/nullValue", "NULL")
    word = tr("(empty)")
    previous = settings.value(key)
    defaults = ("NULL", word, previous)
    if legacy in defaults and current in defaults:
        if QgsApplication.nullRepresentation() != word:
            QgsApplication.setNullRepresentation(word)
        if previous != word:
            settings.setValue(key, word)
    elif previous:
        settings.remove(key)
