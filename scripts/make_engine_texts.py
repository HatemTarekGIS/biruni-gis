"""Compile resources/engine_texts/<lang>.json into <lang>.qm: better translations of single texts of the engine.

{context: {source: translation}}; the context "" applies to a text wherever it is used. A .qm (and not a Python
translator) because Qt asks for every text of the program, also from worker threads: only native code is fast enough.

usage: python scripts/make_engine_texts.py [--check]
"""
import glob
import json
import os
import struct
import sys

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins", "biruni", "resources",
                      "engine_texts")
MAGIC = bytes([0x3C, 0xB8, 0x64, 0x18, 0xCA, 0xEF, 0x9C, 0x95, 0xCD, 0x21, 0x1C, 0xBF, 0x60, 0xA1, 0xBD, 0xDD])
HASHES, MESSAGES = 0x42, 0x69
END, TRANSLATION, SOURCE, CONTEXT = 1, 3, 6, 7


def elf_hash(data):
    h = 0
    for c in data:
        h = (h << 4) + c
        g = h & 0xF0000000
        if g:
            h ^= g >> 24
        h &= ~g & 0xFFFFFFFF
    return h or 1


def field(tag, data):
    return struct.pack(">BI", tag, len(data)) + data


def compile_texts(texts, forms=1):
    """The .qm file: a text with a context comes before the one for any context, so it wins. forms: how many plural
    forms the language has in the file these messages go into (a text with %n is the same in all of them)."""
    msgs, index = bytearray(), []
    for ctx in sorted(texts, reverse=True):
        for src, text in sorted(texts[ctx].items()):
            s = src.encode("utf-8")
            index.append((elf_hash(s), len(msgs)))
            msgs += field(TRANSLATION, text.encode("utf-16-be")) * (forms if "%n" in src else 1) + field(SOURCE, s)
            if ctx:
                msgs += field(CONTEXT, ctx.encode("utf-8"))
            msgs.append(END)
    hashes = b"".join(struct.pack(">II", *i) for i in sorted(index))
    return MAGIC + field(HASHES, hashes) + field(MESSAGES, bytes(msgs))


def main(check=False):
    stale = []
    for path in glob.glob(os.path.join(FOLDER, "*.json")):
        with open(path, encoding="utf-8") as f:
            data = compile_texts(json.load(f))
        qm = path[:-5] + ".qm"
        old = open(qm, "rb").read() if os.path.exists(qm) else b""
        if old != data:
            stale.append(os.path.basename(qm))
            if not check:
                with open(qm, "wb") as f:
                    f.write(data)
    return stale


if __name__ == "__main__":
    changed = main("--check" in sys.argv)
    print("changed:", ", ".join(changed) or "nothing")
    sys.exit(1 if changed and "--check" in sys.argv else 0)
