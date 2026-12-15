r"""Duotone icon engine tests: catalogue existence, rendering across modes/sizes/states/directions,
manifest integrity, pixel-level accent verification, switch-off exact legacy match, cache identity,
and resilience to broken manifests and missing files.

Run:  PYTHONUTF8=1 QT_QPA_FONTDIR=C:/Windows/Fonts QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 \
          engine/bin/python-qgis.bat tests/test_icons_identity.py
"""
import json
import os
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir(r"C:\Windows\Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(REPO, "app", "plugins"))

SETTINGS_DIR = tempfile.mkdtemp()
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = SETTINGS_DIR
os.environ.pop("BIRUNI_ICONS", None)

from qgis.core import QgsApplication, QgsSettings  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtCore import QByteArray, QSize, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QIcon, QImage, QPainter, QPixmap  # noqa: E402
from qgis.PyQt.QtSvg import QSvgRenderer  # noqa: E402

from biruni import icons  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- copy of the old single-colour engine for exact switch-off verification -----------------------
def _legacy_svg(name):
    path = os.path.join(icons.ICON_DIR, name + ".svg")
    with open(path, encoding="utf-8") as f:
        return f.read().replace('stroke-width="2"', 'stroke-width="1.75"')


def _legacy_render(svg_text, size):
    renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    img = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(p)
    p.end()
    return QPixmap.fromImage(img).toImage()


def _img_bytes(qimg):
    qimg = qimg.convertToFormat(QImage.Format.Format_ARGB32)
    ptr = qimg.constBits()
    ptr.setsize(qimg.sizeInBytes())
    return bytes(ptr)


def _has_visible_pixels(qimg):
    qimg = qimg.convertToFormat(QImage.Format.Format_ARGB32)
    ptr = qimg.constBits()
    ptr.setsize(qimg.sizeInBytes())
    data = bytes(ptr)
    # In little-endian ARGB32, alpha is byte index 3 of every 4-byte pixel
    return any(b > 16 for b in data[3::4])


def _pixel_matches_color(qimg, hex_color, tol=36):
    target = QColor(hex_color)
    tr, tg, tb = target.red(), target.green(), target.blue()
    qimg = qimg.convertToFormat(QImage.Format.Format_ARGB32)
    for y in range(qimg.height()):
        for x in range(qimg.width()):
            c = qimg.pixelColor(x, y)
            if c.alpha() >= 140:
                if abs(c.red() - tr) <= tol and abs(c.green() - tg) <= tol and abs(c.blue() - tb) <= tol:
                    return True
    return False


def _max_saturation_spread(qimg):
    qimg = qimg.convertToFormat(QImage.Format.Format_ARGB32)
    worst = 0
    for y in range(qimg.height()):
        for x in range(qimg.width()):
            c = qimg.pixelColor(x, y)
            if c.alpha() >= 40:
                spread = max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue())
                if spread > worst:
                    worst = spread
    return worst


# ---- 1. On by default; "mono" gives the old look -------------------------------------------------
check(icons.duotone_enabled() is True, "two-colour icons are on by default")
os.environ["BIRUNI_ICONS"] = "mono"
check(icons.reload_duotone() is False, "BIRUNI_ICONS=mono switches them off")

# ---- 2. Every icon used in commands.py exists -----------------------------------------------------
cmd_src = open(os.path.join(REPO, "app", "plugins", "biruni", "commands.py"), encoding="utf-8").read()
cmd_icons = sorted(set(re.findall(r'_c\("[^"]+",\s*"[^"]*",\s*"([a-z0-9_/-]+)"', cmd_src)))
missing_cmds = [n for n in cmd_icons if not icons.exists(n)]
check(len(cmd_icons) > 200 and not missing_cmds,
      f"all {len(cmd_icons)} icons referenced in commands.py exist (missing: {missing_cmds})")

# ---- 3. Manifest integrity: all indices in range, valid roles -------------------------------------
with open(icons.ROLES_PATH, encoding="utf-8") as f:
    roles = json.load(f)

DRAW = {"path", "circle", "rect", "ellipse", "line", "polyline", "polygon"}


def _count_drawables(name):
    root = ET.fromstring(open(os.path.join(icons.ICON_DIR, name + ".svg"), encoding="utf-8").read())
    n = 0
    for el in root.iter():
        t = el.tag.rsplit("}", 1)[-1]
        if t not in DRAW:
            continue
        if t == "path" and el.attrib.get("stroke") == "none":
            if " ".join(el.attrib.get("d", "").split()) == "M0 0h24v24H0z":
                continue
        n += 1
    return n


