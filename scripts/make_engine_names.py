"""The engine's own name in the texts of its windows: the user works in Biruni, so "closing QGIS" must say Biruni.

Reads the engine's catalogues (engine/apps/qgis/i18n/*.qm), takes every text that names the engine as the program the
user is in, and adds it to resources/engine_texts/<lang>.json with Biruni's name. Texts already there are kept. What
speaks about the QGIS project itself keeps its name: the credits, QGIS Server, its websites, code and function names.

usage: python scripts/make_engine_names.py      then scripts/make_engine_texts.py
"""
import glob
import json
import os
import re
import struct

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
CATALOGUES = os.path.join(ROOT, "engine", "apps", "qgis", "i18n")
FOLDER = os.path.join(ROOT, "app", "plugins", "biruni", "resources", "engine_texts")
LANGS = {"en": "en_US", "ar": "ar", "es": "es", "fr": "fr", "pt": "pt_BR", "tr": "tr", "fa": None}
KEEP_CONTEXTS = {"QgsAbout", "appinfo", "QgsCrashDialog", "QgsFirstRunDialog", "QgsExpression"}
KEEP = re.compile(r"QGIS Server|QGIS_|QGIS\.org|qgis\.org|PyQGIS|QGIS\.OSGeo|QGIS 2|QGIS style repository|coding: utf|"
                  r"['‘]QGIS|QGIS utils|Donate to|Sustaining|QGIS Home|QGIS news|project news|Check QGIS|QGIS version is|"
                  r"official|TS file generated|QGIS server|QGIS Development|Mozilla/|OAuth|Entra ID|QGIS Official|QGIS app")

# where a number of the engine's version follows, the engine is named as what it is: a part of Biruni
VERSION = re.compile(r"\bversions?\b(?! stored)|code branch|code revision", re.I)
ENGINE = {"en": "Biruni engine", "ar": "محرك Biruni", "es": "motor de Biruni", "fr": "moteur de Biruni",
          "pt": "motor do Biruni", "tr": "Biruni motoru", "fa": "موتور Biruni"}


def read(path):
    """{(context, source): [translations]} of a .qm file"""
    with open(path, "rb") as f:
        b = f.read()
    i, msgs = 16, b""
    while i < len(b):
        tag, n = struct.unpack(">BI", b[i:i + 5])
        if tag == 0x69:
            msgs = b[i + 5:i + 5 + n]
        i += 5 + n
    out, i, texts, row = {}, 0, [], {}
    while i < len(msgs):
        tag = msgs[i]
        i += 1
        if tag == 1:
            if 6 in row:
                out[(row.get(7, ""), row[6])] = texts
            texts, row = [], {}
            continue
        n = struct.unpack(">I", msgs[i:i + 4])[0]
        i += 4
        n = 0 if n == 0xFFFFFFFF else n
        if tag == 3:
            texts.append(msgs[i:i + n].decode("utf-16-be"))
        else:
            row[tag] = msgs[i:i + n].decode("utf-8", "replace")
        i += n
    return out


def named(text, lang, version=False):
    text = re.sub(r"QGIS (QML|SLD|layer definition)", r"\1", text)
    if lang == "ar":
        text = re.sub(r"(?:الـ?\s?|ال )QGIS", "Biruni", text)
        text = re.sub(r"\b([لب])ـ?\s?QGIS", r"\1ـ Biruni", text)
    if version and lang == "en":
        text = re.sub(r"\b(of|in|than|Running) QGIS\b(?! (?:projects|installation))", r"\1 the QGIS", text)
    return re.sub("QGIS|Biruni", ENGINE[lang], text) if version else text.replace("QGIS", "Biruni")


def main():
    books = {os.path.basename(p)[5:-3]: read(p) for p in glob.glob(os.path.join(CATALOGUES, "*.qm"))}
    sources = {k for b in books.values() for k in b if "QGIS" in k[1]}
    sources |= {k for b in ("ar", "es", "fr", "pt_BR", "tr") for k, t in books[b].items() if any("QGIS" in x for x in t)}
    for lang, name in LANGS.items():
        path, book = os.path.join(FOLDER, lang + ".json"), books.get(name, {})
        texts = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                texts = json.load(f)
        added = 0
        for ctx, src in sorted(sources):
            rows = book.get((ctx, src)) or [src]
            if ctx in KEEP_CONTEXTS or KEEP.search(src) or len(rows) > 1 or "QGIS" not in rows[0] or \
                    KEEP.search(rows[0]) or src in texts.get(ctx, {}) or src in texts.get("", {}):
                continue
            texts.setdefault(ctx, {})[src] = named(rows[0], "en" if rows[0] == src else lang, bool(VERSION.search(src)) and "QGIS" in src)
            added += 1
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(dict(sorted((c, dict(sorted(r.items()))) for c, r in texts.items())), f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(lang, "+", added)


if __name__ == "__main__":
    main()
