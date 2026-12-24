"""GNSS products for the office post-processing: broadcast navigation and precise orbits/clocks, from public mirrors.

No accounts, no keys. A download tells the mirror one thing: the date (and week) of the day asked for; never a
position, a name or a file of the user's. Sources, all plain anonymous https:

    broadcast (all systems, one merged file per day)   igs.bkg.bund.de  /root_ftp/IGS/BRDC/<yyyy>/<ddd>/
    precise orbits + clocks, rapid (about a day late)   isdc-data.gfz.de (GFZ), navigation-office.esa.int (ESA),
                                                        igs.bkg.bund.de (IGS rapid)
    precise, final (about two weeks late)               navigation-office.esa.int (ESA final)
    satellite antenna offsets (optional, ~45 MB)        igs.bkg.bund.de /root_ftp/IGS/station/general/igs20.atx

CDDIS needs an Earthdata login and is not used. Files are cached (``cache_dir()``), unzipped once, and written
atomically, so a half download never looks like a product. Offline (or ``offline=True``) the cache and the file the
user picked by hand (``use_file``) are all there is; the callers say so in plain words instead of failing silently.
"""
import datetime as _dt
import gzip
import http.client
import os
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zlib

from . import gtime

USER_AGENT = "BiruniGIS-gnsspp/1"      # a name only: no contact details, nothing about the user
TIMEOUT_S = 40
MAX_BYTES = 120 * 1024 * 1024          # refuse anything larger than this (igs20.atx is ~45 MB)
BRDC_BASE = "https://igs.bkg.bund.de/root_ftp/IGS/BRDC"
ATX_URLS = ["https://igs.bkg.bund.de/root_ftp/IGS/station/general/igs20.atx",
            "https://files.igs.org/pub/station/general/igs20.atx"]
# a file of a day that is not over yet keeps growing; re-fetch a cached copy older than this (seconds)
FRESH_S = 2 * 3600
# products need about this long to appear after the end of their day (days): do not even ask earlier
LATENCY_DAYS = {"RAP": 1.0, "FIN": 11.0}


class ProductError(Exception):
    """Something that could not be got; the message says what and why (English, for the log and the dialog)."""


class Offline(ProductError):
    pass


# ---- where things are ----------------------------------------------------------------------------------------------
def cache_dir():
    """<user's Biruni data folder>/gnss_products (BIRUNI_GNSS_CACHE overrides it). Created on demand."""
    d = os.environ.get("BIRUNI_GNSS_CACHE")
    if not d:
        try:
            from qgis.core import QgsApplication

            base = QgsApplication.qgisSettingsDirPath()
            d = os.path.join(base, "biruni", "gnss_products") if base else ""
        except Exception:  # noqa: BLE001 - plain Python
            d = ""
        if not d:
            d = os.path.join(os.path.expanduser("~"), ".biruni", "gnss_products")
    os.makedirs(d, exist_ok=True)
    return d


def as_date(d):
    if isinstance(d, _dt.datetime):
        return d.date()
    return d


def brdc_names(d):
    """Names the merged daily broadcast file has had on the mirror, the likely one for that year first: BRDC00IGS_R
    (2022 on), BRDC00WRD_R (2017-2021), BRDC00WRD_U (2016 and before)."""
    d = as_date(d)
    tail = "_%04d%03d0000_01D_MN.rnx.gz" % (d.year, gtime.day_of_year(d))
    order = ["BRDC00IGS_R", "BRDC00WRD_R", "BRDC00WRD_U"]
    if d.year < 2017:
        order = ["BRDC00WRD_U", "BRDC00WRD_R", "BRDC00IGS_R"]
    elif d.year < 2022:
        order = ["BRDC00WRD_R", "BRDC00IGS_R", "BRDC00WRD_U"]
    return [p + tail for p in order]


def brdc_name(d):
    return brdc_names(d)[0]


