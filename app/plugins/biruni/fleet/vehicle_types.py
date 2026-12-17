"""What the office says about each vehicle: its type and its colour. Shared by the map, the table, the rules and the
report. The texts are English and go through tr() where they are shown."""
import re
import zlib

TYPES = ("car", "pickup", "truck", "bus", "heavy", "motorcycle")
LABELS = {"car": "Car", "pickup": "Pickup", "truck": "Truck", "bus": "Minibus or bus",
          "heavy": "Tow truck or heavy equipment", "motorcycle": "Motorcycle", "": "Not set"}

# 16 colours that stay apart on light and dark maps and from the status badge colours
PALETTE = ("#1F77B4", "#D62728", "#2CA02C", "#9467BD", "#FF7F0E", "#17BECF", "#8C564B", "#E377C2",
           "#0B3C5D", "#B8860B", "#006D5B", "#C2185B", "#5D4037", "#3949AB", "#7CB342", "#F4511E")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
DEV_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def default_color(dev):
    """A stable colour per vehicle until the office picks one."""
    return PALETTE[zlib.crc32(str(dev).encode("utf-8")) % len(PALETTE)]


def clean_type(t):
    return t if t in TYPES else ""


def clean_color(c):
    return c.upper() if isinstance(c, str) and COLOR_RE.match(c) else ""
