r"""Biruni's own mark in the places where the engine shows QGIS's (run by patch_engine.py; safe to run again).

The QGIS logo is a trademark of the QGIS project: the licence of the code does not give the right to show it on
another program. This replaces the pictures in the engine's folders, the two help pages that show the logo, and the
icon and the program name inside bin\qgis-bin.exe (what the taskbar and the Task Manager show). File names stay,
because the engine looks for them. Licences, AUTHORS and the credit to QGIS in About are not touched.

Only the standard library is used: build.ps1 runs it with the system's Python.
"""
import ctypes
import os
import shutil
import struct
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
BRANDING = os.path.join(HERE, "..", "app", "plugins", "biruni", "resources", "branding")

# the engine's picture -> the size wanted (taken from biruni.ico, or one of the logo files)
PICTURES = {
    "images/icons/qgis-icon-16x16.png": 16,
    "images/icons/qgis-icon-60x60.png": 64,
    "images/icons/qgis-mime-icon.png": 64,
    "images/icons/qgis-icon-512x512.png": "logo-1024.png",
    "images/icons/qgis-icon-macos.png": "logo-1024.png",
    "images/icons/qgis-full.png": "logo-256.png",
    "images/icons/qbrowser-icon.png": "logo-256.png",
    "doc/images/qgis-icon-60x60.png": 64,
    "svg/logos/qgis-icon.svg": "logo.svg",
    "svg/logos/qgis-logo.svg": "logo.svg",
    "svg/logos/qgis-logo-made-with-color.svg": "logo.svg",
    "svg/logos/qgis-logo-made-with-monochrome.svg": "logo.svg",
    "icons/qgis.ico": "biruni.ico",
    "icons/qgis-mime.ico": "biruni.ico",
    "icons/qgis-qgs.ico": "biruni.ico",
    "icons/qgis-qlr.ico": "biruni.ico",
    "icons/qgis-qml.ico": "biruni.ico",
    "icons/qgis-qpt.ico": "biruni.ico",
    "doc/favicon.ico": "biruni.ico",
}
PAGE = ('<!DOCTYPE html>\n<html>\n<head>\n  <title>Biruni GIS</title>\n  <meta charset="UTF-8">\n</head>\n<body>\n'
        '<p>Biruni GIS</p>\n</body>\n</html>\n')
PAGES = ("doc/nohelp.html", "doc/index.html")
PROGRAM = {"ProductName": "Biruni GIS", "FileDescription": "Biruni GIS"}

RT_ICON, RT_GROUP_ICON, RT_VERSION = 3, 14, 16


def ico_images(data):
    """[(the 8 bytes that describe it, the picture's bytes)] of an .ico file."""
    count = struct.unpack_from("<H", data, 4)[0]
    out = []
    for i in range(count):
        head = data[6 + 16 * i:6 + 16 * i + 8]
        size, at = struct.unpack_from("<II", data, 6 + 16 * i + 8)
        out.append((head, data[at:at + size]))
    return out


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def pictures(engine, branding=BRANDING):
    """Replace the pictures and the pages. Returns (changed, missing)."""
    icons = {(h[0] or 256): png for h, png in ico_images(_read(os.path.join(branding, "biruni.ico")))}
    changed, missing = [], []
    wanted = {rel: icons[src] if isinstance(src, int) else _read(os.path.join(branding, src))
              for rel, src in PICTURES.items()}
    wanted.update({rel: PAGE.encode("utf-8") for rel in PAGES})
    for rel, data in wanted.items():
        path = os.path.join(engine, "apps", "qgis", *rel.split("/"))
        if not os.path.isfile(path):
            missing.append(rel)
        elif _read(path) != data:
            with open(path, "wb") as f:
                f.write(data)
            changed.append(rel)
    return changed, missing


# ---------------------------------------------------------------- the version block of an exe
def _pad(b):
    return b + b"\0" * (-len(b) % 4)


def _node(data, at):
    """One block of VS_VERSIONINFO: (key, is text, value bytes, children, end)."""
    length, vlen, text = struct.unpack_from("<HHH", data, at)
    end, p = at + length, at + 6
    start = p
    while data[p:p + 2] != b"\0\0":
        p += 2
    key = data[start:p].decode("utf-16-le")
    p += 2
    p += -p % 4
    size = vlen * 2 if text else vlen
    value = data[p:min(p + size, end)]
    p += size
    p += -p % 4
    children = []
    while p < end:
        child = _node(data, p)
        children.append(child[:4])
        p = child[4] + (-child[4] % 4)
    return key, text, value, children, end


