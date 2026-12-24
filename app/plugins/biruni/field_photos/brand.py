"""Signed company identity for Field Photos (BRBR1).

Stores the office's optional brand (company name, welcome line, accent colour
and logo) alongside ``tracking_policy.json`` in the Biruni settings folder:

  - ``brand.json``: ``{"seq", "n", "w", "ac", "lg": {"h", "n", "px"} | null}``
  - ``brand_logo.png``: re-encoded pixel-only PNG for phones (<= 192 px, <= 16 KB)
  - ``brand_logo_src.png``: re-encoded pixel-only PNG for reports/icons (<= 1024 px)

Wire payload (canonical JSON, <= 1500 UTF-8 bytes):
  ``{"ac", "lg", "made", "n", "room", "seq", "v": 1, "w"}``

Envelope:
  ``{"l": canonical JSON, "ip": signer public key, "is": signature}``
  Signed with ECDSA P-256 by ``bridge.identity(key)`` over
  ``"BRBR1|" + hex(sha256(l))``. No trust-on-first-use: a missing pin refuses
  every envelope.

No Qt or QGIS modules are imported at module import time; Qt is imported lazily
inside logo and icon helpers (and inside ``cert_folder()`` only when no explicit
``folder`` is given).
"""
import base64
import hashlib
import json
import os
import re
import time
import unicodedata
import urllib.parse

from .recipients import _unb64u, canonical, next_seq, pin_of, sign_text, sign_with

FILE = "brand.json"
LOGO_FILE = "brand_logo.png"
LOGO_SRC_FILE = "brand_logo_src.png"
SIGN_PREFIX = "BRBR1|"

DEFAULT_ACCENT = "12A594"
MAX_NAME = 40
MAX_WELCOME = 120
MAX_ENVELOPE_BYTES = 1500
MAX_LOGO_INPUT_BYTES = 5 * 1024 * 1024
MAX_LOGO_INPUT_DIM = 4096
MAX_LOGO_PHONE_DIM = 192
MAX_LOGO_PHONE_BYTES = 16384
MAX_LOGO_SRC_DIM = 1024
MAX_FRAGMENT_NAME_LEN = 90
LOGO_ALLOC_LIMIT_MB = 128

_HEX6_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Plain punctuation allowed in company names and welcome lines.
# Mirrors JS brClean allowlist exactly.
PLAIN_PUNCT = frozenset(
    ".,:;!?'\"-\u2013\u2014/()&+#@%_"
    "\u060c\u061b\u061f"          # Arabic comma, semicolon, question mark
    "\u00ab\u00bb\u00bf\u00a1"    # guillemets, Spanish inverted ? !
    "\u2018\u2019\u201c\u201d"    # typographic quotes
    "\u00b7"                      # middle dot
)

_WS_BREAKS = frozenset("\r\n\t\u2028\u2029")
_WHITE = (255, 255, 255)
_BLACK = (0, 0, 0)
_DARK_BG = (0x17, 0x1B, 0x20)
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"


class BrandError(ValueError):
    """Validation, logo, or signature verification error with a machine-readable reason code."""


# ---- text & accent cleaning ----------------------------------------------------------------------------------------
def _clean_text(raw, max_len, field):
    """Clean a brand text field (``n`` or ``w``).

    Algorithm (mirrored in JS ``brClean``):
      1. Require ``str`` (or ``None`` -> ``""``).
      2. Unicode NFC normalize.
      3. Replace CR/LF/TAB/U+2028/U+2029 and Unicode ``Zs`` spaces with ASCII space.
      4. Strip all Unicode ``Cc`` (control) and ``Cf`` (format: bidi controls,
         zero-width chars, Unicode tags U+E0000..U+E007F).
      5. Keep only letters (``L*``), marks (``M*``), decimal digits (``Nd``),
         ASCII space, and ``PLAIN_PUNCT``.
      6. Collapse runs of ASCII spaces into one and strip leading/trailing spaces.
      7. Reject (``BrandError``) URLs (``"://"`` or ``"www."``, case-insensitive)
         and Biruni brand impersonation (``"biruni"`` / ``"بيروني"`` / ``"بيرونى"``
         checked case-insensitively after NFD + stripping ``Mn`` marks and tatweel).
      8. Reject if length in Unicode code points exceeds ``max_len``.
    """
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise BrandError("bad_type")
    s = unicodedata.normalize("NFC", raw)
    chars = []
    for ch in s:
        if ch in _WS_BREAKS:
            chars.append(" ")
            continue
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cf"):
            continue
        if cat == "Zs":
            chars.append(" ")
            continue
        if cat[0] in ("L", "M") or cat == "Nd" or ch in PLAIN_PUNCT:
            chars.append(ch)
    out = re.sub(r" +", " ", "".join(chars)).strip()
    low = out.casefold()
    if "://" in low or "www." in low:
        raise BrandError("url_not_allowed")
    folded = "".join(
        c for c in unicodedata.normalize("NFD", low)
        if unicodedata.category(c) != "Mn" and c != "\u0640"
    )
    if "biruni" in folded or "\u0628\u064a\u0631\u0648\u0646\u064a" in folded or "\u0628\u064a\u0631\u0648\u0646\u0649" in folded:
        raise BrandError("reserved_name")
    if len(out) > max_len:
        raise BrandError("name_too_long" if field == "n" else "welcome_too_long")
    return out


