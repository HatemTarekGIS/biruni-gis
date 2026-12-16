"""Take out of <engine> what no user of Biruni needs (safe to repeat). The installer shrinks by about a quarter.

    python -I trim_engine.py <engine folder> [--dry-run]

Only files that nothing loads while Biruni works: debug symbols, debug builds, C headers and sources, the libraries'
own test suites, translations of languages Biruni does not offer, GRASS's manual (two copies; its help button opens
the same pages on the web when they are not here), and the developer tools of the built-in browser. No tool, no data
driver and no licence text is removed. Checked by tests/test_trim_engine.py on a small model of the folders, and for a
release by scripts/dev/check_trimmed.py (every Python module and every tool is the same before and after).
"""
import os
import re
import sys

LANGS = {"ar", "en", "es", "fa", "fr", "pt", "tr"}     # i18n/*.json: the languages of the interface
LICENCE = re.compile(r"(licen[cs]e|copying|notice|authors|copyright)", re.I)
SITE = "apps/Python312/Lib/site-packages/"
DEV_EXT = (".lib", ".exp", ".h", ".hpp", ".hxx", ".c", ".cc", ".cpp", ".cxx", ".pyx", ".pxd", ".pxi", ".prl", ".ilk")
DEV_ROOTS = ("apps/qt6/", SITE, "apps/Python312/libs/", "apps/Python312/include/")

# whole folders (relative to the engine)
FOLDERS = ("apps/grass/grass85/docs", "apps/Python312/Lib/test", "apps/Python312/Lib/idlelib/idle_test",
           SITE + "sipbuild", SITE + "PyQt6/bindings", "apps/qt6/qml/Qt/test", "apps/qt6/qml/QtTest")
FILES = ("apps/qt6/resources/qtwebengine_devtools_resources.pak",)
# Qt's programs for people who write Qt software (QtWebEngineProcess.exe is not one of them: every web page needs it)
QT_TOOLS = {"assistant", "designer", "linguist", "qcatool-qt6", "mozcerts-qt6", "qml", "qmlaotstats", "qmlcachegen",
            "qmlcontextpropertydump", "qmldom", "qmleasing", "qmlformat", "qmlimportscanner", "qmljsrootgen",
            "qmllint", "qmlls", "qmlplugindump", "qmlpreview", "qmlprofiler", "qmlscene", "qmltc", "qmltime",
            "qmltyperegistrar"}


def language(rel):
    """The language a translation file is for, or None when the file is not a translation."""
    name = os.path.basename(rel)
    if rel.startswith("apps/qt6/translations/qtwebengine_locales/") and name.endswith(".pak"):
        return name[:-4].split("-")[0].lower()
    if rel.startswith("apps/qgis/i18n/") and name.startswith("qgis_") and name.endswith(".qm"):
        return name[5:-3].split("_")[0].split("-")[0].lower()
    if rel.startswith("apps/qt6/translations/") and name.endswith(".qm"):
        m = re.match(r"(?:qt_help|[a-z0-9]+)_([a-z]{2,3})(?:_[A-Za-z]+)?\.qm$", name)
        return m.group(1) if m else None
    return None


def why(rel, exists):
    """The reason this file goes, or None. ``exists(rel)`` tells whether another file is there."""
    low, name = rel.lower(), os.path.basename(rel)
    for top in FOLDERS:
        if rel.startswith(top + "/"):
            return None if LICENCE.search(name) and not low.endswith((".py", ".pyc", ".html", ".md")) else "folder: " + top
    if rel in FILES:
        return "browser developer tools"
    if rel.startswith("apps/qt6/bin/") and low.endswith(".exe") and name[:-4] in QT_TOOLS:
        return "Qt developer programs"
    if rel.startswith("apps/qt6/sbom/") and low.endswith(".spdx.json") and exists(rel[:-5]):
        return "second copy of a parts list"        # the .spdx beside it says the same
    if LICENCE.search(name) and not low.endswith((".pdb", ".c", ".h")):
        return None
    if low.endswith(".pdb"):
        return "debug symbols"
    stem, ext = os.path.splitext(rel)
    if ext.lower() in (".dll", ".pyd", ".exe") and stem.lower().endswith("_d") and exists(stem[:-2] + ext):
        return "debug build"        # only beside its ordinary twin: a name may end in _d for another reason
    if low.endswith(DEV_EXT) and rel.startswith(DEV_ROOTS):
        return "headers and sources"
    if rel.startswith(SITE) and "/tests/" in rel[len(SITE) - 1:]:
        return "test suites"
    lang = language(rel)
    if lang is not None and lang not in LANGS:
        return "other languages"
    return None


def plan(engine):
    """[(relative path, size, reason)] of the files that go."""
    out = []
    for d, _dirs, files in os.walk(engine):
        for f in files:
            full = os.path.join(d, f)
            rel = os.path.relpath(full, engine).replace(os.sep, "/")
            r = why(rel, lambda x: os.path.isfile(os.path.join(engine, x)))
            if r:
                out.append((rel, os.path.getsize(full), r))
    return out


def trim(engine, dry=False):
    if not os.path.isfile(os.path.join(engine, "bin", "qgis-bin.exe")):
        raise SystemExit(f"not an engine folder: {engine}")
    todo, total = plan(engine), {}
    for rel, size, r in todo:
        n, s = total.get(r, (0, 0))
        total[r] = (n + 1, s + size)
        if not dry:
            os.remove(os.path.join(engine, rel))
    if not dry:     # folders left empty
        for d, _dirs, _files in os.walk(engine, topdown=False):
            if d != engine and not os.listdir(d):
                os.rmdir(d)
    for r, (n, s) in sorted(total.items(), key=lambda x: -x[1][1]):
        print(f"  {s / 1048576:7.1f} MB  {n:5} files  {r}")
    print(f"trim_engine: {sum(s for _n, s in total.values()) / 1048576:.0f} MB, {len(todo)} files "
          + ("would go" if dry else "removed"))
    return todo


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    trim(args[0], "--dry-run" in sys.argv)
