"""Remember the last default we supplied across language changes.

"NULL" is both the engine's default and a word the user may choose. It is the default until we have supplied ours once;
when it is found afterwards somebody chose it, and it stays, also after a restart (``CHOSEN``)."""
from qgis.core import QgsApplication, QgsSettings

from ..i18n import tr

KEY = "biruni/tables/nullWord"
CHOSEN = "\u2014"          # in KEY: the word in force is the user's own


def apply(settings=None):
    if settings is None:
        settings = QgsSettings()
    current = settings.value("qgis/null-value", QgsApplication.nullRepresentation())
    legacy = settings.value("qgis/nullValue", "NULL")
    word = tr("(empty)")
    previous = settings.value(KEY)
    ours = (word,) if previous == CHOSEN else (word, previous) if previous else (word, "NULL")
    if legacy in ("NULL", *ours) and (current in ours or not settings.contains("qgis/null-value")):
        if QgsApplication.nullRepresentation() != word:
            QgsApplication.setNullRepresentation(word)
        if previous != word:
            settings.setValue(KEY, word)
    elif previous != CHOSEN:
        settings.setValue(KEY, CHOSEN)
