"""WhatsApp chat locations to points: the locations a field team sent in a chat,
with who sent them, when, and what they said about them."""
import math
import os
import re
import zipfile
from datetime import datetime
from urllib.parse import unquote

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsFeatureSink,
                       QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProcessingException,
                       QgsProcessingParameterBoolean, QgsProcessingParameterDateTime, QgsProcessingParameterEnum,
                       QgsProcessingParameterFeatureSink, QgsProcessingParameterFile, QgsProcessingParameterString,
                       QgsProject, QgsRectangle)
from qgis.PyQt.QtCore import QDate, QDateTime, QMetaType, QTime

from .. import read_values as rv
from ..extent_check import has_place
from ..i18n import tr
from ..smart_table import ARABIC_DIGITS, normalise_text, parse_angle
from .base import BiruniAlgorithm

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
MAX_CHAT_BYTES = 50 * 1024 * 1024      # 50 MB cap for chat text (blocks zip-bombs)
MAX_ZIP_RATIO = 200

# direction marks and invisible spaces WhatsApp puts around dates, names and links
MARKS = re.compile("[‎‏‪-‮⁦-⁩﻿]")
SPACES = re.compile("[    ]")
_DATE = r"(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{1,4})"
_TIME = r"(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?\s*([AaPp]\.?\s?[Mm]\.?|ص|م)?"
IOS_RE = re.compile(rf"^\s*\[{_DATE},?\s*{_TIME}\]\s*(.*)$")
ANDROID_RE = re.compile(rf"^\s*{_DATE},?\s*{_TIME}\s*[-–]\s(.*)$")
SENDER_RE = re.compile(r"^([^:]{1,80}?):\s(.*)$", re.S)
# a system line that has a colon in it ('You changed the subject to "Site: North"') is not "sender: message"
QUOTE_RE = re.compile('["“”«»]')
URL_RE = re.compile(r"(?:https?://|geo:)\S+", re.I)
SHORT_RE = re.compile(r"https?://(?:maps\.app\.goo\.gl|goo\.gl/maps|g\.co/kgs)/\S*", re.I)
LIVE_RE = re.compile(r"live location|الموقع المباشر|موقعي المباشر|موقع مباشر", re.I)
MEDIA_RE = re.compile(r"<attached:|\(file attached\)|<Media omitted>|image omitted|video omitted|"
                      r"تم استبعاد الوسائط|<الوسائط محذوفة>|الصورة محذوفة|ملف مرفق|\.(?:jpe?g|png|webp|mp4|opus|pdf)\b",
                      re.I)
LINK_RE = re.compile(r"(?:[?&](?:q|query|ll|sll|daddr|destination|center)=(?:loc:)?|@|/place/|/search/)"
                     r"(-?\d+(?:\.\d+)?)\s*,\s*\+?(-?\d+(?:\.\d+)?)")
OSM_RE = re.compile(r"mlat=(-?\d+(?:\.\d+)?)&mlon=(-?\d+(?:\.\d+)?)")
GEO_RE = re.compile(r"geo:(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)")
# the pin of a place link; the "@" pair of the same link is only where the map was looking
PIN_RE = re.compile(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)")
# decimal degrees typed in a message: at least three decimals, so prices and times are not taken
PAIR_TEXT_RE = re.compile(r"(?<![\d.])(-?\d{1,3}\.\d{3,})\s*[,;\s]\s*(-?\d{1,3}\.\d{3,})(?![\d.])")
DMS_TEXT_RE = re.compile(r"(\d{1,3}\s*°[^°\n]{0,18}?[NSns])[\s,]*(\d{1,3}\s*°[^°\n]{0,18}?[EWew])")
# UTM typed in a message: e.g. "UTM 38N 674123 2733456", "36N E:330000 N:3325000", "37R 512345.5, 2734567.2"
BAND_S_NORTHING = (3_540_000.0, 4_430_000.0)     # northings of latitude 32° to 40° north
UTM_RE = re.compile(
    r"(?:(?:\butm\b|\bzone\b|منطقة)\s*[:\-]?\s*)?"
    r"\b([1-5]?\d|60)\s*([C-HJ-NP-Xc-hj-np-x]|شمال|جنوب)\b\s*[:,\-;/]?\s*"
    r"(?:([ENen])\s*[:=]?\s*)?(\d{6,7}(?:\.\d+)?)\s*[,;\s/]+\s*"
    r"(?:([ENen])\s*[:=]?\s*)?(\d{6,7}(?:\.\d+)?)(?![\d.])",
    re.I,
)
# UTM without an explicit zone when "UTM" is written and a default UTM zone is known
UTM_NOZONE_RE = re.compile(
    r"\butm\b\s*[:\-]?\s*"
    r"(?:([ENen])\s*[:=]?\s*)?(\d{6,7}(?:\.\d+)?)\s*[,;\s/]+\s*"
    r"(?:([ENen])\s*[:=]?\s*)?(\d{6,7}(?:\.\d+)?)(?![\d.])",
    re.I,
)
# ITM (Israeli TM EPSG:2039 or Irish TM EPSG:2157) typed in a message: e.g. "ITM 219500 631800"
ITM_RE = re.compile(
    r"\bitm\b\s*[:\-]?\s*"
    r"(?:([ENenXYxy])\s*[:=]?\s*)?(\d{5,7}(?:\.\d+)?)\s*[,;\s/]+\s*"
    r"(?:([ENenXYxy])\s*[:=]?\s*)?(\d{5,7}(?:\.\d+)?)(?![\d.])",
    re.I,
)
LABEL_RE = re.compile(r"^\s*(?:location|الموقع|موقع)\s*:\s*", re.I)

