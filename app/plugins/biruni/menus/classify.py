"""Per-catalogue matching of translated and native labels."""
import re

from qgis.PyQt.QtCore import QCoreApplication


def normalize(text):
    return re.sub(r"\([\d, .\u202f]+\)", "(%1)", text.replace("&", "").replace("…", "...").strip())


class ActionCatalog:
    def __init__(self, rows, contexts, objects, sections):
        self.rows, self.contexts, self.objects, self.sections = rows, contexts, objects, sections
        self._index = None

    def reverse_map(self):
        if self._index is None:
            self._index = {}
            for key, (_, source, _) in self.rows.items():
                for variant in {source, source.replace("&", ""), source.replace("…", "...")}:
                    self._index[normalize(variant)] = key
                    for context in self.contexts:
                        translated = QCoreApplication.translate(context, variant)
                        if translated:
                            self._index[normalize(translated)] = key
        return self._index

    def classify(self, action):
        return self.objects.get(action.objectName()) or self.reverse_map().get(normalize(action.text()))
