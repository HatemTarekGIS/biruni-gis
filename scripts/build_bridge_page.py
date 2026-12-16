r"""Build the public Biruni sites (main site, photos site, and Google Drive link helper).

- Main site (`out`, https://biruni-gis.com/): dashboard (`d/`), live share (`s/`), living map (`m/`),
  seal (`v/`), portal (`portal/`), docs, `404.html`, `_headers`, and forwarding pages at `p/` and `r/`
  with `p/sw.js` unregistering old service workers.
- Photos site (`<out>-photos`, https://photos.biruni-gis.com/): the phone bridge page (`p/index.html` at
  bridge.PAGE_URL, with its strict CSP), its offline worker (`p/sw.js`), room code page (`r/index.html`),
  `index.html`, `404.html`, and `_headers`.
- Google Drive link page (`<out>-drive-helper`, https://drive.biruni-gis.com/): `link/index.html` and
  `_headers`.

Both `out` and `<out>-photos` get CSP applied and are signed (`release.json` and `release.sig`) with the
update-signing key (_secrets), so each office PC refuses links to an unreleased page (secure/door.py).
Pages added to `out` later (the showcase `paper/` page) need: build_bridge_page.py --sign-only

usage: engine\bin\python-qgis.bat scripts\build_bridge_page.py [out folder]   (default build\bridge-page)
       engine\bin\python-qgis.bat scripts\build_bridge_page.py --sign-only [out folder]
"""
import json
import os
import shutil
import sys

# a test's fake relays or fake Google must never reach a published page
_test = [v for v in ("BIRUNI_BRIDGE_RELAYS", "BIRUNI_BRIDGE_NTFY", "BIRUNI_BRIDGE_MQTT",
                     "BIRUNI_BRIDGE_TUNNEL", "BIRUNI_BRIDGE_OWN", "BIRUNI_BRIDGE_ORG",
                     "BIRUNI_MB_BASE",
                     "BIRUNI_DRIVE_API", "BIRUNI_DRIVE_HELPER", "BIRUNI_DRIVE_PARENT",
                     "BIRUNI_DRIVE_GSI") if os.environ.get(v)]
if _test:
    sys.exit("refusing to build with test settings: " + ", ".join(_test))

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))

from biruni.field_photos import bridge  # noqa: E402
from biruni.field_photos.room_page import room_page  # noqa: E402
from biruni.field_photos.drive_return import return_page as drive_return_page  # noqa: E402
from biruni.field_photos.server import all_phone_texts  # noqa: E402
from biruni.live_share.viewer import public_page as share_page  # noqa: E402
from biruni.living_paper import public_page as map_page  # noqa: E402
from biruni.seal.page import public_page as seal_page  # noqa: E402
from biruni.secure import csp, door  # noqa: E402

KEY = os.path.join(ROOT, "_secrets", "update-signing.key")
# further keys that also sign the release lists (release.sigs) once they exist: a spare key, or a key made for the site
MORE_KEYS = [os.path.join(ROOT, "_secrets", n) for n in ("site-signing.key", "update-signing-spare.key")]
args = [a for a in sys.argv[1:] if a != "--sign-only"]
out = args[0] if args else os.path.join(ROOT, "build", "bridge-page")
photos = os.path.normpath(out) + "-photos"

PHOTOS_INDEX_HTML = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer">'
    "<title>Biruni GIS</title></head>"
    "<body><p>Biruni GIS field photos. Scan the QR code from Biruni GIS to open this page.</p></body></html>"
)
NOT_FOUND_HTML = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer">'
    "<title>Biruni GIS</title></head>"
    "<body><p>Page not found.</p></body></html>"
)
HSTS = "Strict-Transport-Security: max-age=15552000"   # six months, no includeSubDomains / preload
PHOTOS_HEADERS = (
    "/*\n"
    "  Content-Security-Policy: frame-ancestors 'none'\n"
    "  X-Content-Type-Options: nosniff\n"
    "  Referrer-Policy: no-referrer\n"
    "  " + HSTS + "\n"
    "  Permissions-Policy: camera=(self), geolocation=(self), microphone=()\n"
    "\n"
    "/p/sw.js\n"
    "  Cache-Control: no-cache\n"
    "\n"
    "/p/scan.js\n"
    "  Content-Security-Policy: default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'none'\n"
    "  Content-Type: text/javascript\n"
)
MAIN_HEADERS = (
    "/*\n"
    "  Content-Security-Policy: frame-ancestors 'self'\n"
    "  X-Content-Type-Options: nosniff\n"
    "  " + HSTS + "\n"
)
HELPER_HEADERS = (
    "/*\n"
    "  Content-Security-Policy: frame-ancestors https://photos.biruni-gis.com\n"
    "  X-Content-Type-Options: nosniff\n"
    "  " + HSTS + "\n"
)