all_svgs = []
for root_d, _, files in os.walk(icons.ICON_DIR):
    for fn in sorted(files):
        if not fn.endswith(".svg"):
            continue
        rel = os.path.relpath(os.path.join(root_d, fn), icons.ICON_DIR).replace("\\", "/")[:-4]
        if rel == "placeholder":
            continue
        all_svgs.append(rel)
all_svgs.sort()

bad_manifest = []
for name, ent in roles.items():
    if not icons.exists(name):
        bad_manifest.append(f"{name}: missing svg")
        continue
    nd = _count_drawables(name)
    role = ent.get("role")
    if role is not None and role not in ("brass", "teal"):
        bad_manifest.append(f"{name}: invalid role {role}")
    for idx in ent.get("accent", []):
        if not isinstance(idx, int) or idx < 0 or idx >= nd:
            bad_manifest.append(f"{name}: accent {idx} out of range {nd}")
    if "fill" in ent:
        fv = ent["fill"]
        f_list = [fv] if isinstance(fv, int) else fv
        for idx in f_list:
            if not isinstance(idx, int) or idx < 0 or idx >= nd:
                bad_manifest.append(f"{name}: fill {idx} out of range {nd}")

missing_from_roles = [n for n in all_svgs if n not in roles]
check(not bad_manifest and not missing_from_roles,
      f"roles.json covers all {len(all_svgs)} icons with valid roles and in-range indices "
      f"(bad={bad_manifest[:5]}, missing={missing_from_roles[:5]})")

# ---- 4. Switch OFF = pixel-identical to old engine ------------------------------------------------
os.environ["BIRUNI_ICONS"] = "mono"
icons.reload_duotone()
app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)

sample_legacy = ["zoom-in", "stack-2", "arrow-back-up", "database-import", "ruler-measure",
                 "layers/add-group", "edit/clip", "layers/remove", "world-cog", "device-floppy",
                 "folder-open", "polygon", "mapbook/map-book", "vault/vault"]
mono_mismatches = []
for name in sample_legacy:
    for mode_name in ("light", "dark"):
        t = TOKENS[mode_name]
        ic = icons.icon(name, t["icon"], disabled=t["icon_disabled"], active=t["accent"])
        for st_name, qm, qs, col in (
            ("normal", QIcon.Mode.Normal, QIcon.State.Off, t["icon"]),
            ("disabled", QIcon.Mode.Disabled, QIcon.State.Off, t["icon_disabled"]),
            ("active", QIcon.Mode.Normal, QIcon.State.On, t["accent"]),
        ):
            for sz in (16, 24, 32):
                got = ic.pixmap(QSize(sz, sz), qm, qs).toImage()
                exp = _legacy_render(_legacy_svg(name).replace("currentColor", col), sz)
                if _img_bytes(got) != _img_bytes(exp):
                    mono_mismatches.append(f"{name}/{mode_name}/{st_name}/{sz}")
check(not mono_mismatches, f"switch OFF is pixel-identical to the legacy engine ({len(sample_legacy)} icons x modes/states/sizes; diff={mono_mismatches[:5]})")

# Non-ink colour when switch ON also stays exact legacy monochrome
os.environ["BIRUNI_ICONS"] = "duo"
icons.reload_duotone()
non_ink_diffs = []
for name in ("zoom-in", "stack-2", "arrow-back-up", "layers/add-group"):
    col = "#1D5FA8"
    ic = icons.icon(name, col)
    got = ic.pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.Off).toImage()
    exp = _legacy_render(_legacy_svg(name).replace("currentColor", col), 32)
    if _img_bytes(got) != _img_bytes(exp):
        non_ink_diffs.append(name)
check(not non_ink_diffs, f"non-ink colour with switch ON stays pixel-identical to legacy ({non_ink_diffs})")

