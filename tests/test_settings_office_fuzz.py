"""An office file is untrusted: broken, huge, deep, wrong-typed and hostile files are refused whole or skipped row by
row, and nothing is written before the user confirms.

Run:  engine\\bin\\python-qgis.bat tests\\test_settings_office_fuzz.py
"""
import json
import os
import random
import sys

import settings_c_testlib as lib

base = lib.boot()

from qgis.core import QgsSettings  # noqa: E402

from biruni.settings_ui import model, office_file, registry, store  # noqa: E402

plug = lib.plugin()
check, done = lib.checker()
PATH = os.path.join(base, "fuzz.json")
GOOD = {"format": office_file.FORMAT, "version": 1, "biruni": "0.10.0", "office": "A", "made": "2026-12-25",
        "rows": {"files.autosave": 9}}


def put(data):
    with open(PATH, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


def text(**change):
    return json.dumps(dict(GOOD, **change))


before = lib.profile()


def refused(data, what):
    put(data)
    try:
        office_file.read(PATH)
        check(False, f"refused whole: {what}")
    except ValueError as exc:
        check(bool(str(exc)) and lib.profile() == before, f"refused whole: {what} ({exc})")


good = text()
refused(good[:len(good) // 2], "cut short")
refused(b"", "empty")
refused(b"\x00\x01\x02", "binary")
refused(text(office="x" * 300_000), "too large")
refused(b"\xff\xfe" + good.encode("utf-16-le"), "not UTF-8")
refused(good.encode("cp1256")[:-1] + b"\xc7}", "not UTF-8, one byte")
refused("[1, 2]", "not an object")
refused('"text"', "a text")
refused("null", "null")
refused("[" * 100_000, "very deep lists")
refused('{"a":' * 5000 + "1" + "}" * 5000, "very deep objects")
refused(text(rows={"files.autosave": [[[[[[[[[1]]]]]]]]]}), "a deep value")
refused(text(format="other"), "another format")
refused(text(version=2), "a newer version")
for version in (True, "1", 1.5, 0, -1, None):
    refused(text(version=version), f"version {version!r}")
refused(text(rows=[1]), "rows as a list")
refused(text(rows=None), "no rows")
refused(text(rows={f"x.r{i}": 1 for i in range(301)}), "too many rows")
refused(good.replace('"files.autosave": 9', '"files.autosave": 9, "files.autosave": 10'), "a row twice")
refused(good.replace('"version": 1', '"version": 1, "version": 1'), "a part twice")
for word in ("NaN", "Infinity", "-Infinity"):
    refused(good.replace('"files.autosave": 9', f'"net.timeout": {word}'), word)
refused(good.replace('"files.autosave": 9', '"files.autosave": ' + "9" * 100_000), "a huge number")
try:
    office_file.read(os.path.join(base, "no such file"))
    check(False, "a missing file")
except ValueError:
    check(True, "a missing file")

# ---- row by row -------------------------------------------------------------------------------------------------------
BAD = {model.BOOL: (1, 0, "true", None, [], {}), model.INT: (True, "5", 2.5, 1e999, -5, 10 ** 12, None, [1]),
       model.FLOAT: (True, "5", None, -10 ** 12, 10 ** 12, [1]), model.CHOICE: ("zz", True, 99, None, [], {"a": 1}),
       model.TEXT: (5, None, "x" * 81, "a\u202eb", "a\x00b", "a\nb", "\ud800", "C:\\Windows", "\\\\host\\x",
                    "file:///x", "a@b", ["a"]),
       model.FONT: (5, "No Such Font", "C:\\f.ttf", "a\u2066"),
       model.CRS_LIST: ("EPSG:4326", [1], ["x"], ["EPSG:999999"], ["EPSG:4326"] * 201, [], ["USER:100000"]),
       model.SCALES: ("1:500", [500], ["1:0"], ["1:500;x"], ["1:%d" % i for i in range(1, 40)], []),
       model.CRS: ("nothing", "EPSG:999999", "USER:100000", 4326, "PROJ4:+proj=utm", None),
       model.COLOUR: ("red", "#12345", 5, "url(x)")}
rows = [r for r in registry.rows() if r.portable and r.is_available()]
tried = 0
for row in rows:
    for bad in BAD[row.kind]:
        if bad == float("inf"):
            continue
        put(json.dumps(dict(GOOD, rows={row.id: bad})))
        try:
            offer = office_file.read(PATH)
        except ValueError:                  # a lone surrogate cannot be read back: refused whole is right too
            offer = None
        tried += 1
        if offer is not None and (offer.items or not offer.skipped):
            check(False, f"{row.id}: {str(bad)[:60]!r} was taken: {offer.items}")
check(lib.profile() == before, f"{tried} hostile values: none taken, nothing written")

# unknown rows, rows that do not travel, a key instead of a row
put(json.dumps(dict(GOOD, rows={"no.such": 1, "look.theme": "dark", "look.language": "ar", "advanced.engine_always":
                                True, "biruni/dashboard/key": "x", "proxy/proxy-password": "x",
                                "speed.light": True, "office.export": 1, "look.background": "#000000",
                                "files.autosave": 9})))
offer = office_file.read(PATH)
check([i for i, _v in offer.items] == ["files.autosave"], f"only the portable row: {offer.items}")
check(offer.unknown == 3 and len(offer.skipped) == 6, f"unknown {offer.unknown}, skipped {len(offer.skipped)}")
check(office_file.apply(offer, ["look.theme", "biruni/dashboard/key"]).done == [] and lib.profile() == before,
      "ids that are not offered apply nothing")
check(office_file.apply(offer, []).done == [] and not office_file.can_undo(), "no tick, no write")

# names from the file are plain or nothing
put(text(office="a\u202eb", made="yesterday", biruni=["x"]))
offer = office_file.read(PATH)
check((offer.name, offer.made, offer.biruni) == ("", "", ""), f"hostile heading dropped: {offer[2:5]}")
put(b"\xef\xbb\xbf" + good.encode())
check(office_file.read(PATH).items == [("files.autosave", 9)], "a byte order mark is accepted")
check(lib.profile() == before, "reading wrote nothing")

# a damaged office record or restore point never fails
for junk in ("x", "[1]", '{"values": 5}', "[" * 100_000, '{"values": {"files.autosave": "zz"}}'):
    QgsSettings().setValue(office_file.OFFICE_KEY, junk)
    row = registry.row("files.autosave")
    check(row.store.default() == 5 and row.store.read().value == 5 and office_file.office_info() in (None, ("", "")),
          f"damaged office record {junk[:30]!r}")
for junk in ("x", "[1]", '{"rows": 5}', '{"rows": [{}], "office": "", "project": ""}'):
    QgsSettings().setValue(office_file.RESTORE_KEY, junk)
    try:
        check(office_file.undo_last() == 0, f"damaged restore point {junk!r}")
    except Exception as exc:  # noqa: BLE001
        check(False, f"damaged restore point {junk!r}: {exc!r}")
QgsSettings().remove(office_file.OFFICE_KEY), QgsSettings().remove(office_file.RESTORE_KEY)

# random damage of a good file: a refusal or a clean offer, never another error
rnd = random.Random(1225)
full = office_file.render("Fuzz").data
crashes = []
for n in range(1500):
    data = bytearray(full)
    for _ in range(rnd.randint(1, 8)):
        at = rnd.randrange(len(data))
        op = rnd.randrange(3)
        if op == 0:
            data[at] = rnd.randrange(256)
        elif op == 1:
            del data[at:at + rnd.randrange(1, 30)]
        else:
            data[at:at] = rnd.choice((b'"', b"{", b"[", b"}", b",", b"null", b"-1e999", b"\\u202e", b"true"))
    put(bytes(data))
    try:
        offer = office_file.read(PATH)
        for row_id, value in offer.items:
            if not store.validate(registry.row(row_id), value)[0]:
                crashes.append((n, "invalid value offered", row_id, value))
        office_file.preview(offer)
    except ValueError:
        pass
    except Exception as exc:  # noqa: BLE001
        crashes.append((n, repr(exc), bytes(data[:200])))
check(not crashes, f"1500 damaged files: {crashes[:3]}")
check(lib.profile() == before, "and nothing was written")
sys.exit(done())
