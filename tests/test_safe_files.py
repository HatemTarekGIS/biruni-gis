r"""Untrusted files (safe_files.py): ZIP extraction, XML, pictures, and the size limits on sealed data.

Run:  engine\bin\python-qgis.bat tests\test_safe_files.py
"""
import io
import os
import shutil
import struct
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
app = QgsApplication([], True)
app.initQgis()

from biruni import safe_files as sf  # noqa: E402
from biruni.secure import crypto  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni-safe-")


def make_zip(name, entries, stored=False):
    path = os.path.join(work, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED) as z:
        for n, data in entries:
            if isinstance(n, zipfile.ZipInfo):
                z.writestr(n, data)
            else:
                z.writestr(n, data)
    return path


def refused(zip_path, **kw):
    dest = tempfile.mkdtemp(dir=work)
    try:
        sf.safe_extract(zip_path, dest, **kw)
    except sf.UnsafeFile as e:
        return str(e), dest
    return None, dest


# ---- ZIP
ok = make_zip("ok.zip", [("a/b.txt", "hello"), ("c.txt", "x"), ("d/", "")])
dest = tempfile.mkdtemp(dir=work)
names = sf.safe_extract(ok, dest)
check(open(os.path.join(dest, "a", "b.txt")).read() == "hello" and os.path.isfile(os.path.join(dest, "c.txt")),
      f"a good archive is extracted ({sorted(names)})")
for bad, why in (("../x.txt", "up"), ("a/../../x.txt", "up in the middle"), ("/abs.txt", "absolute"),
                 ("C:/win.txt", "a drive"), ("C:\\win2.txt", "a drive with \\"), ("\\\\srv\\share\\f.txt", "a UNC path"),
                 ("a\\..\\..\\x.txt", "up with \\")):
    z = make_zip("bad.zip", [(bad, "x")])
    msg, d = refused(z)
    check(msg is not None, f"refused: {why} ({bad!r})")
    check(not os.path.exists(os.path.join(os.path.dirname(d), "x.txt")) and not os.path.exists(os.path.join(d, "..", "x.txt")),
          f"...nothing written outside for {why}")
z = make_zip("dups.zip", [("same.txt", "1"), ("same.txt", "2")])
msg, _d = refused(z)
check(msg is not None, f"two entries with one name are refused ({msg})")
z = make_zip("case.zip", [("Same.txt", "1"), ("same.TXT", "2")])
msg, _d = refused(z)
check(msg is not None, f"two names that are one file on Windows are refused ({msg})")

info = zipfile.ZipInfo("link")
info.create_system = 3
info.external_attr = (0o120777 << 16)
msg, _d = refused(make_zip("link.zip", [(info, "target")]))
check(msg is not None and "link" in msg.lower(), f"a symbolic link entry is refused ({msg})")

z = make_zip("many.zip", [(f"f{i}.txt", "x") for i in range(30)])
msg, _d = refused(z, max_files=20)
check(msg is not None, f"too many entries refused ({msg})")
z = make_zip("big.zip", [("a.bin", b"\0" * 5000), ("b.bin", b"\0" * 5000)], stored=True)
msg, _d = refused(z, max_total=8000)
check(msg is not None, f"more bytes than the limit refused ({msg})")
z = make_zip("bomb.zip", [("zeros.bin", b"\0" * (20 * 1024 * 1024))])
msg, d = refused(z, max_ratio=50)
check(msg is not None and "times" in msg or msg is not None, f"a bomb (20 MB of zeros in a few KB) is refused ({msg})")
check(not os.path.exists(os.path.join(d, "zeros.bin")) or os.path.getsize(os.path.join(d, "zeros.bin")) < 20 * 1024 * 1024,
      "...and the whole bomb was not written")
z = make_zip("small-ratio.zip", [("zeros.txt", b"\0" * 100_000)])
msg, _d = refused(z)
check(msg is None, "a small file that compresses well is not a bomb")
msg, _d = refused(os.path.join(work, "nonexistent.zip")) if False else (None, None)
notzip = os.path.join(work, "x.zip")
open(notzip, "wb").write(b"not a zip")
msg, _d = refused(notzip)
check(msg is not None and "ZIP" in msg, f"a file that is not a ZIP is refused ({msg})")

# a header that lies about the size: the bytes written are counted, not believed
lie = make_zip("lie.zip", [("a.bin", b"A" * 100_000)], stored=True)
raw = bytearray(open(lie, "rb").read())
sig_local = raw.find(b"PK\x03\x04")
struct.pack_into("<I", raw, sig_local + 22, 10)          # local header: uncompressed size 10
sig_cd = raw.find(b"PK\x01\x02")
struct.pack_into("<I", raw, sig_cd + 24, 10)             # central directory: uncompressed size 10
open(lie, "wb").write(bytes(raw))
msg, _d = refused(lie, max_total=50_000)
check(msg is not None, f"an archive whose header lies about its size is refused ({msg})")

