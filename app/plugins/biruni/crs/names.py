"""Names of coordinate systems in the user's language.

The database names systems by patterns ("Ain el Abd / UTM zone 38N"), so a few templates and a short list of datum
names give most of the regional systems a name people recognise; everything else keeps its own name."""
import re

from .. import i18n
from ..i18n import tr

LRI, PDI, RLM = "\u2066", "\u2069", "\u200f"


def isolate(text):
    """A left-to-right isolate, for a code or a Latin name inside Arabic text."""
    return f"{LRI}{text}{PDI}"


def _datums():
    return {
        "Egypt 1907": tr("Egypt 1907"),
        "Ain el Abd": tr("Ain el Abd"),
        "KSA-GRF17": tr("Saudi KSA-GRF17"),
        "MTRF-2000": tr("Saudi MTRF-2000"),
        "Nahrwan 1934": tr("Nahrwan 1934"),
        "Nahrwan 1967": tr("Nahrwan 1967"),
        "Karbala 1979": tr("Karbala 1979"),
        "Palestine 1923": tr("Palestine 1923"),
        "Qatar 1974": tr("Qatar 1974"),
        "QND95": tr("Qatar National Datum 1995"),
        "Deir ez Zor": tr("Deir ez Zor"),
        "ED50": tr("European Datum 1950"),
    }


def _grids():
    return {
        "Red Belt": tr("Red Belt"),
        "Blue Belt": tr("Blue Belt"),
        "Purple Belt": tr("Purple Belt"),
        "Extended Purple Belt": tr("Extended Purple Belt"),
        "Aramco Lambert": tr("Aramco Lambert"),
        "Bahrain Grid": tr("Bahrain Grid"),
        "Qatar National Grid": tr("Qatar National Grid"),
        "Iraq National Grid": tr("Iraq National Grid"),
        "Iraq zone": tr("Iraq zone"),
        "Jordan TM": tr("Jordan Transverse Mercator"),
        "Israeli TM Grid": tr("Israeli Transverse Mercator grid"),
        "Palestine Grid": tr("Palestine Grid"),
        "Palestine Belt": tr("Palestine Belt"),
        "Levant Zone": tr("Levant Zone"),
        "Syria Lambert": tr("Syria Lambert"),
    }


_UTM = re.compile(r"^UTM zone (\d{1,2})([NS])$")


def _part(projection):
    """A translation of what stands after the slash, or None."""
    m = _UTM.match(projection)
    if m:
        template = tr("UTM zone {zone} north") if m.group(2) == "N" else tr("UTM zone {zone} south")
        return template.format(zone=m.group(1))
    if projection == "Pseudo-Mercator":
        return tr("Web Mercator (web maps)")
    return _grids().get(projection)


def _one(name, kind):
    datums = _datums()
    if " / " in name:
        base, projection = name.split(" / ", 1)
        part = _part(projection)
        if part is None and base not in datums:
            return None
        if projection == "Pseudo-Mercator" and base == "WGS 84":
            return part
        return tr("{datum}, {projection}").format(datum=datums.get(base, base), projection=part or isolate(projection))
    if kind == "vertical":
        if name == "EGM96 height":
            return tr("Height above the EGM96 geoid")
        if name == "EGM2008 height":
            return tr("Height above the EGM2008 geoid")
        return None
    known = datums.get(name, name if name == "WGS 84" else None)
    if known is None:
        return None
    if kind == "geographic 2D":
        return tr("{datum}, latitude and longitude").format(datum=known)
    if kind == "geographic 3D":
        return tr("{datum}, latitude, longitude and height").format(datum=known)
    if kind == "geocentric":
        return tr("{datum}, geocentric X Y Z").format(datum=known)
    return None


def translated(name, kind=""):
    """The name in the interface language, or None when there is no translation for it."""
    if kind == "compound" and " + " in name:
        horizontal, vertical = name.split(" + ", 1)
        h = _one(horizontal, "geographic 2D" if " / " not in horizontal else "projected")
        v = _one(vertical, "vertical")
        if h is None and v is None:
            return None
        return f"{h or isolate(horizontal)} + {v or isolate(vertical)}"
    return _one(name, kind)


def display(name, kind=""):
    """What a window shows. In a right-to-left language the whole name reads from the right, and a name left in
    Latin letters stays one left-to-right piece."""
    text = translated(name, kind)
    if not i18n.is_rtl():
        return text or name
    return RLM + text if text else RLM + isolate(name)


def search_words(name, kind=""):
    """The name in every language Biruni speaks, for the search index: only the translated ones."""
    out = []
    saved = i18n._strings
    try:
        for strings in _every_language():
            i18n._strings = strings
            text = translated(name, kind)
            if text and text != name:
                out.append(text)
    finally:
        i18n._strings = saved
    return " ".join(out)


_LANGUAGES = None


def _every_language():
    global _LANGUAGES
    if _LANGUAGES is None:
        _LANGUAGES = []
        for language in i18n.LANGUAGE_INFO[1:]:
            try:
                strings = i18n.load_strings(language.code)
            except (OSError, ValueError):
                continue
            strings.update(EXTRA.get(language.code, {}))
            _LANGUAGES.append(strings)
    return _LANGUAGES


EXTRA = {}      # strings not merged into the language files yet (tests)


def reset():
    global _LANGUAGES
    _LANGUAGES = None