# ---- 5. Every icon renders non-empty across modes, 4 sizes, 4 states, LTR & RTL -------------------
os.environ["BIRUNI_ICONS"] = "duo"
icons.reload_duotone()
SIZES = (16, 20, 24, 32)
STATES = (
    ("normal", QIcon.Mode.Normal, QIcon.State.Off),
    ("checked", QIcon.Mode.Normal, QIcon.State.On),
    ("disabled", QIcon.Mode.Disabled, QIcon.State.Off),
    ("selected", QIcon.Mode.Selected, QIcon.State.Off),
)
empty_failures = []
total_renders = 0
for rtl in (False, True):
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
    for mode_name in ("light", "dark"):
        t = TOKENS[mode_name]
        for name in all_svgs:
            ic = icons.icon(name, t["icon"], disabled=t["icon_disabled"], active=t["accent"])
            for sz in SIZES:
                for st_lbl, qm, qs in STATES:
                    img = ic.pixmap(QSize(sz, sz), qm, qs).toImage()
                    total_renders += 1
                    if img.width() != sz or img.height() != sz or not _has_visible_pixels(img):
                        empty_failures.append(f"{name}/{mode_name}/{'rtl' if rtl else 'ltr'}/{sz}/{st_lbl}")
check(not empty_failures,
      f"all {len(all_svgs)} icons render non-empty across 2 modes x 4 sizes x 4 states x 2 directions ({total_renders} renders; empty={empty_failures[:5]})")

# ---- 6. Accent colour really present in rendered pixels when ON -----------------------------------
app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
missing_accent = []
checked_accented = 0
for mode_name in ("light", "dark"):
    t = TOKENS[mode_name]
    for name in all_svgs:
        ent = roles[icons.resolve_alias(name)]
        role = ent.get("role")
        if role is None:
            continue
        checked_accented += 1
        expected_hex = t["brass"] if role == "brass" else t["accent"]
        ic = icons.icon(name, t["icon"], disabled=t["icon_disabled"], active=t["accent"])
        img = ic.pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.Off).toImage()
        if not _pixel_matches_color(img, expected_hex):
            missing_accent.append(f"{name}/{mode_name}/{role}")
check(not missing_accent,
      f"accent colour present in pixels for all {checked_accented} accented icon-mode renders (missing={missing_accent[:10]})")

# Disabled has NO hue; Selected is pure white
disabled_hue_bad = []
selected_color_bad = []
for mode_name in ("light", "dark"):
    t = TOKENS[mode_name]
    for name in ("zoom-in", "stack-2", "layers/add-group", "edit/clip", "layers/remove", "world-cog", "ruler-measure"):
        ic = icons.icon(name, t["icon"], disabled=t["icon_disabled"], active=t["accent"])
        img_dis = ic.pixmap(QSize(32, 32), QIcon.Mode.Disabled, QIcon.State.Off).toImage()
        # Disabled grey in theme.py (#B5BDC4 / #5A636C) has slight cool-grey channel spread (~18 max)
        if _max_saturation_spread(img_dis) > 25:
            disabled_hue_bad.append(f"{name}/{mode_name}")
        img_sel = ic.pixmap(QSize(32, 32), QIcon.Mode.Selected, QIcon.State.Off).toImage()
        if not _pixel_matches_color(img_sel, "#FFFFFF", tol=10) or _max_saturation_spread(img_sel) > 5:
            selected_color_bad.append(f"{name}/{mode_name}")
check(not disabled_hue_bad, f"disabled state removes accent hue ({disabled_hue_bad})")
check(not selected_color_bad, f"selected state renders white ({selected_color_bad})")

# Checked state turns ink to active while keeping brass accent
t_light = TOKENS["light"]
ic_zi = icons.icon("zoom-in", t_light["icon"], disabled=t_light["icon_disabled"], active=t_light["accent"])
img_chk = ic_zi.pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.On).toImage()
check(_pixel_matches_color(img_chk, t_light["accent"]) and _pixel_matches_color(img_chk, t_light["brass"]),
      "checked state turns ink to active (teal) while keeping brass accent")

# 16% fill only at >= 24 px (stack-2 center pixel)
ic_st = icons.icon("stack-2", t_light["icon"])
im_16 = ic_st.pixmap(QSize(16, 16), QIcon.Mode.Normal, QIcon.State.Off).toImage()
im_32 = ic_st.pixmap(QSize(32, 32), QIcon.Mode.Normal, QIcon.State.Off).toImage()
# Top diamond interior centre is at (12, 8) in 24-grid -> (8, 5) at 16px, (16, 11) at 32px
a16 = im_16.pixelColor(8, 5).alpha()
a32 = im_32.pixelColor(16, 11).alpha()
check(a16 == 0 and 15 <= a32 <= 90, f"16% fill absent at 16 px (alpha={a16}) and present at 32 px (alpha={a32})")

