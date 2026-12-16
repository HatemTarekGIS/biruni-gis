import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app/plugins"), str(ROOT / "app/python")]
from biruni.ui_kit import testing

from biruni.statusbar.fitness import assess

check, done = testing.checker()
for auth in ("EPSG:3857", "EPSG:3395", "EPSG:900913", "ESRI:102100"):
    check(assess(auth, 0, 0)[0] == "ok", auth + " equator")
    check(assess(auth, 0, 30)[2] == 15, auth + " 30 degrees")
    check(assess(auth, 0, -60)[2] == 100, auth + " 60 degrees")
check(assess("EPSG:32636", 33, 30)[0] == "ok", "UTM inside")
check(assess("EPSG:32636", 41, 30)[0] == "warning", "UTM outside")
check(assess("EPSG:4326", 31, 30, geographic=True)[0] == "info", "degrees")
check(assess("EPSG:27700", 31, 30, (-9, 49, 2, 61))[0] == "warning", "outside national bounds")
check(assess("EPSG:27700", 2.8, 55, (-9, 49, 2, 61))[0] == "ok", "one degree tolerance")
check(assess("", 0, 0, valid=False)[0] == "warning", "invalid")
raise SystemExit(done())
