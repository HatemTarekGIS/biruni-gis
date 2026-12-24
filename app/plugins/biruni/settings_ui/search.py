"""The search over every row and the engine-only subjects of ``engine_index`` (lane A).

Each row is indexed by its name, sentence and synonyms in the running language, in English and in Arabic at once
(``model.texts``), and by its id. Every word typed must be found. ``search_text.fold`` unifies hamza, diacritics and
Persian letters; the article «ال» and the common plurals are forgiven here."""
from .. import search_text
from . import engine_index, model, registry


def variants(word):
    """The forms of a folded word that count as a match."""
    out = [word]
    if word.startswith("ال") and len(word) > 4:
        out.append(word[2:])
    for w in list(out):
        if w.endswith("ات") and len(w) > 4:          # وحدات finds وحده
            out.append(w[:-2] + "ه")
            if len(w) > 5:
                out.append(w[:-2])
        if w.isascii() and w.endswith("s") and len(w) > 3:
            out.append(w[:-1])
    return out


def _hay(texts):
    return " ".join(search_text.fold(t) for t in texts if t)


def _found(words, hay):
    return all(any(v in hay for v in variants(w)) for w in words)


class Index:
    """Built when the window first searches; reading only."""

    def __init__(self):
        self.rows = []          # (row, page, hay of the name, hay of everything)
        for page in registry.pages():
            for row in page.rows:
                name = model.texts(row.name)
                every = list(name) + model.texts(row.hint) + [row.id]
                if row.words:
                    every += model.texts(row.words)
                self.rows.append((row, page, _hay(name), _hay(every)))
        self.engine = []        # (label, window, engine page, hay)
        for label, words, window, name in engine_index.ENTRIES:
            self.engine.append((label, window, name, _hay(model.texts(label) + model.texts(words))))

    def find(self, query):
        """-> ([(row, page)], [(label, window, engine page)]); the rows found by their name come first."""
        words = search_text.fold(query).split()
        if not words:
            return [], []
        hits = [(row, page, _found(words, name)) for row, page, name, every in self.rows if _found(words, every)]
        hits.sort(key=lambda h: not h[2])
        engine = [(label, window, name) for label, window, name, hay in self.engine if _found(words, hay)]
        return [(row, page) for row, page, _by_name in hits], engine
