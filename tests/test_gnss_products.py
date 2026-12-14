r"""gnsspp.products: names and addresses of the broadcast and precise GNSS products for a date, the cache, what happens
offline, files chosen by hand, and what a download tells the mirror. Everything runs against a fake mirror; the last
part asks the real BKG / GFZ mirrors once (a few MB) unless BIRUNI_NO_LIVE is set.

Run:  engine\bin\python-qgis.bat tests\test_gnss_products.py
"""
import datetime as dt
import gzip
import io
import os
import shutil
import sys
import tempfile
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, HERE)

from backup_helpers import Checker  # noqa: E402

work = tempfile.mkdtemp(prefix="biruni_gnss_prod_")
os.environ["BIRUNI_GNSS_CACHE"] = os.path.join(work, "cache")

from biruni.gnsspp import gtime, products  # noqa: E402

check = Checker()
D = dt.date

# ---- names and addresses ---------------------------------------------------------------------------------------------------
check(products.brdc_name(D(2026, 12, 6)) == "BRDC00IGS_R_20263400000_01D_MN.rnx.gz", "BRDC name for 2026-12-06 (day 340)")
check(products.brdc_url(D(2026, 12, 6)) == "https://igs.bkg.bund.de/root_ftp/IGS/BRDC/2026/340/BRDC00IGS_R_20263400000_01D_MN.rnx.gz",
      "BRDC address is the BKG mirror, year/day folders")
check(products.brdc_name(D(2026, 1, 1)) == "BRDC00IGS_R_20260010000_01D_MN.rnx.gz", "day 001 is zero-padded")
check(products.brdc_name(D(2028, 12, 31)).startswith("BRDC00IGS_R_20283660000"), "day 366 of a leap year")
check(products.brdc_name(dt.datetime(2026, 12, 6, 23, 59)) == products.brdc_name(D(2026, 12, 6)), "a datetime gives its date's name")
check(gtime.gps_week(D(2026, 12, 6)) == 2448 and gtime.gps_week(D(2026, 12, 12)) == 2448 and gtime.gps_week(D(2026, 12, 13)) == 2449,
      "GPS week 2448 runs 2026-12-06 .. 2026-12-12")
check(products.brdc_name(D(2016, 6, 30)) == "BRDC00WRD_U_20161820000_01D_MN.rnx.gz" and products.brdc_name(D(2019, 4, 10)).startswith("BRDC00WRD_R_20191000000")
      and products.brdc_names(D(2024, 4, 9))[0].startswith("BRDC00IGS_R_"), "the merged file's name depends on the year (WRD_U to 2016, WRD_R 2017-2021, IGS_R from 2022)")
c = products.precise_candidates(D(2026, 12, 6), today=D(2026, 12, 14))
check([x.label for x in c] == ["GFZ rapid", "ESA rapid", "IGS rapid"], f"8 days after: rapid products only, best first ({[x.label for x in c]})")
by = {x.centre: x for x in c}
check(by["GFZ"].orb_url == "https://isdc-data.gfz.de/gnss/products/rapid/w2448/GFZ0OPSRAP_20263400000_01D_05M_ORB.SP3.gz"
      and by["GFZ"].clk_url == "https://isdc-data.gfz.de/gnss/products/rapid/w2448/GFZ0OPSRAP_20263400000_01D_30S_CLK.CLK.gz", "GFZ rapid orbit and clock addresses")
check(by["ESA"].orb_url == "https://navigation-office.esa.int/products/gnss-products/2448/ESA0OPSRAP_20263400000_01D_05M_ORB.SP3.gz"
      and by["ESA"].clk_name == "ESA0OPSRAP_20263400000_01D_30S_CLK.CLK.gz", "ESA rapid addresses")
check(by["IGS"].orb_url == "https://igs.bkg.bund.de/root_ftp/IGS/products/2448/IGS0OPSRAP_20263400000_01D_15M_ORB.SP3.gz"
      and by["IGS"].clk_name == "IGS0OPSRAP_20263400000_01D_05M_CLK.CLK.gz", "IGS rapid (BKG) addresses")
c2 = products.precise_candidates(D(2026, 12, 6), today=D(2027, 1, 20))
check(c2[0].label == "ESA final" and c2[0].orb_name == "ESA0OPSFIN_20263400000_01D_05M_ORB.SP3.gz", "a month later the final analysis comes first")
check(products.precise_candidates(D(2026, 12, 14), today=D(2026, 12, 14)) == [], "today's precise products do not exist yet: no candidates")
check(not any(x.label.endswith("final") for x in products.precise_candidates(D(2026, 12, 6), today=D(2026, 12, 10))), "final products are not asked for before they exist")
t0 = gtime.datetime_to_gps_seconds(dt.datetime(2026, 12, 6, 23, 50, 0))
check(products.days_needed(t0, t0 + 300, margin_s=0) == [D(2026, 12, 6)], "a session inside one day needs that day")
check(products.days_needed(t0, t0 + 1800, margin_s=0) == [D(2026, 12, 6), D(2026, 12, 7)], "a session across midnight UTC needs both days")
check(products.days_needed(t0 - 4 * 3600, t0 - 3 * 3600) == [D(2026, 12, 6)] and len(products.days_needed(t0, t0 + 600)) == 2,
      "the margin pulls the next day in near midnight")