def _build(node):
    key, text, value, children = node
    body = _pad(b"\0" * 6 + key.encode("utf-16-le") + b"\0\0") + value
    for child in children:
        body = _pad(body) + _build(child)
    return struct.pack("<HHH", len(body), len(value) // 2 if text else len(value), text) + body[6:]


def rename_version(data, names):
    """The version block with the strings of `names` changed; everything else is the same."""
    def walk(node):
        key, text, value, children = node
        if text and key in names and not children:
            value = names[key].encode("utf-16-le") + b"\0\0"
        return key, text, value, [walk(c) for c in children]
    return _build(walk(_node(data, 0)[:4]))


# ---------------------------------------------------------------- the resources of an exe
def _kernel():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.LoadLibraryExW.restype = wintypes.HMODULE
    k.LoadLibraryExW.argtypes = [wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD]
    k.FreeLibrary.argtypes = [wintypes.HMODULE]
    k.FindResourceExW.restype = wintypes.HANDLE
    k.FindResourceExW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD]
    k.SizeofResource.argtypes = [wintypes.HMODULE, wintypes.HANDLE]
    k.LoadResource.restype = wintypes.HANDLE
    k.LoadResource.argtypes = [wintypes.HMODULE, wintypes.HANDLE]
    k.LockResource.restype = ctypes.c_void_p
    k.LockResource.argtypes = [wintypes.HANDLE]
    k.BeginUpdateResourceW.restype = wintypes.HANDLE
    k.BeginUpdateResourceW.argtypes = [wintypes.LPCWSTR, wintypes.BOOL]
    k.UpdateResourceW.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD,
                                  ctypes.c_void_p, wintypes.DWORD]
    k.EndUpdateResourceW.argtypes = [wintypes.HANDLE, wintypes.BOOL]
    return k


_NAMES = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
_LANGS = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, wintypes.WORD,
                            ctypes.c_void_p)


def _ref(name, keep):
    """A resource's name as Windows wants it: a number, or a pointer to the text."""
    if isinstance(name, int):
        return name
    buf = ctypes.create_unicode_buffer(name)
    keep.append(buf)
    return ctypes.addressof(buf)


def resources(exe, kinds=(RT_ICON, RT_GROUP_ICON, RT_VERSION)):
    """{(kind, name, language): bytes} of an exe; nothing in it runs."""
    k = _kernel()
    k.EnumResourceNamesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, _NAMES, ctypes.c_void_p]
    k.EnumResourceLanguagesW.argtypes = [wintypes.HMODULE, ctypes.c_void_p, ctypes.c_void_p, _LANGS, ctypes.c_void_p]
    module = k.LoadLibraryExW(exe, None, 0x2 | 0x20)        # as a data file and an image resource
    if not module:
        raise ctypes.WinError(ctypes.get_last_error())
    out = {}
    try:
        for kind in kinds:
            names = []

            def on_name(_m, _t, name, _p):
                names.append(name if name < 65536 else ctypes.wstring_at(name))
                return True
            k.EnumResourceNamesW(module, kind, _NAMES(on_name), None)
            for name in names:
                keep, langs = [], []

                def on_lang(_m, _t, _n, lang, _p):
                    langs.append(lang)
                    return True
                k.EnumResourceLanguagesW(module, kind, _ref(name, keep), _LANGS(on_lang), None)
                for lang in langs:
                    h = k.FindResourceExW(module, kind, _ref(name, keep), lang)
                    size = k.SizeofResource(module, h)
                    out[(kind, name, lang)] = ctypes.string_at(k.LockResource(k.LoadResource(module, h)), size)
    finally:
        k.FreeLibrary(module)
    return out


def program(exe, ico=os.path.join(BRANDING, "biruni.ico"), names=PROGRAM):
    """Biruni's icon and name inside the exe. Works on a copy, checks it, then puts it in place."""
    if not os.path.isfile(exe):
        return "NOT done: no " + exe
    old = resources(exe)
    images = ico_images(_read(ico))
    groups = sorted({(n, lang) for kind, n, lang in old if kind == RT_GROUP_ICON}, key=str)
    if not groups:
        return "NOT done: the program has no icon - check scripts/brand_engine.py"
    group = struct.pack("<HHH", 0, 1, len(images)) + b"".join(
        head + struct.pack("<IH", len(data), i + 1) for i, (head, data) in enumerate(images))
    want = {(RT_ICON, i + 1, groups[0][1]): data for i, (_h, data) in enumerate(images)}
    want.update({(RT_GROUP_ICON, n, lang): group for n, lang in groups})
    for key, data in old.items():
        if key[0] == RT_VERSION:
            want[key] = rename_version(data, names)
    if want == old:
        return "already Biruni's"
    new = exe + ".new"
    shutil.copy2(exe, new)
    try:
        k, keep = _kernel(), []
        h = k.BeginUpdateResourceW(new, False)
        if not h:
            raise ctypes.WinError(ctypes.get_last_error())
        done = all([k.UpdateResourceW(h, key[0], _ref(key[1], keep), key[2], None, 0)
                    for key in old if key not in want]
                   + [k.UpdateResourceW(h, key[0], _ref(key[1], keep), key[2], data, len(data))
                      for key, data in want.items()])
        if not k.EndUpdateResourceW(h, not done) or not done:
            raise ctypes.WinError(ctypes.get_last_error())
        if resources(new) != want:
            raise OSError("the changed program does not hold what was written")
        os.replace(new, exe)
    finally:
        if os.path.isfile(new):
            os.remove(new)
    return "icon and name changed"


def brand(engine):
    changed, missing = pictures(engine)
    text = f"{len(changed)} files changed" if changed else "already Biruni's"
    if missing:
        text += " (not in this engine: " + ", ".join(missing) + ")"
    return text + "; qgis-bin.exe: " + program(os.path.join(engine, "bin", "qgis-bin.exe"))