def _clean_accent(raw):
    """Validate and normalize a 6-digit hex accent (optional leading ``#``), or ``""``."""
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise BrandError("invalid_accent")
    s = raw.strip()
    if not s:
        return ""
    if s.startswith("#"):
        s = s[1:]
    if not _HEX6_RE.match(s):
        raise BrandError("invalid_accent")
    return s.upper()


def clean(doc):
    """Validate and clean ``{"n", "w", "ac"}``.

    Returns ``{"n": str, "w": str, "ac": str}`` where ``n`` <= 40 chars,
    ``w`` <= 120 chars (single line), and ``ac`` is 6 uppercase hex digits or ``""``.
    Raises ``BrandError`` (subclass of ``ValueError``) with a reason code on
    disallowed content (``url_not_allowed``, ``reserved_name``, ``name_too_long``,
    ``welcome_too_long``, ``invalid_accent``, ``bad_type``).
    """
    if doc is None:
        doc = {}
    if not isinstance(doc, dict):
        raise BrandError("bad_type")
    return {
        "n": _clean_text(doc.get("n", ""), MAX_NAME, "n"),
        "w": _clean_text(doc.get("w", ""), MAX_WELCOME, "w"),
        "ac": _clean_accent(doc.get("ac", "")),
    }


# ---- colour derivation (integer sRGB, WCAG 2.1 contrast; portable to JS) -------------------------------------------
def _hex_to_rgb(hex6):
    return (int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16))


def _rgb_to_hex(rgb):
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _srgb_lin(c):
    s = c / 255.0
    return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4


def _rel_luminance(rgb):
    return 0.2126 * _srgb_lin(rgb[0]) + 0.7152 * _srgb_lin(rgb[1]) + 0.0722 * _srgb_lin(rgb[2])


def _contrast_ratio(rgb1, rgb2):
    l1, l2 = _rel_luminance(rgb1), _rel_luminance(rgb2)
    if l1 < l2:
        l1, l2 = l2, l1
    return (l1 + 0.05) / (l2 + 0.05)


def _mix_rgb(rgb, target, pct):
    """Integer sRGB linear mix toward ``target`` by ``pct`` percent (0..100).

    Uses ``(a * (100 - pct) + b * pct + 50) // 100`` (exact half-up integer
    rounding), which matches JS ``Math.floor((a * (100 - pct) + b * pct + 50) / 100)``
    with zero floating-point or banker's-rounding discrepancy.
    """
    inv = 100 - pct
    return (
        (rgb[0] * inv + target[0] * pct + 50) // 100,
        (rgb[1] * inv + target[1] * pct + 50) // 100,
        (rgb[2] * inv + target[2] * pct + 50) // 100,
    )


def _step_contrast(base_rgb, toward_rgb, bg_rgb, min_ratio):
    """Step ``base_rgb`` toward ``toward_rgb`` in 8% increments (0, 8, 16, ..., 96, 100)
    until WCAG contrast against ``bg_rgb`` is at least ``min_ratio``.
    """
    for step in range(14):
        pct = 100 if step == 13 else step * 8
        cand = base_rgb if pct == 0 else _mix_rgb(base_rgb, toward_rgb, pct)
        if _contrast_ratio(cand, bg_rgb) >= min_ratio:
            return cand
    return toward_rgb