# ---- a fake mirror ---------------------------------------------------------------------------------------------------------------------
NAV_TEXT = ("     3.04           N: GNSS NAV DATA    M: MIXED            RINEX VERSION / TYPE\n" + "x" * 80 + "\n") * 8


class Mirror:
    def __init__(self):
        self.requests = []
        self.mode = "ok"            # ok / 404 / html / down
        self.missing = set()       # url substrings that are 404

    def __call__(self, req, timeout=None):
        self.requests.append(req)
        url = req.full_url
        if self.mode == "down":
            raise urllib.error.URLError("no route to host")
        if self.mode == "404" or any(m in url for m in self.missing):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
        body = b"<html>Error</html>" * 20 if self.mode == "html" else gzip.compress(NAV_TEXT.encode())
        r = io.BytesIO(body)
        r.length = len(body)
        return r


m = Mirror()
f = products.fetch_brdc(D(2026, 12, 6), opener=m)
check(os.path.isfile(f.path) and f.path.endswith("BRDC00IGS_R_20263400000_01D_MN.rnx") and not f.from_cache and open(f.path).read() == NAV_TEXT,
      "fetched and unzipped into the cache")
check(len(m.requests) == 1 and not [p for p in os.listdir(products.cache_dir()) if p.endswith((".part", ".gz"))], "one request, no .part or .gz left behind")
f2 = products.fetch_brdc(D(2026, 12, 6), opener=m)
check(f2.from_cache and f2.path == f.path and len(m.requests) == 1, "a second call is served from the cache, nothing asked")
# privacy: what the mirror sees
req = m.requests[0]
hdrs = {k.lower(): v for k, v in req.header_items()}
check(req.full_url == products.brdc_url(D(2026, 12, 6)) and set(hdrs) <= {"user-agent", "accept-encoding"} and hdrs["user-agent"] == "BiruniGIS-gnsspp/1"
      and req.data is None and req.get_method() == "GET", f"the mirror sees a GET for the date, a generic client name and nothing else ({sorted(hdrs)})")

# an older year: the first name is a 404, the second one is there
m1 = Mirror()
m1.missing = {"BRDC00WRD_U"}
g1 = products.fetch_brdc(D(2016, 6, 30), opener=m1)
check(g1.path.endswith("BRDC00WRD_R_20161820000_01D_MN.rnx") and len(m1.requests) == 2, "a 404 on the likely name falls back to the next name")

# today's file keeps growing: an old copy is fetched again
today = dt.datetime.now(dt.timezone.utc).date()
m2 = Mirror()
a = products.fetch_brdc(today, opener=m2)
check(len(m2.requests) == 1, "today's file is fetched")
products.fetch_brdc(today, opener=m2)
check(len(m2.requests) == 1, "...and trusted for a while")
old = time.time() - 3 * 3600
os.utime(a.path, (old, old))
products.fetch_brdc(today, opener=m2)
check(len(m2.requests) == 2, "...but fetched again when the copy is 3 hours old")

# offline and failures
m3 = Mirror()
m3.mode = "down"
try:
    products.fetch_brdc(D(2026, 12, 5), opener=m3)
    check(False, "network down gives Offline")
except products.Offline as e:
    check(True, "network down gives Offline (" + str(e)[:60] + ")")
check(len(m3.requests) == 1, "...after one try (another mirror would not help)")
try:
    products.fetch_brdc(D(2026, 12, 5), offline=True, opener=m3)
    check(False, "offline=True with an empty cache is Offline")
except products.Offline:
    check(len(m3.requests) == 1, "offline=True with an empty cache is Offline, and does not even try")
check(products.fetch_brdc(D(2026, 12, 6), offline=True, opener=m3).from_cache, "offline=True is served from the cache")
m4 = Mirror()
m4.mode = "404"
try:
    products.fetch_brdc(D(2026, 12, 4), opener=m4)
    check(False, "a 404 is a ProductError")
except products.ProductError as e:
    check(not isinstance(e, products.Offline) and "404" in str(e), "a 404 is a ProductError that says so")
m4.mode = "html"
try:
    products.fetch_brdc(D(2026, 12, 3), opener=m4)
    check(False, "a web page instead of a gzip is refused")
except products.ProductError as e:
    check("not a gzip" in str(e) and not os.path.exists(os.path.join(products.cache_dir(), "BRDC00IGS_R_20263370000_01D_MN.rnx"))
          and not [p for p in os.listdir(products.cache_dir()) if p.endswith(".part")], "a web page instead of a gzip is refused and nothing is kept")