def _write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)


def _copy_icon(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(src, dst)


MANIFEST_JSON = (
    '{\n'
    ' "name": "Biruni GIS",\n'
    ' "short_name": "Biruni GIS",\n'
    ' "display": "standalone",\n'
    ' "background_color": "#0E1114",\n'
    ' "theme_color": "#12A594",\n'
    ' "icons": [\n'
    '  {"src": "icon.png", "sizes": "256x256", "type": "image/png", "purpose": "any maskable"},\n'
    '  {"src": "icon-512.png", "sizes": "1024x1024", "type": "image/png", "purpose": "any maskable"}\n'
    ' ]\n'
    '}\n'
)


def photos_headers(page):
    """_headers of the photos site. The page's own policy is also sent as a header (so it holds before any HTML is
    parsed) when it fits in a header line; the <meta> stays either way. A header cannot be longer than the host allows."""
    import re
    m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)"', page)
    head = PHOTOS_HEADERS
    if m and len(m.group(1)) < 2000:
        extra = "/p/\n  Content-Security-Policy: " + m.group(1) + "\n\n"
        head = head.replace("/p/sw.js\n", extra + "/p/sw.js\n", 1)
    return head


def sign(folder):
    if not os.path.isfile(KEY):
        print("NOT signed: no", KEY, "- every office PC will refuse links to these pages")
        return
    rel = door.sign_folder(folder, KEY, MORE_KEYS)
    print(f"signed {folder}/release.json: {len(rel['files'])} files, version {rel['version']}, seq {rel['seq']}")


if "--sign-only" in sys.argv[1:]:
    csp.apply_site(out)
    sign(out)
    if os.path.isdir(photos):
        csp.apply_site(photos, csp.photos_policies(), keep=("p/index.html",))
        sign(photos)
    sys.exit(0)

from biruni.field_photos import drive_page as _dp  # noqa: E402

_test = [v for v in _dp.TEST_VARS if os.environ.get(v)]
if _test:   # the test's fake Drive / sign-in would be built into the published pages
    sys.exit("NOT built: test settings are set (" + ", ".join(_test) + ")")
assert bridge.PAGE_URL == _dp.PARENT + "/p/"

texts = all_phone_texts()
page = bridge.phone_page(texts)
page = page.replace("<title>Biruni GIS</title>",
                    '<title>Biruni GIS</title><meta name="robots" content="noindex">'
                    '<meta name="referrer" content="no-referrer">')
# only its own script runs; it talks only to the relays and the Drive API, and frames only the Drive link page
page = bridge.with_csp(page, connect=(_dp.API,), frames=(_dp.HELPER,))

# ---- photos site (https://photos.biruni-gis.com/) ----------------------------------------------------------------
_write(os.path.join(photos, "p", "index.html"), page)
_write(os.path.join(photos, "p", "sw.js"), bridge.sw_js(bridge.sw_build_id(page)))   # opens without internet; one cache per release
_write(os.path.join(photos, "p", "scan.js"), bridge.scan_worker_js())
_copy_icon(bridge.scan_wasm_path(), os.path.join(photos, "p", "zxing_reader.wasm"))
_write(os.path.join(photos, "p", "manifest.webmanifest"), MANIFEST_JSON)
_copy_icon(os.path.join(ROOT, "docs", "site", "assets", "logo.png"), os.path.join(photos, "p", "icon.png"))
_copy_icon(
    os.path.join(ROOT, "app", "plugins", "biruni", "resources", "branding", "logo-1024.png"),
    os.path.join(photos, "p", "icon-512.png"),
)
_write(os.path.join(photos, "r", "index.html"), room_page())
# where Google's sign-in comes back for Biruni's Android app (DriveAuth.kt); no network, never cached
_write(os.path.join(photos, "p", "drive", "index.html"), drive_return_page())
_write(os.path.join(photos, "index.html"), PHOTOS_INDEX_HTML)
_write(os.path.join(photos, "404.html"), NOT_FOUND_HTML)
_write(os.path.join(photos, "_headers"), photos_headers(page))
# Biruni's Android app (android/): a QR link to /p/ opens the app, verified by its release certificate.
# The fingerprint is public (it is in every APK); the key itself stays in _secrets.
ANDROID_CERT_SHA256 = ("F7:DE:2A:25:24:A6:BA:F0:98:26:0C:13:8C:23:72:D4:"
                       "58:C9:8D:94:E5:D2:28:8D:1A:38:71:5A:49:CD:08:EE")
