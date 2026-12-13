r"""Company identity core (field_photos/brand.py).

Tests:
- no Qt/QGIS import at module import time
- text cleaning vectors (bidi RLO, zero-width, tag chars, URL, biruni in AR/EN, limits)
- colour derivation vectors, WCAG contrast invariants, adjusted flag
- logo pipeline: JPEG ok, PNG ok, metadata stripped, SVG refused, GIF refused,
  oversize >5 MB refused, 10000x10000 header refused without decoding, noisy image <= 16 KB
- storage (load/save/set_brand/clear_brand), atomic writes, seq floor
- sign & verify (BRBR1|): ok, bad signature, wrong prefix, wrong room, wrong pin,
  no pin (no TOFU), rollback (seq <= last_seq), oversize (> 1500 bytes), tamper
- fragment() length rule (&bc always, &bn only when urlencoded <= 90 chars)
- merge() higher seq wins and advances seq
- make_icons() renders requested sizes with logo centred on accent background

Run:  engine\bin\python-qgis.bat tests\test_brand.py
"""
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import brand, bridge, recipients  # noqa: E402

failures = []
passed = 0


def check(cond, msg):
    global passed
    if cond:
        passed += 1
        print("PASS " + msg, flush=True)
    else:
        failures.append(msg)
        print("FAIL " + msg, flush=True)