# precise: falls through the analyses, keeps the cache
m5 = Mirror()
m5.missing = {"GFZ0OPSRAP"}
orb, clk, label = products.fetch_precise(D(2026, 12, 6), opener=m5, today=D(2026, 12, 14))
check(label == "ESA rapid" and orb.path.endswith("ESA0OPSRAP_20263400000_01D_05M_ORB.SP3") and clk.path.endswith("_30S_CLK.CLK"),
      f"GFZ missing: the ESA rapid files are used ({label})")
check(sorted(os.path.basename(r.full_url)[:3] for r in m5.requests) == ["ESA", "ESA", "GFZ"], "tried GFZ first, then ESA's orbit and clock")
m5.requests.clear()
products.fetch_precise(D(2026, 12, 6), opener=m5, today=D(2026, 12, 14))
check([os.path.basename(r.full_url)[:3] for r in m5.requests] == ["GFZ"], "next time only the failing first choice is asked again, then the cache")
m6 = Mirror()
m6.mode = "404"
try:
    products.fetch_precise(D(2026, 12, 7), opener=m6, today=D(2026, 12, 14))
    check(False, "no analysis has it")
except products.ProductError as e:
    check("no precise orbit and clock" in str(e) and len(m6.requests) == 3, "none of the three analyses has it: one clear error")
try:
    products.fetch_precise(D(2026, 12, 14), opener=m6, today=D(2026, 12, 14))
    check(False, "today is too early")
except products.ProductError as e:
    check("not out yet" in str(e), "today is too early, and it says so")
m7 = Mirror()
m7.mode = "down"
try:
    products.fetch_precise(D(2026, 12, 8), opener=m7, today=D(2026, 12, 14))
    check(False, "network down")
except products.Offline:
    check(len(m7.requests) == 1, "network down: Offline after a single try")

# files chosen by hand
manual = os.path.join(work, "my_nav.rnx")
open(manual, "w").write(NAV_TEXT)
check(products.use_file(manual).path == manual and products.use_file(manual).source == "chosen by hand", "a plain file is used where it is")
gzf = os.path.join(work, "other.rnx.gz")
with open(gzf, "wb") as fh:
    fh.write(gzip.compress(NAV_TEXT.encode()))
u = products.use_file(gzf)
check(open(u.path).read() == NAV_TEXT and u.path != gzf and os.path.exists(gzf), "a .gz is unzipped into the cache, the original is left alone")
zf = os.path.join(work, "old.rnx.Z")
open(zf, "wb").write(b"\x1f\x9d\x90abc")
try:
    products.use_file(zf)
    check(False, ".Z is refused")
except products.ProductError as e:
    check("unzip" in str(e), ".Z (UNIX compress) is refused with a way out")
try:
    products.use_file(os.path.join(work, "nothing.rnx"))
    check(False, "a missing file is an error")
except products.ProductError:
    check(True, "a missing file is an error")

# ---- the real mirrors ----------------------------------------------------------------------------------------------------------------------
if os.environ.get("BIRUNI_NO_LIVE"):
    print("SKIP live check of the BKG / GFZ mirrors (BIRUNI_NO_LIVE is set)")
else:
    os.environ["BIRUNI_GNSS_CACHE"] = os.path.join(work, "live")
    try:
        d = D(2026, 12, 6)
        t = time.time()
        b = products.fetch_brdc(d)
        txt = open(b.path, "r", errors="replace").read(4000)
        check(os.path.getsize(b.path) > 500_000 and "N: GNSS NAV DATA" in txt.splitlines()[0] and txt.startswith("     3."),
              f"live: BKG BRDC for {d}: {os.path.getsize(b.path) / 1e6:.1f} MB RINEX 3 mixed navigation file in {time.time() - t:.1f} s")
        before = len(os.listdir(products.cache_dir()))
        again = products.fetch_brdc(d)
        check(again.from_cache and len(os.listdir(products.cache_dir())) == before, "live: the second call is the cache")
        t = time.time()
        orb, clk, label = products.fetch_precise(d)
        head = open(orb.path, "r", errors="replace").readline()
        chead = open(clk.path, "r", errors="replace").readline()
        check(head[:2] in ("#c", "#d") and "RINEX VERSION / TYPE" in chead and chead[20] == "C" and os.path.getsize(orb.path) > 100_000,
              f"live: {label} for {d}: SP3 {os.path.getsize(orb.path) / 1e6:.1f} MB + clock {os.path.getsize(clk.path) / 1e6:.1f} MB in {time.time() - t:.1f} s")
    except products.ProductError as e:
        check(False, "live fetch failed: " + str(e))

shutil.rmtree(work, ignore_errors=True)
check.done()
