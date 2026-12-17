"""scripts/upgrade_engine.py on a small model of the engine: old files go, new come, a wrong archive stops the build."""
import gzip
import hashlib
import importlib.util
import io
import os
import tarfile
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
spec = importlib.util.spec_from_file_location("upgrade_engine", os.path.join(ROOT, "scripts", "upgrade_engine.py"))
up = importlib.util.module_from_spec(spec)
spec.loader.exec_module(up)
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print(("ok   " if ok else "FAIL ") + what)


def stops(call, *args):
    try:
        call(*args)
    except SystemExit as e:
        return str(e)
    return ""


def archive(path, files, link=None, kind=tarfile.LNKTYPE):
    with tarfile.open(path, "w:bz2") as t:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(link[0])
            info.type, info.linkname = kind, link[1]
            t.addfile(info)


def read(*p):
    with open(os.path.join(*p), "rb") as f:
        return f.read()


with tempfile.TemporaryDirectory() as tmp:
    engine, arc = os.path.join(tmp, "engine"), os.path.join(tmp, "arc")
    os.makedirs(os.path.join(engine, "etc", "setup"))
    os.makedirs(arc)
    for rel in ("apps/qt6/bin/A.dll", "apps/qt6/bin/Old file.dll", "bin/qt.conf", "apps/qt6/bin/qt.conf", "bin/other.dll"):
        p = os.path.join(engine, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write("old")
    with gzip.open(os.path.join(engine, "etc", "setup", "qt.lst.gz"), "wt") as f:
        f.write("drwxr-xr-x a/b+None 0 2026-05-14 01:38 apps/qt6/bin/\n"
                "-rwxr-xr-x a/b+None 3 2026-05-14 01:38 apps/qt6/bin/A.dll\n"
                "-rwxr-xr-x a/b+None 3 2026-05-14 01:38 apps/qt6/bin/Old file.dll\n"
                "-rw-r--r-- a/b+None 3 2026-05-14 01:38 bin/qt.conf\n"
                "hrw-r--r-- a/b+None   0 2026-05-14 01:38 apps/qt6/bin/qt.conf link to bin/qt.conf\n"
                "drwxr-xr-x                  Creating directory: apps/qt6\n")
    with open(os.path.join(engine, "etc", "setup", "installed.db"), "w", newline="") as f:
        f.write("INSTALLED.DB 2\nqt qt-1.0-1.tar.bz2 0\nqt-more qt-more-1.0-1.tar.bz2 0\n")
    tar = os.path.join(arc, "qt-1.1-1.tar.bz2")
    archive(tar, {"apps/qt6/bin/A.dll": b"new", "apps/qt6/bin/B.dll": b"b", "bin/qt.conf": b"conf"},
            ("apps/qt6/bin/qt.conf", "bin/qt.conf"))
    sha = hashlib.sha256(read(tar)).hexdigest()

    up.entries = lambda: [("qt", "1.1-1", "0" * 64)]
    check("expected" in stops(up.main, engine, arc) and read(engine, "apps/qt6/bin/A.dll") == b"old",
          "an archive with another hash stops the build before anything is touched")
    up.entries = lambda: [("qt", "1.2-1", sha)]
    check("missing archive" in stops(up.main, engine, arc), "a missing archive stops the build")
    up.entries = lambda: [("nothere", "1.1-1", sha)]
    check("no package" in stops(up.main, engine, arc), "a package the engine does not have stops the build")

    up.entries = lambda: [("qt", "1.1-1", sha)]
    up.main(engine, arc)
    check(read(engine, "apps/qt6/bin/A.dll") == b"new" and read(engine, "apps/qt6/bin/B.dll") == b"b", "new files are in")
    check(not os.path.exists(os.path.join(engine, "apps/qt6/bin/Old file.dll")), "a file only the old version had is gone")
    check(read(engine, "apps/qt6/bin/qt.conf") == b"conf", "a link in the archive becomes a copy of its file")
    check(read(engine, "bin/other.dll") == b"old", "other packages' files stay")
    check(up.installed(engine) == {"qt": "1.1-1", "qt-more": "1.0-1"}, "installed.db names the new version, only there")
    check(sorted(up.listed_files(engine, "qt")) == ["apps/qt6/bin/A.dll", "apps/qt6/bin/B.dll", "apps/qt6/bin/qt.conf",
                                                    "bin/qt.conf"], "the new list can be read back")
    os.remove(tar)
    check(stops(up.main, engine, arc) == "", "a second run changes nothing and needs no archive")

    for what, files, link, kind in (("a path that leaves the engine", {"../evil.dll": b"x"}, None, None),
                                    ("a link that leaves the engine", {"a": b"x"}, ("b", "../../c"), tarfile.SYMTYPE)):
        archive(tar, files, link, kind)
        check("outside" in stops(up.upgrade, engine, "qt", "1.3-1", tar) and not os.path.exists(os.path.join(tmp, "evil.dll")),
              what + " is refused")

pspec = importlib.util.spec_from_file_location("patch_engine", os.path.join(ROOT, "scripts", "patch_engine.py"))
pe = importlib.util.module_from_spec(pspec)
pspec.loader.exec_module(pe)
with tempfile.TemporaryDirectory() as tmp:
    core, drv = (os.path.join(tmp, "apps", *p) for p in (("qt6", "bin", "Qt6Core.dll"),
                                                         ("qgis", "qtplugins", "sqldrivers", "qsqlspatialite.dll")))
    for q in (core, drv):
        os.makedirs(os.path.dirname(q))

    def versions_are(qt, driver):
        for q, v in ((core, qt), (drv, driver)):
            with open(q, "wb") as f:
                f.write(b"??0QObjectPrivate@@QEAA@W4QtPrivate_" + v + b"@@@Z")

    versions_are(b"6_11_3", b"6_11_1")
    pe.spatialite_driver(tmp)
    check(read(drv) == read(core), "the SpatiaLite driver asks for the engine's Qt")
    check("fits" in pe.spatialite_driver(tmp), "a second run leaves it")
    versions_are(b"6_12_0", b"6_11_1")
    check("compare" in stops(pe.spatialite_driver, tmp) and b"6_11_1" in read(drv), "a Qt that was not compared stops the build")

spec.loader.exec_module(up)
rows = list(up.entries())
check(len(rows) >= 5 and all(len(s) == 64 for _n, _v, s in rows), "engine-packages.txt: every package has its sha256")
versions = {v for n, v, _s in rows if n.startswith("qt6-")}
check(len(versions) == 1 and {n for n, _v, _s in rows} >= {"qt6-libs", "qt6-qml", "qt6-tools"}, "the Qt packages are of one version")
print("FAILED" if bad else "all passed")
raise SystemExit(1 if bad else 0)