def brdc_url(d, name=None):
    d = as_date(d)
    return "%s/%04d/%03d/%s" % (BRDC_BASE, d.year, gtime.day_of_year(d), name or brdc_name(d))


class Precise:
    """One candidate analysis: centre, kind (FIN/RAP), and the urls/names of its orbit and clock file for a day."""

    def __init__(self, centre, kind, base, orb, clk, d):
        self.centre, self.kind, self.date = centre, kind, as_date(d)
        self.orb_name, self.clk_name = orb, clk
        self.orb_url, self.clk_url = base + orb, base + clk

    @property
    def label(self):
        return "%s %s" % (self.centre, "final" if self.kind == "FIN" else "rapid")

    def __repr__(self):
        return "Precise(%s %s %s)" % (self.centre, self.kind, self.date)


def precise_candidates(d, today=None):
    """Orbit+clock candidates for a UTC date, best first. A recent day gets rapid products only (final ones are not
    out yet); an old one tries the final analysis first. Names follow the long IGS convention."""
    d = as_date(d)
    today = as_date(today) if today else _dt.datetime.now(_dt.timezone.utc).date()
    age = (today - d).days
    wk = gtime.gps_week(d)
    ddd = "%04d%03d0000" % (d.year, gtime.day_of_year(d))
    out = []

    def add(centre, kind, base, orb_step, clk_name):
        out.append(Precise(centre, kind, base, "%s0OPS%s_%s_01D_%s_ORB.SP3.gz" % (centre, kind, ddd, orb_step),
                           "%s0OPS%s_%s_01D_%s" % (centre, kind, ddd, clk_name), d))

    esa = "https://navigation-office.esa.int/products/gnss-products/%d/" % wk
    gfz = "https://isdc-data.gfz.de/gnss/products/rapid/w%d/" % wk
    igs = "https://igs.bkg.bund.de/root_ftp/IGS/products/%d/" % wk
    if age >= LATENCY_DAYS["FIN"]:
        add("ESA", "FIN", esa, "05M", "30S_CLK.CLK.gz")
        add("IGS", "FIN", igs, "15M", "30S_CLK.CLK.gz")      # file names of the final series not seen on the mirror yet
    if age >= LATENCY_DAYS["RAP"]:
        add("GFZ", "RAP", gfz, "05M", "30S_CLK.CLK.gz")
        add("ESA", "RAP", esa, "05M", "30S_CLK.CLK.gz")
        add("IGS", "RAP", igs, "15M", "05M_CLK.CLK.gz")
    return out


