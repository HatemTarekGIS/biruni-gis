"""The engine's files carry Biruni's mark: pictures, pages, the program's icon and name. Works on copies.

run: engine\\bin\\python-qgis.bat tests\\test_brand_engine.py
"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import brand_engine as be  # noqa: E402

ok = True


def check(name, cond, info=""):
    global ok
    ok = ok and bool(cond)
    print("PASS" if cond else "FAIL", name, info)


real = os.path.join(ROOT, "engine")
tmp = tempfile.mkdtemp(prefix="biruni_brand_")
try:
    for rel in list(be.PICTURES) + list(be.PAGES):
        dst = os.path.join(tmp, "apps", "qgis", *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(b"QGIS " + rel.encode())
    changed, missing = be.pictures(tmp)
    check("every picture and page is replaced", len(changed) == len(be.PICTURES) + len(be.PAGES) and not missing)
    check("a second run changes nothing", be.pictures(tmp) == ([], []))
    left = [r for r in be.PICTURES if b"QGIS" in be._read(os.path.join(tmp, "apps", "qgis", *r.split("/")))]
    check("no QGIS file is left", not left, left)
    check("the engine still has every file the list names",
          all(os.path.isfile(os.path.join(real, "apps", "qgis", *r.split("/"))) for r in be.PICTURES))

    exe = os.path.join(tmp, "program.exe")
    source = os.path.join(real, "bin", "qgis-bin.exe")
    shutil.copy2(source, exe)
    kinds = be.resources(exe)
    for key, data in kinds.items():
        if key[0] == be.RT_VERSION:
            check("a version block read and built again is the same", be.rename_version(data, {}) == data)
    first = be.program(exe)
    check("the program is changed", first in ("icon and name changed", "already Biruni's"), first)
    check("a second run leaves it", be.program(exe) == "already Biruni's")
    after = be.resources(exe)
    version = b"".join(d for k, d in after.items() if k[0] == be.RT_VERSION).decode("utf-16-le", "ignore")
    check("the name is Biruni GIS", "Biruni GIS" in version and "QGIS Desktop" not in version)
    check("the other version texts stay", "4.2.3" in version or "FileVersion" in version)
    icons = be.ico_images(be._read(os.path.join(be.BRANDING, "biruni.ico")))
    check("the icon is Biruni's only", sorted(d for k, d in after.items() if k[0] == be.RT_ICON)
          == sorted(d for _h, d in icons))
    check("no left-over file", not os.path.exists(exe + ".new"))
    r = subprocess.run([os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0",
                                     "powershell.exe"), "-NoProfile", "-Command",
                        f"(Get-Item '{exe}').VersionInfo.FileDescription"], capture_output=True, text=True)
    check("Windows reads the new name", r.stdout.strip() == "Biruni GIS", r.stdout.strip())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("ALL PASS" if ok else "SOME FAILED")
sys.exit(0 if ok else 1)