# ---- 7. RTL mirroring -----------------------------------------------------------------------------
rtl_mirrored_ok = True
for name in ("arrow-back-up", "arrow-forward-up", "logout", "send", "list"):
    app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    im_ltr = icons.icon(name, t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    im_rtl = icons.icon(name, t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    if _img_bytes(im_ltr) == _img_bytes(im_rtl):
        rtl_mirrored_ok = False
check(rtl_mirrored_ok, "RTL-flagged icons mirror horizontally in RTL layout")

rtl_never_ok = True
for name in ("world", "compass", "zoom-in", "check", "refresh", "copy-off", "csv"):
    app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
    im_ltr = icons.icon(name, t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    im_rtl = icons.icon(name, t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    if _img_bytes(im_ltr) != _img_bytes(im_rtl):
        rtl_never_ok = False
check(rtl_never_ok, "never-mirror icons remain identical in LTR and RTL")

# ---- 8. Cache identity & switch re-read -----------------------------------------------------------
app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
os.environ["BIRUNI_ICONS"] = "duo"
icons.reload_duotone()
k1 = icons.icon("zoom-in", t_light["icon"]).cacheKey()
k2 = icons.icon("zoom-in", t_light["icon"]).cacheKey()
check(k1 == k2, "cache identity preserved for same args, switch, and direction")

app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
k_rtl = icons.icon("zoom-in", t_light["icon"]).cacheKey()
check(k_rtl != k1, "cache key distinguishes LTR and RTL directions")

app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
os.environ["BIRUNI_ICONS"] = "mono"
icons.reload_duotone()
k_mono = icons.icon("zoom-in", t_light["icon"]).cacheKey()
check(k_mono != k1, "cache key distinguishes duotone ON vs OFF")

# QgsSettings fallback when BIRUNI_ICONS is unset
os.environ.pop("BIRUNI_ICONS", None)
QgsSettings().setValue("biruni/icons/duotone", True)
check(icons.reload_duotone() is True, "setting biruni/icons/duotone=True turns duotone ON when env unset")
os.environ["BIRUNI_ICONS"] = "mono"
check(icons.reload_duotone() is False, "env BIRUNI_ICONS=mono overrides setting biruni/icons/duotone=True")
QgsSettings().setValue("biruni/icons/duotone", False)
os.environ.pop("BIRUNI_ICONS", None)
check(icons.reload_duotone() is False, "setting biruni/icons/duotone=False keeps duotone OFF")

# ---- 9. Resilience: broken manifest & missing icon never raise ------------------------------------
os.environ["BIRUNI_ICONS"] = "duo"
icons.reload_duotone()

bad_dir = tempfile.mkdtemp()
try:
    broken_json = os.path.join(bad_dir, "broken.json")
    with open(broken_json, "w", encoding="utf-8") as f:
        f.write("{not valid json")
    icons.reload_roles(broken_json)
    ic_fb = icons.icon("zoom-in", t_light["icon"])
    im_fb = ic_fb.pixmap(QSize(32, 32)).toImage()
    im_leg = _legacy_render(_legacy_svg("zoom-in").replace("currentColor", t_light["icon"]), 32)
    check(_img_bytes(im_fb) == _img_bytes(im_leg), "broken roles.json does not raise and falls back to monochrome")

    oob_json = os.path.join(bad_dir, "oob.json")
    with open(oob_json, "w", encoding="utf-8") as f:
        json.dump({"zoom-in": {"accent": [99], "role": "brass"}}, f)
    icons.reload_roles(oob_json)
    ic_oob = icons.icon("zoom-in", t_light["icon"])
    im_oob = ic_oob.pixmap(QSize(32, 32)).toImage()
    check(_img_bytes(im_oob) == _img_bytes(im_leg), "out-of-range index does not raise and falls back to monochrome")
finally:
    icons.reload_roles()
    shutil.rmtree(bad_dir, ignore_errors=True)

# Missing file falls back to placeholder.svg without raising and logs once per name
logged_before = len(icons._logged_once)
ic_miss1 = icons.icon("totally-missing-icon-xyz", t_light["icon"])
im_miss = ic_miss1.pixmap(QSize(32, 32)).toImage()
logged_after_1 = len(icons._logged_once)
ic_miss2 = icons.icon("totally-missing-icon-xyz", TOKENS["dark"]["icon"])
_ = ic_miss2.pixmap(QSize(24, 24))
logged_after_2 = len(icons._logged_once)
check(_has_visible_pixels(im_miss) and logged_after_1 == logged_before + 1 and logged_after_2 == logged_after_1,
      "missing icon file falls back to placeholder.svg without raising and logs once per name")

# ---- 10. Hand-drawn Biruni icons & aliases.json ---------------------------------------------------
biruni_svgs = [n for n in all_svgs if n.startswith("biruni/")]
hex_re = re.compile(r"#[0-9a-fA-F]{3,8}")
num_re = re.compile(r"[-+]?(?:\d*\.\d+|\d+)")
bad_drawn = []
for name in biruni_svgs:
    raw = open(os.path.join(icons.ICON_DIR, name + ".svg"), encoding="utf-8").read()
    if hex_re.search(raw):
        bad_drawn.append(f"{name}: literal hex colour")
        continue
    root = ET.fromstring(raw)
    if root.attrib.get("viewBox") != "0 0 24 24" or root.attrib.get("stroke-width") != "2":
        bad_drawn.append(f"{name}: bad viewBox/stroke-width")
    if root.attrib.get("stroke-linecap") != "round" or root.attrib.get("stroke-linejoin") != "round":
        bad_drawn.append(f"{name}: caps/joins not round")
    nd = _count_drawables(name)
    if nd < 1 or nd > 7:
        bad_drawn.append(f"{name}: {nd} elements (must be 1..7)")
    ent = roles.get(name, {})
    if ent.get("by_hand") is not True or ent.get("role") not in ("brass", "teal"):
        bad_drawn.append(f"{name}: missing by_hand/role in roles.json")
    for el in root:
        for attr, val in el.attrib.items():
            if attr in ("d", "x", "y", "cx", "cy", "r", "rx", "ry", "width", "height", "x1", "y1", "x2", "y2"):
                for v in (float(x) for x in num_re.findall(val)):
                    if abs(v * 2 - round(v * 2)) > 1e-6:
                        bad_drawn.append(f"{name}: non-half-unit {v} in {attr}")
                        break

check(len(biruni_svgs) >= 45 and not bad_drawn,
      f"all {len(biruni_svgs)} hand-drawn biruni/* icons meet grid/stroke/<=7/half-unit/by_hand rules (bad={bad_drawn[:5]})")

with open(icons.ALIASES_PATH, encoding="utf-8") as f:
    aliases = json.load(f)

bad_aliases = []
for src, dst in aliases.items():
    if not icons.exists(src) or not icons.exists(dst):
        bad_aliases.append(f"{src}->{dst}")
check(len(aliases) > 0 and not bad_aliases,
      f"aliases.json maps {len(aliases)} existing Tabler icons to existing drawn icons (bad={bad_aliases[:5]})")

# Aliased icon renders pixel-identical to its drawn target when duotone is ON
os.environ["BIRUNI_ICONS"] = "duo"
icons.reload_duotone()
app.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
alias_diffs = []
for src, dst in list(aliases.items())[:10]:
    im_src = icons.icon(src, t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    im_dst = icons.icon(dst, t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    if _img_bytes(im_src) != _img_bytes(im_dst):
        alias_diffs.append(f"{src}->{dst}")
check(not alias_diffs, f"aliased icons render identical to drawn targets when ON (diff={alias_diffs})")

# Missing alias target falls back cleanly to the Tabler icon; broken aliases.json never raises
alias_tmp = tempfile.mkdtemp()
try:
    miss_json = os.path.join(alias_tmp, "miss_alias.json")
    with open(miss_json, "w", encoding="utf-8") as f:
        json.dump({"zoom-in": "biruni/does-not-exist-xyz"}, f)
    icons.reload_aliases(miss_json)
    check(icons.resolve_alias("zoom-in") == "zoom-in",
          "missing alias target falls back to the Tabler icon")
    im_fb_al = icons.icon("zoom-in", t_light["icon"]).pixmap(QSize(32, 32)).toImage()
    check(_has_visible_pixels(im_fb_al) and _pixel_matches_color(im_fb_al, t_light["brass"]),
          "missing alias target still renders the duotone Tabler icon")

    bad_al_json = os.path.join(alias_tmp, "bad_alias.json")
    with open(bad_al_json, "w", encoding="utf-8") as f:
        f.write("{broken json")
    icons.reload_aliases(bad_al_json)
    check(icons.resolve_alias("crop") == "crop",
          "broken aliases.json does not raise and falls back to Tabler icons")
finally:
    icons.reload_aliases()
    shutil.rmtree(alias_tmp, ignore_errors=True)

shutil.rmtree(SETTINGS_DIR, ignore_errors=True)
print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
app.exitQgis()
os._exit(1 if failures else 0)