_write(os.path.join(photos, ".well-known", "assetlinks.json"), json.dumps([{
    "relation": ["delegate_permission/common.handle_all_urls"],
    "target": {"namespace": "android_app", "package_name": "com.biruni_gis.field",
               "sha256_cert_fingerprints": [ANDROID_CERT_SHA256]}}], indent=2) + "\n")
_write(os.path.join(photos, ".nojekyll"), "")   # GitHub Pages would skip the .well-known folder

# ---- main site (https://biruni-gis.com/) -------------------------------------------------------------------------
_write(os.path.join(out, "p", "index.html"), bridge.moved_page("https://photos.biruni-gis.com/p/"))
_write(os.path.join(out, "p", "sw.js"), bridge.SW_GONE_JS)
_write(os.path.join(out, "r", "index.html"), bridge.moved_page("https://photos.biruni-gis.com/r/"))
_write(os.path.join(out, "404.html"), NOT_FOUND_HTML)
_write(os.path.join(out, "_headers"), MAIN_HEADERS)
# the page a printed map's QR code opens (living_paper/) - no no-referrer: the map tiles need the origin
_write(os.path.join(out, "m", "index.html"), map_page())
# the page that shows a map shared live (live_share/)
_write(os.path.join(out, "s", "index.html"), share_page())
# the page that checks a sealed file (seal/)
_write(os.path.join(out, "v", "index.html"), seal_page())
_write(os.path.join(out, ".nojekyll"), "")
# the website's home page and its pictures (docs/site)
shutil.copytree(os.path.join(ROOT, "docs", "site"), out, dirs_exist_ok=True)
# the dashboard's public page (d/) and the portal viewer (portal/)
from biruni.dashboard.page import write_public_page  # noqa: E402

write_public_page(out)
try:
    from biruni.portal.page import build_bridge_viewer  # noqa: E402

    build_bridge_viewer(out)
except ImportError:
    pass
print(f"{photos}: p/index.html ({len(page) // 1024} KB, {len(texts)} languages)")

# ---- Google Drive link helper (https://drive.biruni-gis.com/) ----------------------------------------------------
helper = _dp.helper_page(texts)
assert ("https://www.googleapis.com" in helper and "https://accounts.google.com/gsi/client" in helper
        and "127.0.0.1" not in helper and "localhost" not in helper), "the link page must point at Google"
assert "accounts.google.com" not in page, "the photo page must not load Google's script"
helper_root = os.path.normpath(out) + "-drive-helper"
_write(os.path.join(helper_root, "link", "index.html"), helper)
from biruni.pubmap import signin_page  # noqa: E402

desktop = signin_page.page()
assert "https://accounts.google.com/gsi/client" in desktop and "localhost" not in desktop
_write(os.path.join(helper_root, "desktop", "index.html"), desktop)     # Biruni on a computer signs in here
_write(os.path.join(helper_root, "_headers"), HELPER_HEADERS + "/desktop/*\n  Content-Security-Policy: frame-ancestors 'none'\n")
print(f"{os.path.join(helper_root, 'link', 'index.html')} "
      "(the Google Drive link page: publish it to the biruni-drive repository)")

csp.apply_site(out)
sign(out)
csp.apply_site(photos, csp.photos_policies(), keep=("p/index.html",))
sign(photos)
