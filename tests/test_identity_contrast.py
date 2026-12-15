r"""Visual identity colour tokens: WCAG contrast ratios and hue separation.

Verifies every text pair (>= 4.5), every icon / graphic pair (>= 3.0),
warning-to-brass hue separation (>= 15 degrees) in both light and dark modes,
and that astrolabe/disc.py reads its brass values from theme.TOKENS.

Run:  PYTHONUTF8=1 QT_QPA_PLATFORM=offscreen BIRUNI_NO_LIVE=1 \
          engine/bin/python-qgis.bat tests/test_identity_contrast.py
"""
import colorsys
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from biruni.astrolabe.disc import BRASS  # noqa: E402
from biruni.theme import TOKENS  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _rel_lum(h):
    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (lin(v) for v in _hex_to_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((_rel_lum(a), _rel_lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def hue_deg(h):
    r, g, b = _hex_to_rgb(h)
    hue, _s, _v = colorsys.rgb_to_hsv(r, g, b)
    return hue * 360.0


def hue_gap(a, b):
    d = abs(hue_deg(a) - hue_deg(b)) % 360.0
    return min(d, 360.0 - d)


REQUIRED = ("brass", "brass_text", "umber", "parchment", "warning", "danger", "success", "info", "amber")
for mode in ("light", "dark"):
    t = TOKENS[mode]
    missing = [k for k in REQUIRED if k not in t]
    check(not missing, f"{mode}: all identity tokens present {missing or ''}")
    check(t["amber"] == t["warning"], f"{mode}: amber keeps new warning value ({t['amber']})")
    check(BRASS[mode] == t["brass"], f"{mode}: astrolabe/disc BRASS matches TOKENS['{mode}']['brass']")

# Contrast fixes from plan
check(TOKENS["light"]["caption"] == "#66717B", f"light caption fix applied ({TOKENS['light']['caption']})")
check(TOKENS["dark"]["highlight"] == "#0F857B", f"dark highlight fix applied ({TOKENS['dark']['highlight']})")

# Text contrast pairs (>= 4.5)
for mode in ("light", "dark"):
    t = TOKENS[mode]
    grounds = ("panel", "window") if mode == "light" else ("panel", "window")
    text_keys = ("text", "text_dim", "caption", "accent", "brass_text", "warning", "danger", "success", "info")
    for fk in text_keys:
        for gk in grounds:
            ratio = contrast(t[fk], t[gk])
            check(ratio >= 4.5, f"{mode} text {fk} ({t[fk]}) on {gk} ({t[gk]}): {ratio:.2f} >= 4.5")
    # Plate pairs
    r_umber = contrast(t["umber"], t["parchment"])
    check(r_umber >= 4.5, f"{mode} plate umber ({t['umber']}) on parchment ({t['parchment']}): {r_umber:.2f} >= 4.5")
    r_bt_plate = contrast(t["brass_text"], t["parchment"])
    check(r_bt_plate >= 4.5, f"{mode} plate brass_text ({t['brass_text']}) on parchment ({t['parchment']}): {r_bt_plate:.2f} >= 4.5")
    # Highlight / button text pairs
    r_hl = contrast(t["highlight_text"], t["highlight"])
    check(r_hl >= 4.5, f"{mode} highlight_text on highlight ({t['highlight']}): {r_hl:.2f} >= 4.5")
    r_acc = contrast(t["accent_text"], t["accent"])
    check(r_acc >= 4.5, f"{mode} accent_text ({t['accent_text']}) on accent ({t['accent']}): {r_acc:.2f} >= 4.5")

# Icon / graphic contrast pairs (>= 3.0)
for mode in ("light", "dark"):
    t = TOKENS[mode]
    icon_keys = ("icon", "brass", "accent", "warning", "danger", "success", "info")
    for fk in icon_keys:
        for gk in ("panel", "window"):
            ratio = contrast(t[fk], t[gk])
            check(ratio >= 3.0, f"{mode} icon {fk} ({t[fk]}) on {gk} ({t[gk]}): {ratio:.2f} >= 3.0")
    r_bp = contrast(t["brass"], t["parchment"])
    check(r_bp >= 3.0, f"{mode} icon brass ({t['brass']}) on parchment ({t['parchment']}): {r_bp:.2f} >= 3.0")
    r_sel = contrast("#FFFFFF", t["highlight"])
    check(r_sel >= 3.0, f"{mode} selected white icon on highlight ({t['highlight']}): {r_sel:.2f} >= 3.0")

# Hue gap between warning and brass (>= 15 degrees in both modes)
for mode in ("light", "dark"):
    t = TOKENS[mode]
    gap = hue_gap(t["warning"], t["brass"])
    check(gap >= 15.0,
          f"{mode} warning ({t['warning']}, {hue_deg(t['warning']):.1f}°) vs brass ({t['brass']}, {hue_deg(t['brass']):.1f}°): gap {gap:.1f}° >= 15°")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
sys.exit(1 if failures else 0)
