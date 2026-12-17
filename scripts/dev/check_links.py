r"""Every function the engine's libraries ask of each other must exist (run after engine-packages.txt changes).

    python scripts\dev\check_links.py <engine folder>        (needs: pip install pefile)

Known and harmless, the same in the QGIS installer: QAxContainer.pyd (built for another Qt, nothing uses it) and
arrow_compute.dll. Anything else in the list is a library that will not load.
"""
import os
import struct
import sys

import pefile

pefile.MAX_IMPORT_SYMBOLS = 10 ** 6
ENGINE = sys.argv[1]
FOLDERS = [os.path.join(ENGINE, *p) for p in (("apps", "qt6", "bin"), ("bin",), ("apps", "qgis", "bin"),
                                              ("apps", "Python312"))]
EXT = (".dll", ".exe", ".pyd")
known, exported = {}, {}
for folder in FOLDERS:
    for name in os.listdir(folder):
        if name.lower().endswith(EXT):
            known.setdefault(name.lower(), os.path.join(folder, name))


def exports(path):
    """The exported names, read directly: pefile itself stops at 8,192 and Qt and QGIS have more."""
    if path not in exported:
        names = set()
        pe = pefile.PE(path, fast_load=True)
        table = pe.OPTIONAL_HEADER.DATA_DIRECTORY[0].VirtualAddress
        if table:
            head = pe.get_data(table, 40)
            count, at = struct.unpack("<I", head[24:28])[0], struct.unpack("<I", head[32:36])[0]
            image = pe.get_memory_mapped_image()
            for x in struct.unpack("<%dI" % count, image[at:at + 4 * count]):
                names.add(image[x:image.index(b"\0", x)])
        pe.close()
        exported[path] = names
    return exported[path]


def wanted():
    for folder, _dirs, files in os.walk(ENGINE):
        low = folder.replace("\\", "/").lower()
        if any(p in low for p in ("/apps/qt6", "/apps/qgis", "pyqt6", "/pil")) or low.endswith("/bin"):
            yield from (os.path.join(folder, f) for f in files if f.lower().endswith(EXT))


checked = broken = 0
for path in wanted():
    try:
        pe = pefile.PE(path, fast_load=True)
    except pefile.PEFormatError:
        continue
    pe.parse_data_directories([1, 13])
    checked += 1
    for entry in list(getattr(pe, "DIRECTORY_ENTRY_IMPORT", [])) + list(getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])):
        dll = entry.dll.decode().lower()
        beside = os.path.join(os.path.dirname(path), dll)
        source = beside if os.path.isfile(beside) else known.get(dll)
        missing = [i.name.decode() for i in entry.imports if i.name and i.name not in exports(source)] if source else []
        if missing:
            broken += 1
            print(f"{os.path.relpath(path, ENGINE)} <- {dll}: {len(missing)} missing, e.g. {missing[0][:120]}")
    pe.close()
print(f"checked {checked}, with something missing {broken}")
