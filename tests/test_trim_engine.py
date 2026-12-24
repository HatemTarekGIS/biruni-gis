"""scripts/trim_engine.py on a small model of the engine: what goes, what must stay (licences above all)."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SCRIPT = os.path.join(ROOT, "scripts", "trim_engine.py")
SITE = "apps/Python312/Lib/site-packages/"
GOES = ["apps/qt6/qml/QtQuick/a.pdb", "apps/Python312/DLLs/python312_d.dll", SITE + "pandas/tests/test_a.py",
        SITE + "pandas/tests/io/data/x.csv", SITE + "pyproj/_crs.c", SITE + "pyarrow/include/a/b.h", SITE + "sipbuild/x.py",
        "apps/qgis/i18n/qgis_de.qm", "apps/qgis/i18n/qgis_zh-Hans.qm", "apps/qt6/translations/qt_help_de.qm",
        "apps/qt6/translations/qtbase_zh_CN.qm", "apps/qt6/translations/qtwebengine_locales/de.pak",
        "apps/grass/grass85/docs/html/r.slope.html", "apps/Python312/Lib/test/test_x.py",
        "apps/qt6/resources/qtwebengine_devtools_resources.pak", "apps/qt6/bin/designer.exe", "apps/qt6/sbom/a.spdx.json",
        SITE + "wx/core.py", SITE + "wx/LICENSE.txt", SITE + "wxpython-4.2.5.dist-info/METADATA",
        "apps/grass/grass85/gui/wxpython/a.py", "apps/saga/saga_gui.exe", "bin/gsdll64.dll", "apps/gs/Resource/CMap/H",
        SITE + "duckdb/__init__.py", SITE + "_duckdb.cp312-win_amd64.pyd", SITE + "plotly/labextension/x.js",
        SITE + "networkx/licenses/LICENSE.txt", SITE + "pythonwin/License.txt", "apps/qt6/qml/QtQuick/qmldir",
        "apps/qt6/bin/Qt6QuickControls2Basic.dll", SITE + "PyQt6/QtBluetooth.pyd", "apps/Python312/DLLs/python312.dll",
        "bin/libpdal_plugin_reader_arrow.dll",
        "apps/grass/grass85/locale/de/LC_MESSAGES/grassmods.mo", "apps/grass/grass85/locale/zh_CN/LC_MESSAGES/a.mo",
        "apps/grass/grass85/lib/grass_gis.8.5.lib", "apps/qgis/i18n/qgis_pt_PT.qm"]
STAYS = ["bin/qgis-bin.exe", "bin/gdal313.dll", "bin/libpdal_plugin_writer_arrow.dll", "bin/libabc_d.dll", "apps/Python312/python312.dll", "apps/Python312/DLLs/_ssl.pyd",
         SITE + "pandas/core/a.py",
         SITE + "pandas/_testing/a.py", SITE + "pandas/tests/LICENSE.txt", SITE + "sipbuild/LICENSE", SITE + "x/LICENSE.c.txt",
         "apps/qgis/i18n/qgis_ar.qm", "apps/qgis/i18n/qgis_pt_BR.qm", "apps/qgis/i18n/qgis_en_US.qm",
         "apps/qt6/translations/qtbase_fa.qm", "apps/qt6/translations/qt_help_ar.qm", "apps/qt6/translations/catalogs.json",
         "apps/qt6/translations/qtwebengine_locales/en-US.pak", "apps/qt6/translations/qtwebengine_locales/ar.pak",
         "apps/grass/grass85/bin/r.slope.aspect.exe", "apps/grass/grass85/COPYING", "apps/qgis/doc/LICENSE",
         "apps/qgis/resources/a.c", "share/proj/proj.db", "apps/qt6/bin/QtWebEngineProcess.exe",
         "apps/qt6/sbom/a.spdx", "apps/qt6/sbom/alone.spdx.json",
         "bin/wxmsw32u_core_vc_x64_osgeo4w.dll", "apps/saga/saga_cmd.exe", "apps/saga/tools/ta_hydrology.dll",
         SITE + "plotly/package_data/plotly.min.js", SITE + "pygments/lexer.py", SITE + "pypdf/__init__.py",
         SITE + "win32com/client/__init__.py", "apps/qt6/bin/Qt6WebEngineCore.dll", "apps/qt6/bin/Qt6Quick.dll",
         "apps/qt6/bin/Qt6Qml.dll", "apps/qt6/bin/Qt6WebSockets.dll", SITE + "PyQt6/QtWebSockets.pyd",
         "apps/grass/grass85/locale/ar/LC_MESSAGES/a.mo", "apps/grass/grass85/locale/pt_BR/LC_MESSAGES/a.mo",
         "bin/gswhatever.dll", "bin/gdal_grass.dll"]
bad = 0


def check(ok, msg):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + msg, flush=True)


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, encoding="utf-8", errors="replace")


with tempfile.TemporaryDirectory(prefix="biruni_trimtest_") as tmp:
    check("not an engine folder" in run(tmp).stderr, "a folder that is not an engine is refused")
    for rel in GOES + STAYS:
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("x")
    there = lambda rel: os.path.exists(os.path.join(tmp, rel))  # noqa: E731
    run(tmp, "--dry-run")
    check(all(there(r) for r in GOES + STAYS), "a dry run removes nothing")
    r = run(tmp)
    check(r.returncode == 0, "it runs " + r.stderr[-200:])
    check(not [x for x in GOES if there(x)], f"everything unneeded goes {[x for x in GOES if there(x)]}")
    check(not [x for x in STAYS if not there(x)], f"everything else stays {[x for x in STAYS if not there(x)]}")
    check(not there("apps/grass/grass85/docs"), "no empty folders are left")
    check(run(tmp).returncode == 0, "a second run is harmless")
with open(os.path.join(ROOT, "installer", "biruni.iss"), encoding="utf-8-sig") as f:
    iss = f.read()
line = next(x for x in iss.splitlines() if "trim_engine.py" in x and x.startswith("Filename:"))
check("Check:" not in line, "the installer always runs it: no older engine is missed")
print("ALL PASS" if not bad else f"{bad} FAILED")
sys.stdout.flush()
os._exit(1 if bad else 0)
