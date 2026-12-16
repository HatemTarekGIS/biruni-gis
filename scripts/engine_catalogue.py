r"""Biruni's texts inside the engine's own catalogues (apps\qgis\i18n\qgis_<lang>.qm); run by patch_engine.py.

The plugin puts resources/engine_texts/<lang>.qm before the engine's catalogue, but only after the main window, the
registries of symbols and the pages of the properties window have asked for their texts.  Here the same messages stand
first in the engine's file, so they are right from the first moment.  Nothing of the engine's file is taken away.

The untouched files are kept in _vendor\engine_i18n, and every run starts from them, so it is safe to run again.

usage: python scripts\engine_catalogue.py [engine folder]
"""
import json
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # python -I does not add the script's folder
from make_engine_texts import compile_texts  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
TEXTS = os.path.join(ROOT, "app", "plugins", "biruni", "resources", "engine_texts")
KEPT = os.path.join(ROOT, "_vendor", "engine_i18n")
FILES = {"ar": ("ar",), "es": ("es",), "fr": ("fr",), "tr": ("tr",), "pt": ("pt_BR", "pt_PT"), "en": ("en_US",)}
HASHES, MESSAGES, PLURALS, OURS = 0x42, 0x69, 0x88, 0x7B      # Qt skips a section it does not know: OURS marks a file done here


def sections(data):
    out, pos = [], 16
    while pos < len(data):
        tag, size = struct.unpack_from(">BI", data, pos)
        out.append((tag, data[pos + 5:pos + 5 + size]))
        pos += 5 + size
    return out


def merge(engine, ours):
    """Both catalogues as one: of two messages for the same text Qt takes the one that stands first, so ours."""
    old = dict(sections(engine))
    new = dict(sections(compile_texts(ours, old.get(PLURALS, b"").count(0xFF) + 1)))
    shift = len(new[MESSAGES])
    rows = list(struct.iter_unpack(">II", new[HASHES]))
    rows += [(h, at + shift) for h, at in struct.iter_unpack(">II", old[HASHES])]
    put = {HASHES: b"".join(struct.pack(">II", *r) for r in sorted(rows)), MESSAGES: new[MESSAGES] + old[MESSAGES]}
    out = engine[:16]
    for tag, body in sections(engine) + [(OURS, b"biruni")]:
        body = put.get(tag, body)
        out += struct.pack(">BI", tag, len(body)) + body
    return out


def patch(engine):
    folder = os.path.join(engine, "apps", "qgis", "i18n")
    os.makedirs(KEPT, exist_ok=True)
    done = []
    for lang, names in FILES.items():
        with open(os.path.join(TEXTS, lang + ".json"), encoding="utf-8") as f:
            ours = json.load(f)
        for name in names:
            path, kept = os.path.join(folder, "qgis_%s.qm" % name), os.path.join(KEPT, "qgis_%s.qm" % name)
            if not os.path.exists(path):
                continue
            with open(path, "rb") as f:
                now = f.read()
            if all(tag != OURS for tag, _ in sections(now)):
                shutil.copyfile(path, kept)           # the engine's own file, also after a new engine version
            elif not os.path.exists(kept):
                raise SystemExit("the untouched %s is missing from %s" % (name, KEPT))
            with open(kept, "rb") as f:
                want = merge(f.read(), ours)
            if want != now:
                with open(path + ".t", "wb") as f:
                    f.write(want)
                os.replace(path + ".t", path)
                done.append(name)
    return done


if __name__ == "__main__":
    print(patch(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "engine")))