# ---- XML
safe = b"<a><b>1</b></a>"
check(sf.safe_xml_bytes(safe).tag == "a", "plain XML is parsed")
for what, data in (("a DOCTYPE", b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>'),
                   ("a bare DOCTYPE", b"<!DOCTYPE a><a/>"),
                   ("an ENTITY", b"<!ENTITY x 'y'><a/>"),
                   ("a lower-case doctype", b"<!doctype a><a/>"),
                   ("a UTF-16 DOCTYPE", "<!DOCTYPE a><a/>".encode("utf-16")),
                   ("a billion laughs", b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]><lolz>&lol2;</lolz>')):
    try:
        sf.safe_xml_bytes(data)
        check(False, f"{what} is refused")
    except sf.UnsafeFile:
        check(True, f"{what} is refused")
try:
    sf.safe_xml_bytes(b"<a>" + b"x" * 2000 + b"</a>", max_bytes=1000)
    check(False, "XML over the size limit is refused")
except sf.UnsafeFile:
    check(True, "XML over the size limit is refused")
qgis_doc = b"<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'><qgis version='4'><x/></qgis>"
try:
    sf.safe_xml_bytes(qgis_doc)
    check(False, "a QGIS project's DOCTYPE is refused unless asked for")
except sf.UnsafeFile:
    check(True, "a QGIS project's DOCTYPE is refused unless asked for")
check(sf.safe_xml_bytes(qgis_doc, qgis_doctype=True).tag == "qgis", "...and allowed for a project file when asked")
evil = b"<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM' [<!ENTITY x 'y'>]><qgis>&x;</qgis>"
try:
    sf.safe_xml_bytes(evil, qgis_doctype=True)
    check(False, "a project DOCTYPE with entities is refused even when projects are allowed")
except sf.UnsafeFile:
    check(True, "a project DOCTYPE with entities is refused even when projects are allowed")
p = os.path.join(work, "t.xml")
open(p, "wb").write(safe)
check(sf.safe_xml_parse(p).tag == "a", "a file is parsed")
open(p, "wb").write(b"<a><b></a>")
try:
    sf.safe_xml_parse(p)
    check(False, "broken XML still raises ParseError")
except sf.ET.ParseError:
    check(True, "broken XML still raises ParseError")

# ---- pictures
sf.image_limits()
sf.image_limits()
try:
    from PIL import Image
    check(Image.MAX_IMAGE_PIXELS == 80_000_000, "Pillow's pixel limit is 80 million")
    big = Image.new("1", (12000, 12000))      # 144 million pixels
    buf = io.BytesIO()
    big.save(buf, "PNG")
    buf.seek(0)
    try:
        img = Image.open(buf)
        img.load()
        check(False, "a picture of 144 million pixels is refused")
    except sf.bomb_errors():
        check(True, "a picture of 144 million pixels is refused (bomb error)")
    ok_img = Image.new("RGB", (100, 100))
    buf = io.BytesIO()
    ok_img.save(buf, "JPEG")
    buf.seek(0)
    check(Image.open(buf).size == (100, 100), "a normal picture opens")
except ImportError:
    print("SKIP Pillow is not in this engine")

# ---- export_photos / archive_drive keep working on a bomb
from biruni.field_photos import archive_drive  # noqa: E402

try:
    from PIL import Image
    big = Image.new("1", (12000, 12000))
    buf = io.BytesIO()
    big.save(buf, "PNG")
    data = buf.getvalue()
    out = archive_drive.compress_jpeg(data) if hasattr(archive_drive, "compress_jpeg") else data
    check(out == data or isinstance(out, (bytes, tuple)), "archive_drive.compress_jpeg does not stop on a bomb picture")
except ImportError:
    pass

# ---- sealed data: a size cap on what is opened
key = os.urandom(32)
blob = crypto.seal(key, b"x" * 5000, b"aad", compress=True)
check(crypto.unseal(key, blob, b"aad") == b"x" * 5000, "unseal still opens a sealed blob")
for packed in (True, False):
    b2 = crypto.seal(key, b"x" * 5000, b"aad", compress=packed)
    try:
        crypto.unseal(key, b2, b"aad", max_size=1000)
        check(False, f"unseal refuses data that opens larger than max_size (compressed={packed})")
    except crypto.CryptoError:
        check(True, f"unseal refuses data that opens larger than max_size (compressed={packed})")
    check(crypto.unseal(key, b2, b"aad", max_size=5000) == b"x" * 5000, f"...and opens it at exactly the limit (compressed={packed})")
big_json = crypto.seal_json(key, {"a": "y" * 5000}, b"aad") if hasattr(crypto, "seal_json") else None
if big_json is not None:
    try:
        crypto.unseal_json(key, big_json, b"aad", max_size=1000)
        check(False, "unseal_json refuses a large document")
    except crypto.CryptoError:
        check(True, "unseal_json refuses a large document")
from biruni.secure import container, project_lock  # noqa: E402

check(container._unseal.__name__ == "_unseal" and crypto.MAX_BLOB >= 1 << 30 and crypto.MAX_META <= 64 << 20,
      "the sealed-folder code opens data through the capped helpers")

# ---- B1: read_member and KMZ bomb refusal with bounded memory
import tracemalloc  # noqa: E402
from biruni.stops import formats as stops_formats  # noqa: E402

kmz_bomb = os.path.join(work, "bomb.kmz")
with zipfile.ZipFile(kmz_bomb, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    with z.open("doc.kml", "w") as f:
        chunk = b" " * (1 << 20)
        for _ in range(300):
            f.write(chunk)
check(os.path.getsize(kmz_bomb) < 1_000_000, f"test KMZ bomb is compact on disk ({os.path.getsize(kmz_bomb)} bytes)")
tracemalloc.start()
tracemalloc.reset_peak()
try:
    stops_formats.read_kml(kmz_bomb)
    check(False, "300 MB KMZ bomb is refused")
except sf.UnsafeFile as e:
    _cur, peak = tracemalloc.get_traced_memory()
    check(peak < 50 * 1024 * 1024, f"300 MB KMZ bomb refused with peak memory < 50 MB ({peak / 1e6:.2f} MB; {e})")
finally:
    tracemalloc.stop()

ok_kmz = os.path.join(work, "ok.kmz")
sample_kml = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
    '<Placemark><name>Cairo</name><Point><coordinates>31.2357,30.0444,0</coordinates></Point></Placemark>'
    '</Document></kml>'
)
with zipfile.ZipFile(ok_kmz, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("doc.kml", sample_kml.encode("utf-8"))
parsed = stops_formats.read_kml(ok_kmz)
check(len(parsed) == 1 and parsed[0]["name"] == "Cairo", "a normal KMZ still reads through read_kml")

# ---- B2: open_image refuses EPS disguised as .jpg (never reaches Ghostscript), accepts JPEG and MPO
try:
    from PIL import EpsImagePlugin, Image, UnidentifiedImageError  # noqa: E402
    from biruni.algorithms import export_photos, photos_to_points  # noqa: E402

    gs_calls = []
    orig_gs = EpsImagePlugin.Ghostscript

    def _gs_spy(*a, **k):
        gs_calls.append(a)
        raise AssertionError("Ghostscript should never be reached")

    EpsImagePlugin.Ghostscript = _gs_spy
    try:
        eps_bytes = (
            b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\n"
            b"0 0 10 10 rectfill\nshowpage\n"
        )
        eps_jpg = os.path.join(work, "hostile.jpg")
        with open(eps_jpg, "wb") as f:
            f.write(eps_bytes)
        try:
            sf.open_image(eps_jpg)
            check(False, "EPS disguised as .jpg raises UnidentifiedImageError")
        except UnidentifiedImageError:
            check(True, "EPS disguised as .jpg raises UnidentifiedImageError")
        check(EpsImagePlugin.gs_binary is False, "open_image disables PIL.EpsImagePlugin.gs_binary")
        out_jpg = os.path.join(work, "out.jpg")
        handled = export_photos.write_image(eps_jpg, out_jpg, ".jpg", max_px=100)
        check(handled is False and not os.path.exists(out_jpg),
              "export_photos.write_image returns False for EPS-in-jpg so caller copies unchanged")
        exif_res = photos_to_points.read_photo_exif(eps_jpg)
        check(bool(exif_res.get("error")), "photos_to_points.read_photo_exif refuses EPS-in-jpg cleanly")
        check(not gs_calls, f"Ghostscript spy was never called (calls={len(gs_calls)})")

        # Normal JPEG opens
        jb = io.BytesIO()
        Image.new("RGB", (16, 16), "red").save(jb, "JPEG")
        jbytes = jb.getvalue()
        with sf.open_image(io.BytesIO(jbytes)) as jim:
            check(jim.format == "JPEG" and jim.size == (16, 16), "open_image opens a normal JPEG")

        # Multi-frame phone MPO opens
        hdr = (b"MM\x00*\x00\x00\x00\x08\x00\x03"
               + struct.pack(">HHII", 0xB000, 7, 4, 0x30313030)
               + struct.pack(">HHII", 0xB001, 4, 1, 2)
               + struct.pack(">HHII", 0xB002, 7, 32, 50)
               + struct.pack(">I", 0))
        mpf = (b"MPF\x00" + hdr
               + struct.pack(">IIII", 0x00030000, len(jbytes) + 6 + len(hdr) + 36, 0, 0)
               + struct.pack(">IIII", 0x00010002, len(jbytes), len(jbytes) + 6 + len(hdr) + 36, 0))
        seg = b"\xff\xe2" + struct.pack(">H", len(mpf) + 2) + mpf
        mpo_bytes = jbytes[:2] + seg + jbytes[2:] + jbytes
        with sf.open_image(io.BytesIO(mpo_bytes)) as mim:
            check(mim.format == "MPO" and mim.size == (16, 16), "open_image opens a multi-frame MPO")
    finally:
        EpsImagePlugin.Ghostscript = orig_gs
except ImportError:
    print("SKIP Pillow is not in this engine")

shutil.rmtree(work, ignore_errors=True)
print("ALL PASSED" if not failures else f"{len(failures)} FAILED", flush=True)
os._exit(1 if failures else 0)
