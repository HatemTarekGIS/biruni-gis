"""The static site of the viewer (https://map.biruni-gis.com/): written to a folder that the host serves as it is.
Nothing runs on the server and nothing is asked of any Biruni server, so a crowd of readers costs nothing."""
import hashlib
import os
import re
import shutil

from ..share import offline_maps as om

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
LOGO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "branding", "logo.svg")
OSM = "https://tile.openstreetmap.org"
DRIVE = "https://www.googleapis.com"         # published maps are read from their publisher's Google Drive
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; font-src 'self'; "
       f"worker-src 'self'; connect-src 'self' {OSM} {DRIVE}; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex",
    "Referrer-Policy": "strict-origin",        # the tile server asks for the site's name; the rest never leaves
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(self), camera=(), microphone=()",
    "Strict-Transport-Security": "max-age=15552000",
}


def headers_file():
    return "/*\n" + "".join(f"  {k}: {v}\n" for k, v in HEADERS.items())


# The key that reads link-shared files stays out of this public repository: the host holds it as a variable and runs
# this script (its "build command"). blocked.txt, kept by hand: SHA-256 of the Drive ids of maps that were reported.
BUILD_SH = r"""#!/bin/sh
key="$DRIVE_KEY"; on="${DRIVE_ENABLED:-true}"
case "$key" in *[!A-Za-z0-9_-]*) key="";; esac
[ "$on" = "true" ] || on=false
list=$(grep -E '^[0-9a-f]{64}$' blocked.txt 2>/dev/null | sed 's/.*/"&"/' | paste -sd, -)
printf '{"key":"%s","driveEnabled":%s,"blocked":[%s]}\n' "$key" "$on" "$list" > config.json
"""


def _stamp(html, folder):
    """A page with the content's hash in the address of its scripts and styles: the host lets browsers keep those
    for hours, and a new page must never run with an old script."""
    def tag(m):
        with open(os.path.join(folder, *m.group(2).split("/")), "rb") as f:
            return f'{m.group(1)}{m.group(2)}?v={hashlib.sha256(f.read()).hexdigest()[:10]}"'

    return re.sub(r'((?:src|href)=")([\w/.-]+\.(?:js|css))"', tag, html)


def _versioned(out):
    with open(os.path.join(WEB, "index.html"), encoding="utf-8") as f:
        return _stamp(f.read(), out)


def write_dashboards(out):
    """The viewer of published dashboards, at <site>/d/: the page's own drawing code (dashboard/page.py), the files of
    web/d/ and the shared lib/bpack.mjs. -> the relative paths written"""
    from ..dashboard import page as dpage

    folder = os.path.join(out, "d")
    os.makedirs(folder, exist_ok=True)
    done = []
    src = os.path.join(WEB, "d")
    for n in sorted(os.listdir(src)):
        shutil.copyfile(os.path.join(src, n), os.path.join(folder, n))
        done.append("d/" + n)
    made = dpage.static_files()
    for n, text in made.items():
        if n != "index.html":
            with open(os.path.join(folder, n), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            done.append("d/" + n)
    _pin(out, "d/boot.js")
    with open(os.path.join(folder, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(_stamp(made["index.html"], folder))
    return done + ["d/index.html"]


SHARED = ("lib/bpack.mjs",)                 # code of the viewers (the map's and the dashboard's): written once
_IMPORT = re.compile(r"""(from ')((?:\.\.?/)+[\w./-]+\.m?js)(')""")


def _pin(out, rel):
    """A module imported by a script of the site carries the module's hash in its address, so a new script never runs
    with an old module kept by the browser."""
    path = os.path.join(out, *rel.split("/"))

    def tag(m):
        with open(os.path.normpath(os.path.join(os.path.dirname(path), m.group(2))), "rb") as f:
            return f"{m.group(1)}{m.group(2)}?v={hashlib.sha256(f.read()).hexdigest()[:10]}{m.group(3)}"

    with open(path, encoding="utf-8") as f:
        text = _IMPORT.sub(tag, f.read())
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def write_site(out):
    """-> the relative paths written"""
    om.copy_web_assets(out)
    done = [r for _s, r in om.ASSETS]
    for n in sorted(os.listdir(WEB)):
        if os.path.isfile(os.path.join(WEB, n)):
            shutil.copyfile(os.path.join(WEB, n), os.path.join(out, n))
            done.append(n)
    for rel in SHARED:
        shutil.copyfile(os.path.join(WEB, *rel.split("/")), os.path.join(out, *rel.split("/")))
        done.append(rel)
    _pin(out, "app.js")
    shutil.copyfile(LOGO, os.path.join(out, "logo.svg"))
    for name, text in (("index.html", _versioned(out)), ("_headers", headers_file()), ("build.sh", BUILD_SH), ("404.html", (
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
            "<title>Biruni GIS</title></head><body><p>Page not found.</p></body></html>\n"))):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    return done + write_dashboards(out) + ["logo.svg", "_headers", "build.sh", "404.html"]