AUTO, DAY_FIRST, MONTH_FIRST = 0, 1, 2


def is_system_sender(name):
    """True when the text before the first colon of a line is a sentence of WhatsApp itself, not a person."""
    if QUOTE_RE.search(name):
        return True
    words = name.split()
    return len(words) >= 3 and words[0].lower() in ("you", "أنت")


def clean(line):
    return SPACES.sub(" ", MARKS.sub("", line))


def _header_key(line):
    """Digits and commas as plain ASCII, one character for one, so positions
    found in the key are positions in the line."""
    return line.translate(ARABIC_DIGITS).replace("،", ",").replace("٫", ".")


def read_chat(path):
    """The text of an exported chat (.txt, or the .zip WhatsApp makes), with size and zip-bomb limits."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".txt")]
            if not names:
                raise ValueError("no chat text in the ZIP file")
            names.sort(key=lambda n: (os.path.basename(n) != "_chat.txt", "whatsapp" not in n.lower(), len(n)))
            info = z.getinfo(names[0])
            if info.file_size > MAX_CHAT_BYTES:
                raise ValueError("the chat file inside the ZIP is larger than 50 MB")
            if info.file_size > 1024 * 1024 and info.file_size > MAX_ZIP_RATIO * max(1, info.compress_size):
                raise ValueError("the ZIP entry expands suspiciously far")
            with z.open(info) as f:
                data = f.read(MAX_CHAT_BYTES + 1)
            if len(data) > MAX_CHAT_BYTES:
                raise ValueError("the chat file inside the ZIP is larger than 50 MB")
    else:
        if os.path.getsize(path) > MAX_CHAT_BYTES:
            raise ValueError("the chat file is larger than 50 MB")
        with open(path, "rb") as f:
            data = f.read(MAX_CHAT_BYTES + 1)
        if len(data) > MAX_CHAT_BYTES:
            raise ValueError("the chat file is larger than 50 MB")
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    text = rv.decode_text(data).text        # one damaged letter does not turn the whole chat into cp1256
    return data.decode("utf-8", "replace") if text is None else text


def parse_messages(text):
    """[{line, raw_date, time, sender, text}] - continuation lines belong to the
    message above them; system messages have sender ''."""
    messages = []
    for no, raw in enumerate(text.splitlines(), 1):
        line = clean(raw)
        key = _header_key(line)
        m = IOS_RE.match(key) or ANDROID_RE.match(key)
        if m is None:
            if messages and line.strip():
                messages[-1]["text"] += "\n" + line.strip()
            continue
        body = line[m.start(8):]
        sm = SENDER_RE.match(body)
        if sm and is_system_sender(sm.group(1)):
            sm = None
        sender, msg = (sm.group(1).strip(), sm.group(2)) if sm else ("", body)
        ampm = (m.group(7) or "").replace(".", "").replace(" ", "").lower()
        messages.append({"line": no, "date": (int(m.group(1)), int(m.group(2)), int(m.group(3))),
                         "time": (int(m.group(4)), int(m.group(5)), int(m.group(6) or 0), ampm),
                         "sender": sender, "text": msg.strip()})
    return messages


def date_order(messages):
    """'ymd', 'dmy' or 'mdy' from the dates of the chat; None when every date
    could be either (then the caller decides)."""
    day_first = month_first = False
    for m in messages:
        a, b, _c = m["date"]
        if a > 31:
            return "ymd"
        if a > 12:
            day_first = True
        elif b > 12:
            month_first = True
    if day_first and not month_first:
        return "dmy"
    if month_first and not day_first:
        return "mdy"
    return None


def to_datetime(m, order):
    a, b, c = m["date"]
    if order == "ymd":
        y, mo, d = a, b, c
    elif order == "mdy":
        mo, d, y = a, b, c
    else:
        d, mo, y = a, b, c
    if y < 100:
        y += 2000
    h, mi, s, ampm = m["time"]
    if ampm in ("pm", "م") and h < 12:
        h += 12
    elif ampm in ("am", "ص") and h == 12:
        h = 0
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None


def _valid(lat, lon):
    return -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)


def _to_wgs84(x, y, epsg):
    crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
    if not crs.isValid():
        return None
    try:
        xf = QgsCoordinateTransform(crs, WGS84, QgsProject.instance().transformContext())
        p = xf.transform(QgsPointXY(x, y))
    except Exception:  # noqa: BLE001
        return None
    if math.isfinite(p.x()) and math.isfinite(p.y()) and _valid(p.y(), p.x()):
        return p.y(), p.x()
    return None


def _resolve_en(lbl1, v1, lbl2, v2, e_lo, e_hi, n_lo, n_hi):
    l1 = (lbl1 or "").upper()
    l2 = (lbl2 or "").upper()
    if l1 in ("N", "Y") and l2 in ("E", "X"):
        e, n = v2, v1
    elif l1 in ("E", "X") and l2 in ("N", "Y"):
        e, n = v1, v2
    elif e_lo <= v1 <= e_hi and n_lo <= v2 <= n_hi:
        e, n = v1, v2
    elif e_lo <= v2 <= e_hi and n_lo <= v1 <= n_hi:
        e, n = v2, v1
    else:
        return None
    if e_lo <= e <= e_hi and n_lo <= n <= n_hi:
        return e, n
    return None


def _band_s(northing, area_lat):
    """"S" after a UTM zone is latitude band S (32° to 40° north: Iraq, Syria, Turkey) when the northing lies in
    it and the project or chat is not in the south; else it means South."""
    return BAND_S_NORTHING[0] <= northing <= BAND_S_NORTHING[1] and not (area_lat is not None and area_lat < 0)


def parse_utm_text(s, default_zone=None, area_lat=None, notes=None):
    """Parse a typed UTM coordinate string -> (lat, lon) in WGS 84, or None. ``notes`` (a list) gets "band S"
    when the letter S was read as the latitude band."""
    m = UTM_RE.search(s)
    if m:
        zone = int(m.group(1))
        if not (1 <= zone <= 60):
            return None
        band = m.group(2)
        if band == "شمال":
            north = True
        elif band == "جنوب":
            north = False
        else:
            b = band.upper()
            north = (b == "N") if b in ("N", "S") else (b >= "N")
        en = _resolve_en(m.group(3), float(m.group(4)), m.group(5), float(m.group(6)),
                         100_000.0, 900_000.0, 0.0, 10_000_000.0)
        if en is None:
            return None
        if band.upper() == "S" and _band_s(en[1], area_lat):
            north = True
            if notes is not None:
                notes.append("band S")
        epsg = (32600 if north else 32700) + zone
        return _to_wgs84(en[0], en[1], epsg)
    if default_zone is not None:
        m2 = UTM_NOZONE_RE.search(s)
        if m2:
            zone, north = default_zone
            en = _resolve_en(m2.group(1), float(m2.group(2)), m2.group(3), float(m2.group(4)),
                             100_000.0, 900_000.0, 0.0, 10_000_000.0)
            if en is None:
                return None
            return _to_wgs84(en[0], en[1], (32600 if north else 32700) + zone)
    return None


def parse_itm_text(s):
    """Parse a typed ITM coordinate string (Israeli TM EPSG:2039 or Irish TM EPSG:2157) -> (lat, lon) or None."""
    m = ITM_RE.search(s)
    if not m:
        return None
    v1, v2 = float(m.group(2)), float(m.group(4))
    # Israeli TM (EPSG:2039): E ~ 100 000..320 000, N ~ 350 000..850 000
    il = _resolve_en(m.group(1), v1, m.group(3), v2, 100_000.0, 320_000.0, 350_000.0, 850_000.0)
    if il is not None:
        return _to_wgs84(il[0], il[1], 2039)
    # Irish TM (EPSG:2157): E ~ 400 000..800 000, N ~ 500 000..1 000 000
    ie = _resolve_en(m.group(1), v1, m.group(3), v2, 400_000.0, 800_000.0, 500_000.0, 1_000_000.0)
    if ie is not None:
        return _to_wgs84(ie[0], ie[1], 2157)
    return None


def find_location(text, default_utm_zone=None, area_lat=None, notes=None):
    """(lat, lon, link, line) or (lat, lon, link, line, kind) of the first position in a message, or
    ('short', link, line) for a short link that needs the internet, ('live',) for a live location, or None."""
    for line in text.splitlines():
        for url in URL_RE.findall(line):
            url = url.rstrip(").,،>]")
            u = unquote(unquote(url))
            for rx in (OSM_RE, PIN_RE, GEO_RE, LINK_RE):
                found = list(rx.finditer(u))
                if found:
                    mm = found[-1 if rx is PIN_RE else 0]
                    lat, lon = float(mm.group(1)), float(mm.group(2))
                    if _valid(lat, lon):
                        return lat, lon, url, line.strip()
            if SHORT_RE.match(url):
                return "short", url, line.strip()
        s = normalise_text(line)
        itm = parse_itm_text(s)
        if itm is not None:
            return itm[0], itm[1], "", line.strip(), "itm"
        utm = parse_utm_text(s, default_zone=default_utm_zone, area_lat=area_lat, notes=notes)
        if utm is not None:
            return utm[0], utm[1], "", line.strip(), "utm"
        mm = PAIR_TEXT_RE.search(s)
        if mm:
            lat, lon = float(mm.group(1)), float(mm.group(2))
            if _valid(lat, lon):
                return lat, lon, "", line.strip()
        mm = DMS_TEXT_RE.search(s)
        if mm:
            lat, _h = parse_angle(mm.group(1))
            lon, _h = parse_angle(mm.group(2))
            if lat is not None and lon is not None and _valid(lat, lon):
                return lat, lon, "", line.strip()
    if LIVE_RE.search(text):
        return ("live",)
    return None


def _is_plain(m, default_utm_zone=None):
    return bool(m["sender"]) and m["text"] and not MEDIA_RE.search(m["text"]) \
        and find_location(m["text"], default_utm_zone=default_utm_zone) is None \
        and not URL_RE.search(m["text"])


def context_for(messages, i, default_utm_zone=None):
    """What the sender said about the location: the rest of the location message,
    else the nearest plain text message of the same sender within two messages."""
    m = messages[i]
    rest = []
    for ln in m["text"].splitlines():
        s = normalise_text(URL_RE.sub(" ", ln))
        s = ITM_RE.sub(" ", UTM_RE.sub(" ", UTM_NOZONE_RE.sub(" ", s)))
        s = DMS_TEXT_RE.sub(" ", PAIR_TEXT_RE.sub(" ", s))
        s = LABEL_RE.sub("", s).strip(" ,.:;-–()")
        if re.search(r"[^\W\d_]", s):
            rest.append(s)
    if rest:
        return " ".join(rest)
    for off in (1, -1, 2, -2):
        j = i + off
        if 0 <= j < len(messages) and messages[j]["sender"] == m["sender"] \
                and _is_plain(messages[j], default_utm_zone=default_utm_zone):
            return messages[j]["text"]
    return ""


def project_area_wgs84(prj=None):
    """(center_lat, center_lon) of the current project's data (or regional CRS), or None when unknown."""
    prj = prj or QgsProject.instance()
    if prj is None:
        return None
    box = None
    for lyr in prj.mapLayers().values():
        if not lyr.isValid() or not has_place(lyr.extent()):   # one point or a line is a place too
            continue
        try:
            xf = QgsCoordinateTransform(lyr.crs(), WGS84, prj.transformContext())
            ext = xf.transformBoundingBox(lyr.extent())
        except Exception:  # noqa: BLE001
            continue
        if has_place(ext) and ext.width() < 120 and ext.height() < 90:
            if box is None:
                box = QgsRectangle(ext)
            else:
                box.combineExtentWith(ext)
    if box is not None:
        c = box.center()
        if _valid(c.y(), c.x()):
            return (c.y(), c.x())
    crs = prj.crs()
    if crs.isValid() and not crs.isGeographic() and crs.authid() != "EPSG:3857":
        b = crs.bounds()
        if not b.isEmpty() and b.width() < 60 and b.height() < 60:
            c = b.center()
            if _valid(c.y(), c.x()):
                return (c.y(), c.x())
    return None