def derive(ac):
    """Derive WCAG-checked UI and print colours from a 6-hex accent ``ac``.

    Empty ``ac`` uses Biruni's default ``#12A594``. Raises ``BrandError("invalid_accent")``
    for non-hex values.

    Portable integer-sRGB algorithm (replicated verbatim in phone JS ``brVars``):
      - Parse ``base = (r, g, b)`` in ``0..255``.
      - ``mix(rgb, target, pct)`` computes per-channel
        ``floor((c * (100 - pct) + t * pct + 50) / 100)``.
      - WCAG 2.1 relative luminance:
        ``lin(c) = (c/255)/12.92`` if ``c/255 <= 0.04045`` else ``((c/255 + 0.055)/1.055)^2.4``;
        ``L = 0.2126*lin(r) + 0.7152*lin(g) + 0.0722*lin(b)``;
        ``contrast(a, b) = (max(La, Lb) + 0.05) / (min(La, Lb) + 0.05)``.
      - ``light``: step ``base`` toward ``#000000`` at ``pct = 0, 8, 16, ..., 96, 100``
        until ``contrast(cand, #FFFFFF) >= 3.0``.
      - ``dark``: step ``base`` toward ``#FFFFFF`` at ``pct = 0, 8, 16, ..., 96, 100``
        until ``contrast(cand, #171B20) >= 4.5``.
      - ``print``: step ``base`` toward ``#000000`` at ``pct = 0, 8, 16, ..., 96, 100``
        until ``contrast(cand, #FFFFFF) >= 4.5``.
      - ``ink``: ``"#000000"`` if ``contrast(light, #000000) > contrast(light, #FFFFFF)``
        else ``"#FFFFFF"``.
      - ``soft``: ``mix(light, #FFFFFF, 85)`` (85% white tint of the light accent).
      - ``adjusted``: ``True`` when either ``light != base`` or ``dark != base``
        (note: no colour can simultaneously satisfy >= 4.5 on white and >= 4.5 on
        ``#171B20``, so ``print`` adjustment does not trigger the screen notice).

    Returns ``{"light", "dark", "print", "ink", "soft", "adjusted"}``.
    """
    hex6 = _clean_accent(ac) or DEFAULT_ACCENT
    base = _hex_to_rgb(hex6)
    light_rgb = _step_contrast(base, _BLACK, _WHITE, 3.0)
    dark_rgb = _step_contrast(base, _WHITE, _DARK_BG, 4.5)
    print_rgb = _step_contrast(base, _BLACK, _WHITE, 4.5)
    ink_rgb = _BLACK if _contrast_ratio(light_rgb, _BLACK) > _contrast_ratio(light_rgb, _WHITE) else _WHITE
    soft_rgb = _mix_rgb(light_rgb, _WHITE, 85)
    return {
        "light": _rgb_to_hex(light_rgb),
        "dark": _rgb_to_hex(dark_rgb),
        "print": _rgb_to_hex(print_rgb),
        "ink": _rgb_to_hex(ink_rgb),
        "soft": _rgb_to_hex(soft_rgb),
        "adjusted": (light_rgb != base) or (dark_rgb != base),
    }


# ---- storage helpers -----------------------------------------------------------------------------------------------
def cert_folder():
    """Default Biruni settings folder (same folder as ``tracking_policy.json``)."""
    env = os.environ.get("BIRUNI_BRAND_DIR")
    if env:
        return env
    try:
        from qgis.core import QgsApplication

        base = QgsApplication.qgisSettingsDirPath()
        if base:
            return os.path.join(base, "biruni")
    except Exception:  # noqa: BLE001
        pass
    appdata = os.environ.get("APPDATA")
    if appdata:
        return os.path.join(appdata, "QGIS", "QGIS3", "profiles", "default", "biruni")
    return os.path.join(os.path.expanduser("~"), ".biruni")


def _atomic_write_bytes(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    part = path + ".part"
    try:
        with open(part, "wb") as f:
            f.write(data)
            f.flush()
        os.replace(part, path)
    except Exception:
        try:
            os.remove(part)
        except OSError:
            pass
        raise


def _atomic_write_json(path, doc):
    raw = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
    _atomic_write_bytes(path, raw)


def _clean_lg_meta(lg):
    if lg is None:
        return None
    if not isinstance(lg, dict):
        return None
    h = lg.get("h")
    n = lg.get("n")
    px = lg.get("px")
    if (
        isinstance(h, str)
        and _SHA256_RE.match(h.lower())
        and isinstance(n, int)
        and not isinstance(n, bool)
        and 1 <= n <= MAX_LOGO_PHONE_BYTES
        and isinstance(px, (list, tuple))
        and len(px) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= MAX_LOGO_PHONE_DIM for v in px)
    ):
        return {"h": h.lower(), "n": int(n), "px": [int(px[0]), int(px[1])]}
    return None