def refused_code(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ValueError as e:
        return str(e)
    return ""


def _contrast(h1, h2):
    def rgb(hx):
        hx = hx.lstrip("#")
        return (int(hx[0:2], 16), int(hx[2:4], 16), int(hx[4:6], 16))

    return brand._contrast_ratio(rgb(h1), rgb(h2))


def _make_png_bomb(w, h):
    """Build a tiny (~100 byte) PNG whose IHDR claims w x h pixels."""
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    idat = zlib.compress(b"\x00" * 64)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class FakeSettings:
    def __init__(self):
        self.d = {}

    def value(self, k, default=None):
        return self.d.get(k, default)

    def setValue(self, k, v):
        self.d[k] = v


# 1. No Qt/QGIS import at module import time
probe = subprocess.run(
    [
        sys.executable,
        "-c",
        (
            f"import sys; sys.path.insert(0, {os.path.join(ROOT, 'app', 'plugins')!r}); "
            "import biruni.field_photos.brand as b; "
            "bad = [m for m in sys.modules if 'PyQt' in m or m == 'qgis' or m.startswith('qgis.')]; "
            "print(','.join(bad)); sys.exit(1 if bad else 0)"
        ),
    ],
    capture_output=True,
    text=True,
    timeout=30,
)
check(
    probe.returncode == 0,
    f"no Qt or qgis imported at brand.py import time (leaked={probe.stdout.strip()!r} err={probe.stderr.strip()[:120]!r})",
)

# 2. Shared vectors: text cleaning + colour derivation
with open(os.path.join(HERE, "brand_vectors.json"), encoding="utf-8") as f:
    vectors = json.load(f)

for vec in vectors["clean"]:
    vid = vec["id"]
    if "error" in vec:
        code = refused_code(brand.clean, vec["in"])
        check(code == vec["error"], f"clean vector [{vid}] rejected with {vec['error']} (got {code!r})")
    else:
        got = brand.clean(vec["in"])
        check(got == vec["out"], f"clean vector [{vid}] matches expected ({got})")

for vec in vectors["derive"]:
    ac = vec["ac"]
    if "error" in vec:
        code = refused_code(brand.derive, ac)
        check(code == vec["error"], f"derive vector [{ac!r}] rejected with {vec['error']} (got {code!r})")
    else:
        got = brand.derive(ac)
        ok_eq = got == vec["out"]
        c_light = _contrast(got["light"], "#FFFFFF")
        c_dark = _contrast(got["dark"], "#171B20")
        c_print = _contrast(got["print"], "#FFFFFF")
        c_ink_b = _contrast(got["light"], "#000000")
        c_ink_w = _contrast(got["light"], "#FFFFFF")
        expected_ink = "#000000" if c_ink_b > c_ink_w else "#FFFFFF"
        ok_wcag = (c_light >= 3.0 and c_dark >= 4.5 and c_print >= 4.5 and got["ink"] == expected_ink)
        check(
            ok_eq and ok_wcag,
            f"derive vector [{ac!r}] matches + WCAG ok (L={c_light:.2f} D={c_dark:.2f} P={c_print:.2f} adj={got['adjusted']})",
        )

work = tempfile.mkdtemp(prefix="biruni_brand_")
try:
    # 3. Logo pipeline (lazy Qt)
    from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402

    # 3a. Valid JPEG input
    jpg_path = os.path.join(work, "logo.jpg")
    img_jpg = QImage(320, 160, QImage.Format.Format_RGB888)
    img_jpg.fill(QColor("#2563EB"))
    img_jpg.save(jpg_path, "JPEG", 90)
    phone_png, src_png, meta = brand.prepare_logo(jpg_path)
    check(
        phone_png.startswith(b"\x89PNG\r\n\x1a\n")
        and src_png.startswith(b"\x89PNG\r\n\x1a\n")
        and len(phone_png) <= 16384
        and meta["h"] == hashlib.sha256(phone_png).hexdigest()
        and meta["n"] == len(phone_png)
        and meta["px"] == [192, 96],
        f"prepare_logo JPEG ok -> PNG <=192px & <=16KB (meta={meta})",
    )

    # 3b. Valid large PNG with tEXt metadata + transparency: metadata stripped, src <= 1024 px, phone <= 192 px
    png_path = os.path.join(work, "big.png")
    img_big = QImage(1600, 800, QImage.Format.Format_RGBA8888)
    img_big.fill(QColor(0, 0, 0, 0))
    for y in range(200, 600):
        for x in range(300, 1300):
            img_big.setPixelColor(x, y, QColor(18, 165, 148, 255))
    img_big.setText("Comment", "SECRET_EXIF_MARKER")
    img_big.save(png_path, "PNG")
    p_png, s_png, p_meta = brand.prepare_logo(png_path)
    src_check = QImage.fromData(s_png, "PNG")
    check(
        b"SECRET_EXIF_MARKER" not in p_png
        and b"SECRET_EXIF_MARKER" not in s_png
        and src_check.width() == 1024
        and src_check.height() == 512
        and p_meta["px"][0] <= 192
        and p_meta["px"][1] <= 192
        and len(p_png) <= 16384,
        f"prepare_logo large PNG stripped metadata, src=1024x512, phone={p_meta}",
    )

    # 3c. High-entropy noisy 512x512 PNG still squeezed to <= 16 KB
    noisy_path = os.path.join(work, "noisy.png")
    rng = bytearray(os.urandom(512 * 512 * 4))
    img_noisy = QImage(bytes(rng), 512, 512, 512 * 4, QImage.Format.Format_RGBA8888).copy()
    img_noisy.save(noisy_path, "PNG")
    n_png, _, n_meta = brand.prepare_logo(noisy_path)
    check(
        len(n_png) <= 16384 and n_meta["n"] == len(n_png) and n_meta["px"][0] <= 192 and n_meta["px"][1] <= 192,
        f"prepare_logo noisy image fits <=16 KB (bytes={len(n_png)}, px={n_meta['px']})",
    )

    # 3d. SVG refused
    svg_path = os.path.join(work, "logo.svg")
    with open(svg_path, "wb") as f:
        f.write(b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64"/></svg>')
    check(refused_code(brand.prepare_logo, svg_path) == "unsupported_logo_format", "prepare_logo refuses SVG")

    # 3e. GIF refused
    gif_path = os.path.join(work, "logo.gif")
    with open(gif_path, "wb") as f:
        f.write(b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;")
    check(refused_code(brand.prepare_logo, gif_path) == "unsupported_logo_format", "prepare_logo refuses GIF")

    # 3f. Oversize file (> 5 MB) refused before decode
    huge_path = os.path.join(work, "huge.png")
    with open(huge_path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + b"\x00" * (5 * 1024 * 1024 + 10))
    check(refused_code(brand.prepare_logo, huge_path) == "logo_too_large", "prepare_logo refuses >5 MB file")

    # 3g. 10000x10000 PNG bomb header refused without decoding
    bomb_path = os.path.join(work, "bomb.png")
    with open(bomb_path, "wb") as f:
        f.write(_make_png_bomb(10000, 10000))
    t0 = time.perf_counter()
    bomb_code = refused_code(brand.prepare_logo, bomb_path)
    elapsed = time.perf_counter() - t0
    check(
        bomb_code == "logo_dimensions_too_large" and elapsed < 1.0,
        f"prepare_logo refuses 10000x10000 bomb header without decoding ({bomb_code}, {elapsed:.3f}s)",
    )

    # 4. Storage, set_brand, clear_brand, fragment, icons
    folder = os.path.join(work, "office")
    st = FakeSettings()
    key = bridge.new_key()
    sk, pin = bridge.identity(key, settings=st)

    check(brand.load(folder)["seq"] == 0 and brand.signed(key, folder=folder, settings=st) is None,
          "fresh folder: seq=0 and signed() is None")
    check(brand.fragment(folder=folder) == "", "fresh folder: fragment() is empty")

    doc1 = brand.set_brand("Nile Survey Co.", "Field data collection", "#2563eb", jpg_path, folder=folder)
    check(
        doc1["seq"] >= int(time.time() // 60)
        and doc1["n"] == "Nile Survey Co."
        and doc1["ac"] == "2563EB"
        and doc1["lg"] == meta
        and os.path.isfile(brand.logo_path(folder))
        and os.path.isfile(brand.logo_src_path(folder)),
        f"set_brand saves brand.json and logos atomically (seq={doc1['seq']})",
    )

    # Fragment length rule
    frag1 = brand.fragment(folder=folder)
    check(
        frag1 == "&bc=2563EB&bn=" + urllib.parse.quote("Nile Survey Co.", safe=""),
        f"fragment includes &bc and &bn when encoded name <= 90 chars ({frag1})",
    )

    # Long Arabic name -> percent-encoded > 90 chars -> &bn omitted, &bc kept
    long_ar = "مكتب الهندسة المساحية الحديثة"  # 29 chars -> >130 urlencoded chars
    assert len(long_ar) <= 40 and len(urllib.parse.quote(long_ar, safe="")) > 90
    doc2 = brand.set_brand(long_ar, "", "DC2626", None, folder=folder)
    check(doc2["seq"] > doc1["seq"] and doc2["lg"] == meta, "set_brand with logo=None preserves existing logo and bumps seq")
    frag2 = brand.fragment(folder=folder)
    check(frag2 == "&bc=DC2626", f"fragment omits &bn when urlencoded name > 90 chars ({frag2})")

    # Default accent when brand has name only (ac == "")
    brand.set_brand("Alpha", "", "", None, folder=folder)
    check(brand.fragment(folder=folder) == "&bc=12A594&bn=Alpha", "fragment uses default #12A594 when ac is empty")

    # make_icons
    icons = brand.make_icons((192, 512), folder=folder)
    ic192 = QImage.fromData(icons[192], "PNG")
    ic512 = QImage.fromData(icons[512], "PNG")
    c_center = ic192.pixelColor(96, 96)
    check(
        set(icons.keys()) == {192, 512}
        and ic192.width() == 192 and ic192.height() == 192
        and ic512.width() == 512 and ic512.height() == 512
        and ic192.pixelColor(2, 2).name().upper() == "#12A594"
        and abs(c_center.red() - 0x25) <= 4
        and abs(c_center.green() - 0x63) <= 4
        and abs(c_center.blue() - 0xEB) <= 4,
        f"make_icons renders 192 and 512 PNGs with logo centred on accent background (center={c_center.name().upper()})",
    )

    # remove_logo=True removes logo files and clears lg
    doc3 = brand.set_brand("Alpha", "Hello", "16A34A", None, remove_logo=True, folder=folder)
    check(
        doc3["lg"] is None and not os.path.exists(brand.logo_path(folder)) and not os.path.exists(brand.logo_src_path(folder)),
        "set_brand(remove_logo=True) clears lg and deletes logo files",
    )

    # 5. Sign & verify (BRBR1|)
    l_str = brand.build(key, folder=folder)
    l_obj = json.loads(l_str)
    check(
        l_str == json.dumps(l_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        and l_obj["v"] == 1
        and l_obj["room"] == key[:12]
        and l_obj["seq"] == doc3["seq"]
        and len(l_str.encode("utf-8")) <= 1500,
        "build(key) returns canonical JSON <= 1500 bytes bound to key[:12]",
    )

    env = brand.signed(key, folder=folder, settings=st)
    check(isinstance(env, dict) and set(env.keys()) == {"l", "ip", "is"}, "signed(key) returns {l, ip, is}")

    verified = brand.verify(env, key, pin)
    check(
        verified is not None and verified["n"] == "Alpha" and verified["ac"] == "16A34A" and verified["seq"] == doc3["seq"],
        "verify accepts valid signed envelope",
    )

    # Refusals
    other_key = bridge.new_key()
    other_sk, other_pin = bridge.identity(other_key, settings=st)

    check(
        brand.verify(env, other_key, pin) is None
        and refused_code(brand.verify, env, other_key, pin, strict=True) == "wrong_room",
        "verify refuses wrong room",
    )
    check(
        brand.verify(env, key, other_pin) is None
        and refused_code(brand.verify, env, key, other_pin, strict=True) == "wrong_pin",
        "verify refuses wrong pin",
    )
    check(
        brand.verify(env, key, "") is None
        and brand.verify(env, key, None) is None
        and refused_code(brand.verify, env, key, "", strict=True) == "no_pin",
        "verify refuses missing pin (no TOFU)",
    )
    check(
        brand.verify(env, key, pin, last_seq=doc3["seq"]) is None
        and refused_code(brand.verify, env, key, pin, last_seq=doc3["seq"], strict=True) == "rollback"
        and brand.verify(env, key, pin, last_seq=doc3["seq"] + 5) is None
        and refused_code(brand.verify, env, key, pin, last_seq=doc3["seq"] + 5, strict=True) == "rollback",
        "verify refuses rollback (seq <= last_seq)",
    )

    tampered = dict(env, l=env["l"].replace('"Alpha"', '"Omega"'))
    check(
        brand.verify(tampered, key, pin) is None
        and refused_code(brand.verify, tampered, key, pin, strict=True) == "bad_signature",
        "verify refuses tampered payload (bad signature)",
    )

    wrong_pref_ip, wrong_pref_sig = recipients.sign_with(sk, env["l"], prefix="BRPL1|")
    check(
        brand.verify({"l": env["l"], "ip": wrong_pref_ip, "is": wrong_pref_sig}, key, pin) is None
        and refused_code(brand.verify, {"l": env["l"], "ip": wrong_pref_ip, "is": wrong_pref_sig}, key, pin, strict=True)
        == "bad_signature",
        "verify refuses signature made with wrong prefix (BRPL1| instead of BRBR1|)",
    )

    forged_ip, forged_sig = recipients.sign_with(other_sk, env["l"], prefix=brand.SIGN_PREFIX)
    check(
        brand.verify({"l": env["l"], "ip": forged_ip, "is": forged_sig}, key, pin) is None
        and refused_code(brand.verify, {"l": env["l"], "ip": forged_ip, "is": forged_sig}, key, pin, strict=True)
        == "wrong_pin",
        "verify refuses envelope signed by another identity",
    )

    big_payload = dict(l_obj, extra="x" * 1600)
    big_l = recipients.canonical(big_payload)
    big_ip, big_sig = recipients.sign_with(sk, big_l, prefix=brand.SIGN_PREFIX)
    check(
        len(big_l.encode("utf-8")) > 1500
        and brand.verify({"l": big_l, "ip": big_ip, "is": big_sig}, key, pin) is None
        and refused_code(brand.verify, {"l": big_l, "ip": big_ip, "is": big_sig}, key, pin, strict=True) == "oversize",
        "verify refuses oversize envelope (> 1500 bytes)",
    )

    # clear_brand resets brand fields and bumps seq so phones receive empty reset
    prev_seq = brand.load(folder)["seq"]
    cleared = brand.clear_brand(folder=folder)
    env_clear = brand.signed(key, folder=folder, settings=st)
    ver_clear = brand.verify(env_clear, key, pin, last_seq=prev_seq)
    check(
        cleared["n"] == "" and cleared["w"] == "" and cleared["ac"] == "" and cleared["lg"] is None
        and cleared["seq"] > prev_seq
        and brand.fragment(folder=folder) == ""
        and ver_clear is not None and ver_clear["n"] == "" and ver_clear["seq"] == cleared["seq"],
        "clear_brand empties brand, clears fragment, and publishes higher-seq signed reset",
    )

    # 6. merge(): higher seq wins and seq advances
    m_dir = os.path.join(work, "merge")
    cur_doc = brand.set_brand("Current Co.", "Old welcome", "12A594", None, folder=m_dir)
    older = {"seq": cur_doc["seq"] - 10, "n": "Stale Co.", "w": "", "ac": "DC2626", "lg": None}
    after_old = brand.merge(older, folder=m_dir)
    check(
        after_old["n"] == "Current Co." and after_old["seq"] > cur_doc["seq"],
        f"merge ignores older seq while advancing seq ({after_old['seq']} > {cur_doc['seq']})",
    )

    newer_seq = after_old["seq"] + 50
    newer = {"seq": newer_seq, "n": "Newer Co.", "w": "Welcome!", "ac": "2563EB", "lg": None}
    after_new = brand.merge(newer, folder=m_dir)
    check(
        after_new["n"] == "Newer Co." and after_new["w"] == "Welcome!" and after_new["ac"] == "2563EB"
        and after_new["seq"] > newer_seq,
        f"merge adopts higher seq and advances seq ({after_new['seq']} > {newer_seq})",
    )

finally:
    shutil.rmtree(work, ignore_errors=True)

print(f"\nSUMMARY: {passed} PASS, {len(failures)} FAIL", flush=True)
sys.exit(1 if failures else 0)