def project_utm_zone(prj=None):
    """(zone: int, north: bool) when the project CRS is a WGS 84 UTM zone, else None."""
    prj = prj or QgsProject.instance()
    if prj is None:
        return None
    auth = (prj.crs().authid() or "").upper()
    if auth.startswith("EPSG:"):
        try:
            code = int(auth.split(":", 1)[1])
        except ValueError:
            return None
        if 32601 <= code <= 32660:
            return (code - 32600, True)
        if 32701 <= code <= 32760:
            return (code - 32700, False)
    return None


def swap_suspects(points, project_center=None):
    """Typed degree coordinates that look written longitude first: [point] among ``points``.
    Compared against the chat's own map links when present, and also against ``project_center`` (lat, lon)
    when the project covers a known area."""
    refs = []
    link_pts = sorted((p["lat"], p["lon"]) for p in points if not p.get("typed"))
    if link_pts:
        refs.append((sorted(r[0] for r in link_pts)[len(link_pts) // 2],
                     sorted(r[1] for r in link_pts)[len(link_pts) // 2]))
    if project_center is not None and len(project_center) == 2:
        refs.append((float(project_center[0]), float(project_center[1])))
    if not refs:
        return []
    out = []
    for p in points:
        if not p.get("typed") or p.get("coord_kind", "deg") != "deg":
            continue
        if not (abs(p["lon"]) <= 90 and abs(p["lat"]) <= 180):
            continue
        for mlat, mlon in refs:
            read = math.hypot(p["lat"] - mlat, p["lon"] - mlon)
            swapped = math.hypot(p["lon"] - mlat, p["lat"] - mlon)
            if read > 5 and swapped < read / 5:
                out.append(p)
                break
    return out


def extract(text, order=AUTO, sender_filter="", date_from=None, date_to=None, lon_first=False,
            project_center=None, default_utm_zone=None):
    """Locations of a chat: (points, info). points: [{lat, lon, sender, sent_at,
    message, context, link, line, typed, coord_kind}]; info: counts, short links, live locations,
    date order used, typed pairs that look swapped. ``lon_first`` reads the degree coordinates typed in messages
    as longitude, latitude."""
    messages = parse_messages(text)
    found = date_order(messages)
    if order == DAY_FIRST:
        used = "dmy" if found != "ymd" else "ymd"
    elif order == MONTH_FIRST:
        used = "mdy" if found != "ymd" else "ymd"
    else:
        used = found or "dmy"
    points, short, live, band_s = [], [], [], []
    area_lat = project_center[0] if project_center else None
    if area_lat is None:        # the chat's own map links say where the team is
        links = []
        for m in messages:
            if "http" in m["text"] or "geo:" in m["text"]:
                loc = find_location(m["text"])
                if loc and loc[0] not in ("short", "live") and len(loc) < 5 and loc[2]:
                    links.append(loc[0])
        area_lat = sorted(links)[len(links) // 2] if links else None
    needle = (sender_filter or "").strip().lower()
    for i, m in enumerate(messages):
        if needle and needle not in m["sender"].lower():
            continue
        when = to_datetime(m, used)
        if when is not None and ((date_from and when.date() < date_from) or (date_to and when.date() > date_to)):
            continue
        notes = []
        loc = find_location(m["text"], default_utm_zone=default_utm_zone, area_lat=area_lat, notes=notes)
        if notes:
            band_s.append(m["line"])
        if loc is None:
            continue
        if loc[0] == "short":
            short.append((m["line"], m["sender"], loc[1]))
            continue
        if loc[0] == "live":
            live.append((m["line"], m["sender"]))
            continue
        lat, lon, link, line = loc[0], loc[1], loc[2], loc[3]
        coord_kind = loc[4] if len(loc) >= 5 else ("link" if link else "deg")
        typed = (coord_kind == "deg")
        if typed and lon_first:
            lat, lon = lon, lat
            if not _valid(lat, lon):
                continue
        points.append({"lat": lat, "lon": lon, "sender": m["sender"], "sent_at": when,
                       "message": LABEL_RE.sub("", line) or line,
                       "context": context_for(messages, i, default_utm_zone=default_utm_zone),
                       "link": link, "line": m["line"], "typed": typed, "coord_kind": coord_kind})
    info = {"messages": len(messages), "short": short, "live": live, "order": used, "band_s": band_s,
            "order_guessed": found is None and order == AUTO,
            "swap_suspects": [] if lon_first else swap_suspects(points, project_center=project_center)}
    return points, info


class WhatsAppLocations(BiruniAlgorithm):
    """Locations shared in a WhatsApp chat as a point layer."""

    ID = "whatsapplocations"
    NAME = "WhatsApp chat locations to points"
    GROUP = "Engineering office"
    GROUP_ID = "office"
    HELP = ("Turns the locations a field team sent in a WhatsApp chat into points: who sent each one, when, the "
            "location message and what the sender wrote next to it (for example 'pole number 15'). Export the "
            "chat from WhatsApp (chat menu - More - Export chat, with or without media) and choose the .txt or "
            ".zip file. Android and iPhone exports in English or Arabic are understood, with map links (Google "
            "Maps, Apple Maps, OpenStreetMap) and coordinates typed in decimal degrees, DMS, UTM (e.g. '38N "
            "674000 2733000') or ITM (e.g. 'ITM 219500 631800'). When typed degree pairs look swapped for the "
            "chat or project area, a warning offers the longitude-first option. Use the privacy option to leave "
            "out sender names and message text before sharing. Short links (maps.app.goo.gl) and live locations "
            "are listed in the log so they can be asked for again.")

    INPUT, DATE_ORDER, SENDER, DATE_FROM, DATE_TO, LON_FIRST, OMIT_PRIVATE, OUTPUT = (
        "INPUT", "DATE_ORDER", "SENDER", "DATE_FROM", "DATE_TO", "LON_FIRST", "OMIT_PRIVATE", "OUTPUT")
    ORDERS = ["Automatic", "Day first (31/12/2024)", "Month first (12/31/2024)"]

    def initAlgorithm(self, config=None):  # noqa: N802
        self.addParameter(QgsProcessingParameterFile(
            self.INPUT, tr("Exported WhatsApp chat (.txt or .zip)"),
            fileFilter=tr("WhatsApp chat") + " (*.txt *.zip *.TXT *.ZIP)"))
        self.addParameter(QgsProcessingParameterEnum(
            self.DATE_ORDER, tr("Dates in the chat"), [tr(o) for o in self.ORDERS], defaultValue=0))
        self.addParameter(QgsProcessingParameterString(
            self.SENDER, tr("Only from senders whose name contains"), optional=True))
        self.addParameter(QgsProcessingParameterDateTime(
            self.DATE_FROM, tr("From date"), Qgis.ProcessingDateTimeParameterDataType.Date, optional=True))
        self.addParameter(QgsProcessingParameterDateTime(
            self.DATE_TO, tr("To date"), Qgis.ProcessingDateTimeParameterDataType.Date, optional=True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.LON_FIRST, tr("Typed coordinates are written longitude first (x, y)"), defaultValue=False))
        self.addParameter(QgsProcessingParameterBoolean(
            self.OMIT_PRIVATE, tr("Leave out sender names and message text (for sharing)"), defaultValue=False))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, tr("Chat locations"), Qgis.ProcessingSourceType.VectorPoint))

    def _date(self, parameters, name, context):
        if parameters.get(name) in (None, ""):
            return None
        d = self.parameterAsDateTime(parameters, name, context)
        if not d.isValid():
            return None
        q = d.date()
        return datetime(q.year(), q.month(), q.day()).date()

    def processAlgorithm(self, parameters, context, feedback):  # noqa: N802
        path = self.parameterAsFile(parameters, self.INPUT, context)
        if not path or not os.path.exists(path):
            raise QgsProcessingException(tr("Choose the exported chat file."))
        try:
            text = read_chat(path)
        except (OSError, ValueError, zipfile.BadZipFile) as e:
            raise QgsProcessingException(tr("The chat could not be read: {e}").format(e=e))
        prj = context.project() or QgsProject.instance()
        proj_center = project_area_wgs84(prj)
        utm_zone = project_utm_zone(prj)
        omit_private = self.parameterAsBool(parameters, self.OMIT_PRIVATE, context)
        points, info = extract(text, self.parameterAsEnum(parameters, self.DATE_ORDER, context),
                               self.parameterAsString(parameters, self.SENDER, context),
                               self._date(parameters, self.DATE_FROM, context),
                               self._date(parameters, self.DATE_TO, context),
                               self.parameterAsBool(parameters, self.LON_FIRST, context),
                               project_center=proj_center, default_utm_zone=utm_zone)
        if not info["messages"]:
            raise QgsProcessingException(tr("This file does not look like an exported WhatsApp chat."))

        fields = QgsFields()
        if omit_private:
            spec = (("sent_at", QMetaType.Type.QDateTime), ("coord_type", QMetaType.Type.QString),
                    ("chat_line", QMetaType.Type.Int))
        else:
            spec = (("sender", QMetaType.Type.QString), ("sent_at", QMetaType.Type.QDateTime),
                    ("message", QMetaType.Type.QString), ("context", QMetaType.Type.QString),
                    ("link", QMetaType.Type.QString), ("chat_line", QMetaType.Type.Int))
        for name, kind in spec:
            fields.append(QgsField(name, kind))
        sink, dest = self.parameterAsSink(parameters, self.OUTPUT, context, fields, Qgis.WkbType.Point, WGS84)
        for p in points:
            if feedback.isCanceled():
                break
            f = QgsFeature(fields)
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(p["lon"], p["lat"])))
            when = p["sent_at"]
            qdt = QDateTime(QDate(when.year, when.month, when.day), QTime(when.hour, when.minute, when.second)) \
                if when else None
            if omit_private:
                f.setAttributes([qdt, p["coord_kind"], p["line"]])
            else:
                f.setAttributes([p["sender"], qdt, p["message"], p["context"], p["link"], p["line"]])
            sink.addFeature(f, QgsFeatureSink.Flag.FastInsert)

        feedback.pushInfo(tr("{m} messages read, {p} locations found.").format(m=info["messages"], p=len(points)))
        if info["order_guessed"]:
            feedback.pushWarning(tr("The dates could be day/month or month/day; read as day first. Choose the "
                                    "order of the dates if they look wrong."))
        if info["band_s"]:
            listed = ", ".join(str(n) for n in info["band_s"][:20]) + ("…" if len(info["band_s"]) > 20 else "")
            feedback.pushWarning(tr("The letter S after the UTM zone was read as latitude band S (32° to 40° north), "
                                    "not South, in lines: {lines}").format(lines=listed))
        if info["swap_suspects"]:
            feedback.pushWarning(tr("{n} typed coordinates look swapped (longitude first?) for the chat or project "
                                    "area. Run again with 'Typed coordinates are written longitude first (x, y)' "
                                    "checked to fix them:").format(n=len(info["swap_suspects"])))
            for p in info["swap_suspects"][:20]:
                who = "" if omit_private else f" - {p['sender']}"
                feedback.pushWarning(f"  {tr('line')} {p['line']}{who}: {p['lat']}, {p['lon']}")
        if info["short"]:
            feedback.pushWarning(tr("{n} short map links (maps.app.goo.gl) have no position inside them - open "
                                    "them or ask for the location again:").format(n=len(info["short"])))
            for line, sender, link in info["short"][:20]:
                who = "" if omit_private else f" - {sender}"
                feedback.pushWarning(f"  {tr('line')} {line}{who}: {link}")
        if info["live"]:
            feedback.pushWarning(tr("{n} live locations are not saved in the exported chat:").format(
                n=len(info["live"])))
            for line, sender in info["live"][:20]:
                who = "" if omit_private else f" - {sender}"
                feedback.pushWarning(f"  {tr('line')} {line}{who}")
        feedback.setProgress(100)
        return {self.OUTPUT: dest, "POINT_COUNT": len(points), "SHORT_LINK_COUNT": len(info["short"]),
                "LIVE_COUNT": len(info["live"]), "MESSAGE_COUNT": info["messages"],
                "SWAP_SUSPECT_COUNT": len(info["swap_suspects"])}