def has_brand(doc):
    """True when ``doc`` sets any company identity field (name, welcome, accent, or logo)."""
    if not isinstance(doc, dict):
        return False
    return bool(doc.get("n") or doc.get("w") or doc.get("ac") or doc.get("lg"))


def logo_path(folder=None):
    return os.path.join(folder or cert_folder(), LOGO_FILE)


def logo_src_path(folder=None):
    return os.path.join(folder or cert_folder(), LOGO_SRC_FILE)


def load_logo(folder=None):
    try:
        with open(logo_path(folder), "rb") as f:
            return f.read()
    except OSError:
        return None


def load_logo_src(folder=None):
    try:
        with open(logo_src_path(folder), "rb") as f:
            return f.read()
    except OSError:
        return None


def load(folder=None):
    """Load ``<folder>/brand.json``.

    Returns ``{"seq": int, "n": str, "w": str, "ac": str, "lg": {"h", "n", "px"} | None}``.
    ``seq == 0`` means no brand has been saved yet.
    """
    base = folder or cert_folder()
    try:
        with open(os.path.join(base, FILE), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    raw_seq = d.get("seq")
    seq = raw_seq if isinstance(raw_seq, int) and not isinstance(raw_seq, bool) and raw_seq >= 0 else 0
    try:
        cleaned = clean({"n": d.get("n", ""), "w": d.get("w", ""), "ac": d.get("ac", "")})
    except BrandError:
        cleaned = {"n": "", "w": "", "ac": ""}
    lg = _clean_lg_meta(d.get("lg"))
    return {"seq": seq, "n": cleaned["n"], "w": cleaned["w"], "ac": cleaned["ac"], "lg": lg}


def save(doc, folder=None):
    """Atomically write ``brand.json`` (``.part`` + ``os.replace``).

    Accepts ``save(doc)``, ``save(doc, folder)``, or ``save(folder, doc)``.
    """
    if isinstance(doc, (str, os.PathLike)) and isinstance(folder, dict):
        folder, doc = doc, folder
    if not isinstance(doc, dict):
        raise BrandError("bad_type")
    base = folder or cert_folder()
    raw_seq = doc.get("seq")
    seq = raw_seq if isinstance(raw_seq, int) and not isinstance(raw_seq, bool) and raw_seq >= 0 else 0
    cleaned = clean({"n": doc.get("n", ""), "w": doc.get("w", ""), "ac": doc.get("ac", "")})
    lg = _clean_lg_meta(doc.get("lg"))
    out = {"seq": seq, "n": cleaned["n"], "w": cleaned["w"], "ac": cleaned["ac"], "lg": lg}
    _atomic_write_json(os.path.join(base, FILE), out)
    return out


# ---- logo pipeline (lazy Qt) ---------------------------------------------------------------------------------------
def _encode_png(qimg):
    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice
    from qgis.PyQt.QtGui import QImageWriter

    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    writer = QImageWriter(buf, QByteArray(b"png"))
    writer.setCompression(100)
    if not writer.write(qimg):
        raise BrandError("logo_encode_failed")
    return bytes(ba)


def _fresh_pixel_image(qimg):
    """Copy pixels onto a fresh QImage so no PNG text/EXIF/ICC chunks survive."""
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtGui import QImage, QPainter

    w, h = qimg.width(), qimg.height()
    fresh = QImage(w, h, QImage.Format.Format_RGBA8888)
    fresh.fill(Qt.GlobalColor.transparent)
    painter = QPainter(fresh)
    painter.drawImage(0, 0, qimg)
    painter.end()
    return fresh


def _is_opaque(qimg):
    """Return True when every pixel in an RGBA8888 image has alpha == 255."""
    if not qimg.hasAlphaChannel():
        return True
    rgba = qimg if qimg.format() == qimg.Format.Format_RGBA8888 else qimg.convertToFormat(qimg.Format.Format_RGBA8888)
    ptr = rgba.constBits()
    nbytes = rgba.sizeInBytes()
    view = memoryview(ptr.asarray(nbytes))
    # Every 4th byte starting at offset 3 is alpha.
    return all(b == 255 for b in view[3::4])


def prepare_logo(path):
    """Validate and re-encode a PNG or JPEG logo for phone and print use.

    Security checks:
      - File size <= 5 MB before reading.
      - Magic bytes must be PNG or JPEG (refuses SVG, GIF, WebP, BMP, etc.).
      - ``QImageReader`` uses explicit format (no content sniffing), sets an
        allocation limit, and checks ``size() <= 4096 px`` BEFORE decoding.
      - Pixels are copied to a fresh ``QImage`` and re-encoded as PNG (strips
        EXIF, ICC, text chunks, and trailing data).

    Returns ``(phone_png_bytes, src_png_bytes, meta)`` where:
      - ``phone_png_bytes`` is <= 192x192 px and <= 16384 bytes
      - ``src_png_bytes`` is <= 1024x1024 px
      - ``meta`` is ``{"h": sha256_hex, "n": len(phone_png_bytes), "px": [w, h]}``
    """
    if not path or not isinstance(path, (str, os.PathLike)):
        raise BrandError("logo_missing")
    try:
        st = os.stat(path)
    except OSError as e:
        raise BrandError("logo_missing") from e
    if st.st_size <= 0:
        raise BrandError("logo_empty")
    if st.st_size > MAX_LOGO_INPUT_BYTES:
        raise BrandError("logo_too_large")
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_LOGO_INPUT_BYTES + 1)
    except OSError as e:
        raise BrandError("logo_unreadable") from e
    if not raw:
        raise BrandError("logo_empty")
    if len(raw) > MAX_LOGO_INPUT_BYTES:
        raise BrandError("logo_too_large")

    if raw.startswith(_PNG_MAGIC):
        fmt = b"png"
    elif raw.startswith(_JPEG_MAGIC):
        fmt = b"jpeg"
    else:
        raise BrandError("unsupported_logo_format")

    from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from qgis.PyQt.QtGui import QImage, QImageReader

    ba = QByteArray(raw)
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader(buf, QByteArray(fmt))
    reader.setDecideFormatFromContent(False)
    reader.setAutoTransform(True)

    sz = reader.size()
    if not sz.isValid() or sz.width() <= 0 or sz.height() <= 0:
        raise BrandError("logo_invalid_header")
    if sz.width() > MAX_LOGO_INPUT_DIM or sz.height() > MAX_LOGO_INPUT_DIM:
        raise BrandError("logo_dimensions_too_large")

    # the limit is the whole process's: a logo lowers it only while it is decoded
    limit = QImageReader.allocationLimit() if hasattr(QImageReader, "setAllocationLimit") else None
    if limit is not None:
        QImageReader.setAllocationLimit(LOGO_ALLOC_LIMIT_MB)
    try:
        img = reader.read()
    finally:
        if limit is not None:
            QImageReader.setAllocationLimit(limit)
    if img.isNull():
        raise BrandError("logo_decode_failed")
    if img.width() <= 0 or img.height() <= 0 or img.width() > MAX_LOGO_INPUT_DIM or img.height() > MAX_LOGO_INPUT_DIM:
        raise BrandError("logo_dimensions_too_large")

    clean_img = _fresh_pixel_image(img)
    opaque = (fmt == b"jpeg") or _is_opaque(clean_img)
    work_img = clean_img.convertToFormat(QImage.Format.Format_RGB888) if opaque else clean_img

    # Source copy <= 1024 px
    if max(work_img.width(), work_img.height()) > MAX_LOGO_SRC_DIM:
        src_img = work_img.scaled(
            MAX_LOGO_SRC_DIM,
            MAX_LOGO_SRC_DIM,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    else:
        src_img = work_img
    src_png = _encode_png(src_img)

    # Phone copy <= 192 px and <= 16384 bytes: step down size / reduce colours until it fits.
    phone_png = None
    final_px = None
    tried_dims = set()
    for max_dim in (192, 160, 128, 96, 64, 48, 32):
        if max(work_img.width(), work_img.height()) > max_dim:
            cand = work_img.scaled(
                max_dim,
                max_dim,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        else:
            cand = work_img
        dims = (cand.width(), cand.height())
        if dims in tried_dims:
            continue
        tried_dims.add(dims)

        data = _encode_png(cand)
        if len(data) <= MAX_LOGO_PHONE_BYTES:
            phone_png = data
            final_px = [dims[0], dims[1]]
            break

        cand_idx = cand.convertToFormat(QImage.Format.Format_Indexed8)
        data_idx = _encode_png(cand_idx)
        if len(data_idx) <= MAX_LOGO_PHONE_BYTES:
            phone_png = data_idx
            final_px = [dims[0], dims[1]]
            break

    if phone_png is None:
        raise BrandError("logo_too_complex")

    meta = {
        "h": hashlib.sha256(phone_png).hexdigest(),
        "n": len(phone_png),
        "px": final_px,
    }
    return phone_png, src_png, meta


def set_brand(name="", welcome="", accent="", logo_path_or_none=None, remove_logo=False, folder=None):
    """Clean fields, optionally prepare a new logo, bump ``seq``, and save atomically."""
    base = folder or cert_folder()
    cleaned = clean({"n": name, "w": welcome, "ac": accent})
    cur = load(base)

    new_phone_png = None
    new_src_png = None
    if remove_logo:
        lg = None
    elif logo_path_or_none is not None:
        new_phone_png, new_src_png, lg = prepare_logo(logo_path_or_none)
    else:
        if cur["lg"] is not None and os.path.isfile(logo_path(base)):
            lg = cur["lg"]
        else:
            lg = None

    if remove_logo:
        for p in (logo_path(base), logo_src_path(base)):
            try:
                os.remove(p)
            except OSError:
                pass
    elif new_phone_png is not None:
        _atomic_write_bytes(logo_path(base), new_phone_png)
        _atomic_write_bytes(logo_src_path(base), new_src_png)

    doc = {
        "seq": next_seq(cur["seq"]),
        "n": cleaned["n"],
        "w": cleaned["w"],
        "ac": cleaned["ac"],
        "lg": lg,
    }
    return save(doc, folder=base)


def clear_brand(folder=None):
    """Remove the company identity and logo files.

    If a brand was previously published (``seq > 0``), writes an empty record
    with an incremented ``seq`` so phones reset back to Biruni's default look
    instead of keeping a cached brand.
    """
    base = folder or cert_folder()
    cur = load(base)
    for p in (logo_path(base), logo_src_path(base)):
        try:
            os.remove(p)
        except OSError:
            pass
    if cur["seq"] > 0:
        doc = {"seq": next_seq(cur["seq"]), "n": "", "w": "", "ac": "", "lg": None}
        return save(doc, folder=base)
    try:
        os.remove(os.path.join(base, FILE))
    except OSError:
        pass
    return {"seq": 0, "n": "", "w": "", "ac": "", "lg": None}


# ---- wire payload, signing & verification (BRBR1) ------------------------------------------------------------------
def build(key, folder=None):
    """Build canonical JSON string ``l`` for ``key`` (room = ``key[:12]``).

    Keys: ``{ac, lg, made, n, room, seq, v: 1, w}``.
    Raises ``BrandError`` (``ValueError``) if ``key`` is empty or ``l`` > 1500 UTF-8 bytes.
    """
    room = str(key or "")[:12]
    if not room:
        raise BrandError("missing_key")
    d = load(folder)
    payload = {
        "v": 1,
        "seq": d["seq"],
        "room": room,
        "made": int(time.time()),
        "n": d["n"],
        "w": d["w"],
        "ac": d["ac"],
        "lg": d["lg"],
    }
    l_text = canonical(payload)
    if len(l_text.encode("utf-8")) > MAX_ENVELOPE_BYTES:
        raise BrandError("oversize")
    return l_text


def signed(key, folder=None, settings=None):
    """Return ``{"l", "ip", "is"}`` signed by ``bridge.identity(key)``, or ``None`` when ``seq < 1``."""
    from ..vendor import ensure_vendor
    from . import bridge

    if not key or load(folder)["seq"] < 1:
        return None
    ensure_vendor()
    l_text = build(key, folder=folder)
    ip, sig = sign_with(bridge.identity(key, settings=settings)[0], l_text, prefix=SIGN_PREFIX)
    return {"l": l_text, "ip": ip, "is": sig}


def _verify_strict(env, key, pin, last_seq=0):
    from ..vendor import ensure_vendor

    ensure_vendor()
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

    if not pin or not isinstance(pin, str):
        raise BrandError("no_pin")
    room = str(key or "")[:12]
    if not room:
        raise BrandError("wrong_room")
    if not isinstance(env, dict) or not all(isinstance(env.get(x), str) for x in ("l", "ip", "is")):
        raise BrandError("bad_envelope")
    if len(env["l"].encode("utf-8")) > MAX_ENVELOPE_BYTES:
        raise BrandError("oversize")
    try:
        if pin_of(env["ip"]) != pin:
            raise BrandError("wrong_pin")
    except BrandError:
        raise
    except (ValueError, TypeError) as e:
        raise BrandError("wrong_pin") from e
    try:
        raw, sig = _unb64u(env["ip"]), _unb64u(env["is"])
        if len(raw) != 65 or len(sig) != 64:
            raise ValueError
        pk = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        der = encode_dss_signature(int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big"))
        pk.verify(der, sign_text(env["l"], prefix=SIGN_PREFIX).encode("utf-8"), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError, TypeError) as e:
        raise BrandError("bad_signature") from e
    try:
        doc = json.loads(env["l"])
    except ValueError as e:
        raise BrandError("bad_json") from e
    if not isinstance(doc, dict) or doc.get("v") != 1:
        raise BrandError("bad_version")
    seq = doc.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        raise BrandError("bad_seq")
    if doc.get("room") != room:
        raise BrandError("wrong_room")
    if seq <= int(last_seq or 0):
        raise BrandError("rollback")
    made = doc.get("made")
    if not isinstance(made, int) or isinstance(made, bool) or made < 0:
        raise BrandError("bad_made")
    if not all(isinstance(doc.get(k), str) for k in ("n", "w", "ac")):
        raise BrandError("invalid_brand")
    cleaned = clean(doc)
    if cleaned["n"] != doc["n"] or cleaned["w"] != doc["w"] or cleaned["ac"] != doc["ac"]:
        raise BrandError("invalid_brand")
    raw_lg = doc.get("lg")
    if raw_lg is not None:
        lg = _clean_lg_meta(raw_lg)
        if lg is None or lg != raw_lg:
            raise BrandError("invalid_logo_meta")
    return doc


def verify(env, key, pin, last_seq=0, strict=False):
    """Verify a signed ``br`` envelope against ``key`` (room) and ``pin``.

    Refuses bad signatures, missing/wrong pin (no TOFU), wrong room,
    ``seq <= last_seq`` (rollback), oversize (> 1500 bytes), and invalid fields.
    Returns the verified payload dict on success, or ``None`` on refusal
    (raises ``BrandError`` when ``strict=True``).
    """
    try:
        return _verify_strict(env, key, pin, last_seq=last_seq)
    except BrandError:
        if strict:
            raise
        return None


# ---- link fragment -------------------------------------------------------------------------------------------------
def fragment(folder=None):
    """Return URL fragment params for the current brand, or ``""`` when no brand exists.

    Always includes ``&bc=<6HEX>`` when a brand exists, plus ``&bn=<urlencoded>``
    only when the percent-encoded name is <= 90 characters.
    """
    d = load(folder)
    if not has_brand(d):
        return ""
    bc = d["ac"] or DEFAULT_ACCENT
    out = f"&bc={bc}"
    if d["n"]:
        enc = urllib.parse.quote(d["n"], safe="")
        if len(enc) <= MAX_FRAGMENT_NAME_LEN:
            out += f"&bn={enc}"
    return out


# ---- handover key backup v2 helpers --------------------------------------------------------------------------------
def backup_doc(folder=None):
    """Build the ``body["br"]`` dict stored inside a handover v2 key backup."""
    base = folder or cert_folder()
    d = load(base)
    out = dict(d)
    if d["lg"] is not None:
        phone_bytes = load_logo(base)
        if phone_bytes and len(phone_bytes) <= MAX_LOGO_PHONE_BYTES:
            if hashlib.sha256(phone_bytes).hexdigest() == d["lg"]["h"]:
                out["logo_b64"] = base64.b64encode(phone_bytes).decode("ascii")
        src_bytes = load_logo_src(base)
        if src_bytes and src_bytes.startswith(_PNG_MAGIC) and len(src_bytes) <= MAX_LOGO_INPUT_BYTES:
            out["logo_src_b64"] = base64.b64encode(src_bytes).decode("ascii")
    return out


def merge(br_body, folder=None):
    """Merge a brand record from a key backup v2; the higher ``seq`` wins and ``seq`` advances.

    Accepts ``merge(br_body)``, ``merge(br_body, folder)``, or ``merge(folder, br_body)``.
    """
    if isinstance(br_body, (str, os.PathLike)):
        folder, br_body = br_body, folder
    base = folder or cert_folder()
    cur = load(base)
    if not isinstance(br_body, dict):
        return cur
    in_seq = br_body.get("seq")
    if not isinstance(in_seq, int) or isinstance(in_seq, bool) or in_seq < 0:
        return cur
    if in_seq <= 0 and cur["seq"] <= 0:
        return cur

    top = max(cur["seq"], in_seq)
    if in_seq > cur["seq"]:
        try:
            cleaned = clean({"n": br_body.get("n", ""), "w": br_body.get("w", ""), "ac": br_body.get("ac", "")})
        except BrandError:
            return cur
        lg = _clean_lg_meta(br_body.get("lg"))
        if lg is None:
            for p in (logo_path(base), logo_src_path(base)):
                try:
                    os.remove(p)
                except OSError:
                    pass
        else:
            raw_b64 = br_body.get("logo_b64")
            if isinstance(raw_b64, str) and raw_b64:
                try:
                    phone_bytes = base64.b64decode(raw_b64.encode("ascii"), validate=True)
                except (ValueError, UnicodeEncodeError):
                    phone_bytes = b""
                if (
                    phone_bytes.startswith(_PNG_MAGIC)
                    and len(phone_bytes) <= MAX_LOGO_PHONE_BYTES
                    and hashlib.sha256(phone_bytes).hexdigest() == lg["h"]
                ):
                    _atomic_write_bytes(logo_path(base), phone_bytes)
            src_b64 = br_body.get("logo_src_b64")
            if isinstance(src_b64, str) and src_b64:
                try:
                    src_bytes = base64.b64decode(src_b64.encode("ascii"), validate=True)
                except (ValueError, UnicodeEncodeError):
                    src_bytes = b""
                if src_bytes.startswith(_PNG_MAGIC) and len(src_bytes) <= MAX_LOGO_INPUT_BYTES:
                    _atomic_write_bytes(logo_src_path(base), src_bytes)
        save({"seq": in_seq, "n": cleaned["n"], "w": cleaned["w"], "ac": cleaned["ac"], "lg": lg}, folder=base)

    d = load(base)
    if d["seq"] or in_seq:
        d["seq"] = next_seq(top)
        save(d, folder=base)
    return load(base)


# ---- PWA / app icon generation (lazy Qt) ---------------------------------------------------------------------------
def make_icons(sizes=(192, 512), folder=None):
    """Render square PNG icons for each size in ``sizes`` (logo centred on accent background).

    Returns ``dict[int, bytes]`` mapping each requested pixel size to PNG bytes.
    """
    from qgis.PyQt.QtCore import QRectF
    from qgis.PyQt.QtGui import QColor, QImage, QPainter

    base = folder or cert_folder()
    d = load(base)
    pal = derive(d["ac"])
    bg = QColor(pal["light"])

    logo_img = None
    raw_logo = load_logo_src(base) or load_logo(base)
    if raw_logo and raw_logo.startswith(_PNG_MAGIC):
        img = QImage.fromData(raw_logo, "PNG")
        if not img.isNull() and img.width() > 0 and img.height() > 0:
            logo_img = img

    out = {}
    for size in sizes:
        if not isinstance(size, int) or isinstance(size, bool) or not (16 <= size <= 1024):
            raise BrandError("invalid_icon_size")
        canvas = QImage(size, size, QImage.Format.Format_RGBA8888)
        canvas.fill(bg)
        if logo_img is not None:
            pad = size * 0.14
            avail = size - 2.0 * pad
            scale = min(avail / logo_img.width(), avail / logo_img.height())
            dw = logo_img.width() * scale
            dh = logo_img.height() * scale
            x = (size - dw) / 2.0
            y = (size - dh) / 2.0
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            painter.drawImage(QRectF(x, y, dw, dh), logo_img)
            painter.end()
        out[size] = _encode_png(canvas)
    return out