# ---- fetching ----------------------------------------------------------------------------------------------------------
def _open(url, opener=None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    return (opener or urllib.request.urlopen)(req, timeout=TIMEOUT_S)


def _download(url, dest, opener=None, progress=None, cancelled=None, min_bytes=64, max_bytes=MAX_BYTES):
    """Download to ``dest`` atomically. ProductError (404 etc.) / Offline (network down). The file is checked to be a
    gzip when its name says so (a mirror's HTML error page must not be taken for data)."""
    if not str(url).lower().startswith("https://"):
        raise ProductError("only https URLs are allowed: %s" % url)
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    fd, part = tempfile.mkstemp(prefix=os.path.basename(dest) + ".", suffix=".part", dir=os.path.dirname(dest))
    os.close(fd)
    try:
        try:
            with _open(url, opener) as r, open(part, "wb") as f:
                total = int(getattr(r, "length", 0) or 0)
                if max_bytes and total > max_bytes:
                    raise ProductError("%s: file is larger than %d MB" % (url, max_bytes // (1024 * 1024)))
                done = 0
                while True:
                    if cancelled is not None and cancelled():
                        raise ProductError("cancelled")
                    buf = r.read(1 << 18)
                    if not buf:
                        break
                    done += len(buf)
                    if max_bytes and done > max_bytes:
                        raise ProductError("%s: download exceeded %d MB limit" % (url, max_bytes // (1024 * 1024)))
                    f.write(buf)
                    if progress is not None:
                        progress(done, total)
                if total and done < total:      # a dropped connection can end a read without any error
                    raise ProductError("%s: download interrupted (%d of %d bytes)" % (url, done, total))
        except http.client.HTTPException as e:
            raise ProductError("%s: download interrupted (%s)" % (url, type(e).__name__)) from e
        except urllib.error.HTTPError as e:
            raise ProductError("%s: HTTP %s" % (url, e.code)) from e
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise Offline("%s: %s" % (url, getattr(e, "reason", e))) from e
        size = os.path.getsize(part)
        if size < min_bytes:
            raise ProductError("%s: only %d bytes" % (url, size))
        if dest.endswith(".gz"):
            with open(part, "rb") as f:
                if f.read(2) != b"\x1f\x8b":
                    raise ProductError("%s: not a gzip file (a web page instead of the product?)" % url)
        os.replace(part, dest)
        return dest
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass


def _gunzip(src, dest):
    fd, part = tempfile.mkstemp(prefix=os.path.basename(dest) + ".", suffix=".part", dir=os.path.dirname(dest))
    os.close(fd)
    try:
        with gzip.open(src, "rb") as a, open(part, "wb") as b:
            shutil.copyfileobj(a, b, 1 << 20)
        os.replace(part, dest)
    except (OSError, EOFError, zlib.error) as e:
        raise ProductError("%s: damaged gzip (%s)" % (src, e)) from e
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
    return dest


class Fetched:
    def __init__(self, path, source, url="", from_cache=False):
        self.path, self.source, self.url, self.from_cache = path, source, url, from_cache

    def __repr__(self):
        return "Fetched(%s, %s%s)" % (os.path.basename(self.path), self.source, ", cached" if self.from_cache else "")


def _fresh(path, d, now=None):
    """Is a cached file of day ``d`` complete? A past day's file is; today's (and yesterday's, just after midnight UTC)
    may still be growing, so it is trusted for FRESH_S only."""
    now = now or time.time()
    today = _dt.datetime.fromtimestamp(now, _dt.timezone.utc).date()
    if as_date(d) < today - _dt.timedelta(days=1):
        return True
    return now - os.path.getmtime(path) < FRESH_S


def _cached_or_fetch(name, urls, d, source, offline, opener, progress, cancelled, now=None):
    cdir = cache_dir()
    plain = os.path.join(cdir, name[:-3] if name.endswith(".gz") else name)
    if os.path.isfile(plain) and os.path.getsize(plain) > 0 and _fresh(plain, d, now):
        return Fetched(plain, source, urls[0], True)
    if offline:
        if os.path.isfile(plain) and os.path.getsize(plain) > 0:
            return Fetched(plain, source + " (cached, may be incomplete)", urls[0], True)
        raise Offline("offline, and %s is not in the cache" % name)
    gz = os.path.join(cdir, name)
    last = None
    for u in urls:
        try:
            _download(u, gz, opener, progress, cancelled)
            if name.endswith(".gz"):
                _gunzip(gz, plain)
                try:
                    os.remove(gz)
                except OSError:
                    pass
            return Fetched(plain, source, u, False)
        except Offline as e:
            last = e
            break                       # the network is down: another mirror will not help
        except ProductError as e:
            last = e
    if os.path.isfile(plain) and os.path.getsize(plain) > 0:      # an older copy beats nothing
        return Fetched(plain, source + " (cached, could not be refreshed)", urls[0], True)
    raise last or ProductError("no source for " + name)


def fetch_brdc(d, offline=False, opener=None, progress=None, cancelled=None, now=None):
    """Merged multi-GNSS broadcast navigation file of a UTC date -> Fetched (path of the unzipped RINEX)."""
    d = as_date(d)
    last = None
    for name in brdc_names(d):
        try:
            return _cached_or_fetch(name, [brdc_url(d, name)], d, "BKG BRDC", offline, opener, progress, cancelled, now)
        except Offline:
            raise
        except ProductError as e:
            last = e
    raise last


def fetch_precise(d, offline=False, opener=None, progress=None, cancelled=None, today=None, now=None):
    """Orbit and clock files of a UTC date from the best analysis that has both -> (Fetched orbit, Fetched clock, label).
    ProductError when no analysis has them (too recent, or not on the mirrors), Offline when the network is down."""
    d = as_date(d)
    cands = precise_candidates(d, today)
    if not cands:
        raise ProductError("precise products for %s are not out yet (they appear about a day after the day ends)" % d)
    errs = []
    for c in cands:
        try:
            orb = _cached_or_fetch(c.orb_name, [c.orb_url], d, c.label, offline, opener, progress, cancelled, now)
            clk = _cached_or_fetch(c.clk_name, [c.clk_url], d, c.label, offline, opener, progress, cancelled, now)
            return orb, clk, c.label
        except Offline:
            raise
        except ProductError as e:
            errs.append(str(e))
    raise ProductError("no precise orbit and clock found for %s: %s" % (d, "; ".join(errs)))


def fetch_atx(offline=False, opener=None, progress=None, cancelled=None, max_age_days=60):
    """The IGS antenna file (satellite offsets for PPP), refreshed if older than ``max_age_days``. Optional: PPP works
    without it, about a decimetre worse. -> Fetched or ProductError."""
    plain = os.path.join(cache_dir(), "igs20.atx")
    if os.path.isfile(plain) and os.path.getsize(plain) > 1_000_000:
        if offline or time.time() - os.path.getmtime(plain) < max_age_days * 86400:
            return Fetched(plain, "IGS antenna file", ATX_URLS[0], True)
    if offline:
        raise Offline("offline, and igs20.atx is not in the cache")
    last = None
    for u in ATX_URLS:
        try:
            _download(u, plain, opener, progress, cancelled, min_bytes=1_000_000)
            return Fetched(plain, "IGS antenna file", u, False)
        except Offline as e:
            last = e
            break
        except ProductError as e:
            last = e
    if os.path.isfile(plain):
        return Fetched(plain, "IGS antenna file (cached, could not be refreshed)", ATX_URLS[0], True)
    raise last


# ---- manual files ("choose file"), for an office with no internet -----------------------------------------------------------
def use_file(path, copy_to_cache=False):
    """A file the user chose: .gz is unzipped next to the cache copy; .Z (UNIX compress) is refused with a clear message.
    -> Fetched with source 'chosen by hand'. The file is only read, never moved."""
    if not os.path.isfile(path):
        raise ProductError("no such file: " + path)
    low = path.lower()
    if low.endswith(".z"):
        raise ProductError("a .Z (UNIX compress) file cannot be opened here: unzip it first, or choose the .gz / plain file")
    if low.endswith(".gz"):
        dest = os.path.join(cache_dir(), "manual_" + os.path.basename(path)[:-3])
        _gunzip(path, dest)
        return Fetched(dest, "chosen by hand", path)
    if copy_to_cache:
        dest = os.path.join(cache_dir(), "manual_" + os.path.basename(path))
        shutil.copyfile(path, dest)
        return Fetched(dest, "chosen by hand", path)
    return Fetched(path, "chosen by hand", path)


def days_needed(gps_start_s, gps_end_s, margin_s=3600):
    """UTC dates a session touches, with a margin on both sides (a precise file needs the neighbouring day's data near
    midnight)."""
    a = gtime.gps_seconds_to_utc_datetime(gps_start_s - margin_s).date()
    b = gtime.gps_seconds_to_utc_datetime(gps_end_s + margin_s).date()
    out, d = [], a
    while d <= b:
        out.append(d)
        d += _dt.timedelta(days=1)
    return out
