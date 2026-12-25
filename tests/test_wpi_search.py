r"""R5 P6: the old words still find the old commands, and the new words find the three doors and the list.

Run:  engine\bin\python-qgis.bat tests\test_wpi_search.py
"""
import os
from unittest import mock

from sharing_testlib import check, finish

from biruni import i18n
from biruni.commands import CATALOG
from biruni.learn import locator

OLD = [  # (words, command id)
    ("Field Photos", "field_photos"), ("See My Map", "live_share"), ("Publish", "publish_map"), ("Team Room", "team_room"),
    ("Dashboard", "dashboard"), ("Send to Field", "qfield_send"), ("Bring Back", "qfield_back"), ("Vehicles", "vehicles"),
]
NEW = [("مشاركة", ("share_field", "share_team", "share_client", "shared_now")), ("رابط", ("share_client",)),
       ("عميل", ("share_client",)), ("زميل", ("share_team",)), ("هاتف", ("share_field",)), ("رمز QR", ("share_field",)),
       ("واتساب", ("share_field",)), ("أوقف المشاركة", ("shared_now",)), ("ماذا شاركت", ("shared_now",)),
       ("مشاركه", ("shared_now",))]


def found(words, n=40):
    return [cid for cid, _label, _score in locator.search_commands(words, n=n)]


i18n._lang, i18n._strings = "en", {}
for words, cid in OLD:
    if cid in CATALOG:
        check(cid in found(words), "en: %r finds %s" % (words, cid))
for door in ("share_field", "share_team", "share_client", "shared_now"):
    label = CATALOG[door].label.replace("\n", " ")
    check(door in found(label), "en: %r finds %s" % (label, door))

i18n._lang, i18n._strings = "ar", i18n.load_strings("ar")
locator._COMMANDS.clear()
for words, cid in OLD:
    if cid in CATALOG:
        shown = i18n.tr(CATALOG[cid].label).replace("\n", " ")
        check(cid in found(shown), "ar: %r finds %s" % (shown, cid))
for words, doors in NEW:
    got = found(words, n=8)                  # what the search box really lists
    for door in doors:
        check(door in got, "ar: %r finds %s within the first 8 lines" % (words, door))
finish()
