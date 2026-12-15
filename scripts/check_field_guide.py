"""Checks the "Field Data Collection with Biruni GIS" book (Arabic master + English edition).

    python scripts/check_field_guide.py --lang ar|en [--part ID] [--parity] [--assemble]
                                        [--src PATH] [--pdf PATH] [--pages-dir DIR]

Full run (no --part) does all ten checks; --part runs checks 2-7 on one part (HTML only, no PDF).
--parity additionally compares the AR and EN sources (parts, h2, steps, figures, fix rows, image names,
honesty ids). --assemble runs T/assemble.py first. Run it with the system Python (fitz, PIL), not the
bundled one. Helpers come from check_linkteam_guide.py, which is left untouched.
"""
import argparse
import glob
import json
import os
import re
from collections import Counter
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_linkteam_guide import (  # noqa: E402  (old checker: helpers only)
    AR_JSON, UNITS, _check_image_file, _extract_part, _load_ar_values, _strip_tags,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE_DIR = os.path.join(ROOT, "docs", "guide")
BUILD_SCRIPT = os.path.join(GUIDE_DIR, "build_guide.py")
VERSION_PY = os.path.join(ROOT, "app", "plugins", "biruni", "version.py")
T = r"D:\Claude Code - Online\biruni\_scratch\field_book"
FACTS_DIR = os.path.join(T, "facts")
UNCAPTURED_MD = os.path.join(T, "UNCAPTURED.md")
DENY_TXT = os.path.join(T, "DENY.txt")
ASSEMBLE = os.path.join(T, "assemble.py")

PARTS = ["front", "value", "model", "quickstart", "drive", "team", "jobs", "tracking", "office", "analysis",
         "protect", "channels", "recipes", "tech", "cards", "checklists", "limits", "faq", "glossary"]

# Required components per part (every part also needs .part-head and an <h2>, or <!-- PENDING -->).
# who = table.who, fix = table.fix (>= 4 data rows), steps = ol.steps, concept = figure.concept with <svg>,
# scenario = .scenario box, sees = .sees box. Edit here when the outline changes.
COMPONENTS = {
    "front": ["who"], "value": ["who"], "model": ["who", "concept"],
    "quickstart": ["steps", "fix"], "drive": ["steps", "concept", "fix"], "team": ["steps", "fix"],
    "jobs": ["who", "steps", "fix"], "tracking": ["who", "steps", "fix"], "office": ["steps", "fix"],
    "analysis": ["steps"], "protect": ["steps", "fix"], "channels": ["who", "fix"],
    "recipes": ["who", "scenario"], "tech": ["who", "concept"], "cards": ["steps"],
    "checklists": ["steps"], "limits": ["who"], "faq": [], "glossary": ["who"],
}

# Honesty blocks (plan section 1): id -> parts that must carry <div class="honest" data-honest="id">.
HONEST = {
    "lock": ["value", "model", "tracking", "cards", "limits", "faq"],
    "erp": ["value", "model", "analysis", "faq"],
    "route": ["model", "analysis", "limits"],
    "size": ["drive", "limits"],
    "free": ["channels", "limits"],
    "pc": ["model", "drive", "limits"],
    "ios": ["cards", "tracking", "limits"],
    "resid": ["drive", "channels"],
    "consent": ["tracking"],
}

_DOCK = ["dock-top", "dock-folders", "dock-keys", "qr-mode", "surveyor-qr", "form", "dock-team", "dock-setup",
         "dock-safety", "dock-options"]
_DRIVE = ["drive-mode-note", "drive-off", "drive-confirm", "drive-on", "key-nudge", "key-password", "key-backed",
          "team-route-drive", "drive-status"]
# The job shots keep their names but show the redesigned screens (make_fieldbook_shots.py shoot_jobs): jobs-list = the jobs
# home, job-new = the new-job wizard (step 2), tpl-editor / tpl-node / tpl-questions = the template editor with the first
# item, a photo item and a question selected (the questions are no longer a separate dialog).
_JOBS = ["jobs-list", "job-new", "tpl-editor", "tpl-node", "tpl-questions", "job-progress", "job-progress-missing"]
_TRACK = ["track-dialog", "track-hours", "track-overrides", "team-table", "team-map"]
_REPORT = ["daily-report", "report-p1", "report-p2", "report-p3", "report-p4", "seal-verify", "archive-search",
           "drive-archive-box", "drive-archive-password"]
_PROTECT = ["recipients", "backup-pc", "emergency", "health", "owners", "someone-left", "backup-sync",
            "bundle-imported"]
_CHAN = ["modes", "org-relay", "org-deployed", "health-mailbox"]
_ANALYSIS = ["layer-table", "filter-today", "export-work", "density-map", "coverage-buffer"]
_PHONE = ["start", "name", "shoot", "states", "counts", "drive-unlinked", "drive-pick", "drive-idle", "drive-up",
          "drive-ro", "drive-full", "drive-auth", "drive-inapp", "job-pick", "job-tree", "job-item", "job-skip",
          "job-repeat", "job-finish-missing", "job-closed", "consent", "track-pill", "track-off",
          "consent-withdraw", "ios-gate", "ios-paste", "android-install", "eod", "unsent-amber", "unsent-red",
          "persist-warn", "quota-stop", "export-bfx", "relay-mode", "via", "hand-give", "hand-take", "pcoff",
          "incognito", "blocked", "shift-web", "shift-on", "shift-app", "drive-app", "drive-return"]
EXPECTED_SHOTS = ([f"fb-{n}" for n in _DOCK + _DRIVE + _JOBS + _TRACK + _REPORT + _PROTECT + _CHAN + _ANALYSIS]
                  + [f"fbp-{n}" for n in _PHONE])

PDF_PAGES = (130, 165)
PDF_MAX_BYTES = 30 * 1024 * 1024
EN_UNITS = (r"seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|megabytes?|kilobytes?|gigabytes?|"
            r"bytes?|metres?|meters?|kilometres?|kilometers?|km|characters?|photos?|pictures?|images?|positions?|"
            r"items?|questions?|choices?|devices?|phones?|copies|messages?|pages?|users?|staff|people|words?|"
            r"MB|KB|GB|MiB|GiB|ms|Hz|px|dpi|mm|cm")
NUM_UNIT_RE = re.compile(rf"(?<![A-Za-z0-9_.\-])(\d+(?:[.,]\d+)?)\s*(?:{UNITS}|(?:{EN_UNITS})(?![A-Za-z])|%)")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789.")


# --------------------------------------------------------------------------- loaders
def _read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read().replace("\r\n", "\n")


def _version():
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', _read(VERSION_PY), re.M)
    return m.group(1) if m else None


def _en_label_sets():
    """EN edition: a .ui label must be a key of ar.json (the English source strings)."""
    with open(AR_JSON, encoding="utf-8") as f:
        keys = list(json.load(f).keys())
    exact, patterns = set(), []
    for k in keys:
        norm = re.sub(r"\s+", " ", k).strip()
        exact.add(k)
        exact.add(norm)
        if "{" in norm and "}" in norm:
            parts = re.split(r"(\{[^}]+\})", norm)
            if len("".join(p for p in parts if not p.startswith("{"))) >= 4:   # skip bare "{0}"-style keys
                patterns.append(re.compile("^" + "".join(".+?" if p.startswith("{") and p.endswith("}") else re.escape(p)
                                                         for p in parts) + "$"))
    return exact, patterns


def _load_facts_numbers():
    nums = set()
    for path in sorted(glob.glob(os.path.join(FACTS_DIR, "*.md"))):
        for line in _read(path).split("\n"):
            line = line.strip()
            if "|" not in line or line.startswith("#") or line.lower().startswith("value "):
                continue
            first = line.split("|", 1)[0].translate(ARABIC_DIGITS)
            for m in re.finditer(r"\d+(?:[.,]\d+)?", first):
                nums.add(m.group(0).replace(",", ""))
    return nums


def _load_uncaptured():
    items = set()
    if os.path.exists(UNCAPTURED_MD):
        for line in _read(UNCAPTURED_MD).split("\n"):
            m = re.match(r"^\s*[-*]\s*`?([A-Za-z0-9-]+)`?\s*[:\-–—|]", line)
            if m:
                items.add(m.group(1))
    return items


def _load_deny():
    """DENY.txt: one entry per line; '#' comments; plain = case-insensitive, 'cs:' = case-sensitive, 're:' = regex."""
    rules = []
    if not os.path.exists(DENY_TXT):
        return rules
    for line in _read(DENY_TXT).split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("re:"):
            rules.append((line, re.compile(line[3:], re.I)))
            continue
        flags = 0 if line.startswith("cs:") else re.I
        word = line[3:] if line.startswith("cs:") else line
        rules.append((word, re.compile(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", flags)))
    return rules


# --------------------------------------------------------------------------- helpers
def _visible(chunk, drop_code=False):
    t = re.sub(r"<(style|script|svg)\b.*?</\1>", " ", chunk, flags=re.S | re.I)
    if drop_code:
        t = re.sub(r"<(code|kbd)\b.*?</\1>", " ", t, flags=re.S | re.I)
    return _strip_tags(t)


def _imgs(chunk):
    return re.findall(r'<img\b[^>]*\bsrc="([^"]+)"', chunk)


def _fix_rows(sub):
    n = 0
    for m in re.finditer(r'<table\b[^>]*class="[^"]*\bfix\b[^>]*>(.*?)</table>', sub, re.S):
        n += len([r for r in re.findall(r"<tr\b[^>]*>(.*?)</tr>", m.group(1), re.S) if "<th" not in r])
    return n


def _honest_ids(sub):
    ids = []
    for tag in re.findall(r"<[a-zA-Z]+\b[^>]*\bdata-honest=[^>]*>", sub):
        m = re.search(r'data-honest="([^"]+)"', tag)
        cls = re.search(r'class="([^"]*)"', tag)
        if m and cls and "honest" in cls.group(1).split():
            ids.append(m.group(1))
    return ids


def _all_part_ids(src):
    return re.findall(r'<section\b[^>]*\bdata-part="([^"]+)"', src)


# --------------------------------------------------------------------------- per-part checks (2-7)
def check_content(lang, src, built, pid, ctx_ids, errors):
    ctx = pid or "full"
    chunk = _extract_part(src, pid) if pid else src
    if chunk is None:
        errors.append(f"[{ctx}] section data-part='{pid}' not found")
        return
    uncaptured, facts, deny = ctx_ids["uncaptured"], ctx_ids["facts"], ctx_ids["deny"]
    img_dir = os.path.join(GUIDE_DIR, "images", "fieldbook", lang)

    # 2. images
    used = set()
    for rel in _imgs(chunk):
        full = os.path.normpath(os.path.join(GUIDE_DIR, rel))
        _check_image_file(full, errors, ctx)
        low = rel.replace("\\", "/").lower()
        other = "en" if lang == "ar" else "ar"
        if f"images/fieldbook/{other}/" in low:
            errors.append(f"[{ctx}] image from the other language folder: {rel}")
        if lang == "en" and "images/linkteam/" in low:
            errors.append(f"[{ctx}] EN edition must not use images/linkteam (Arabic-only shots): {rel}")
        if os.path.normcase(os.path.dirname(full)) == os.path.normcase(img_dir):
            used.add(os.path.basename(full))
    if not pid:
        all_png = {f for f in os.listdir(img_dir) if f.lower().endswith(".png")} if os.path.isdir(img_dir) else set()
        if all_png - used:
            errors.append(f"[full] PNGs in images/fieldbook/{lang} not used: {sorted(all_png - used)[:20]}")
        miss = [s for s in EXPECTED_SHOTS if s not in uncaptured and f"{s}.png" not in all_png]
        if miss:
            errors.append(f"[full] {len(miss)} expected shots missing and not in UNCAPTURED.md: {miss[:8]}...")

    # 3. .ui labels
    if lang == "ar":
        exact, patterns, _k12 = _load_ar_values()
        # the old loader keeps bare "{0}"-style values, whose pattern matches any text: drop them
        patterns = [q for q in patterns if len(q.pattern.replace(".+?", "")) >= 6]
    else:
        exact, patterns = _en_label_sets()
    for m in re.finditer(r'<span\s+class="ui"[^>]*>(.*?)</span>', chunk, re.S):
        txt = re.sub(r"\s+", " ", _strip_tags(m.group(1))).strip()
        if txt in exact or txt.replace("&", "") in exact or any(p.match(txt) for p in patterns):
            continue
        errors.append(f"[{ctx}] .ui label not in ar.json {'values' if lang == 'ar' else 'keys'}: {txt!r}")

    # 4. structure and honesty blocks
    for p in ([pid] if pid else PARTS):
        sub = _extract_part(src, p)
        if sub is None:
            errors.append(f"[{p}] missing <section data-part='{p}'>")
            continue
        pending = "<!-- PENDING -->" in sub
        if not re.search(r'class="[^"]*\bpart-head\b', sub):
            errors.append(f"[{p}] missing .part-head")
        if not re.search(r"<h2\b", sub) and not pending:
            errors.append(f"[{p}] missing <h2> (or <!-- PENDING -->)")
        for comp in COMPONENTS.get(p, []):
            if pending:
                break
            if comp == "who" and not re.search(r'<table\b[^>]*class="[^"]*\bwho\b', sub):
                errors.append(f"[{p}] missing table.who")
            elif comp == "concept" and not re.search(r'<figure\b[^>]*class="[^"]*\bconcept\b[^>]*>.*?<svg\b', sub, re.S):
                errors.append(f"[{p}] missing figure.concept with <svg>")
            elif comp == "sees" and not re.search(r'class="[^"]*\bsees\b', sub):
                errors.append(f"[{p}] missing .sees box")
            elif comp == "scenario" and not re.search(r'class="[^"]*\bscenario\b', sub):
                errors.append(f"[{p}] missing .scenario box")
            elif comp == "steps" and not re.search(r'<ol\b[^>]*class="[^"]*\bsteps\b', sub):
                errors.append(f"[{p}] missing ol.steps")
            elif comp == "fix":
                n = _fix_rows(sub)
                if n < 4:
                    errors.append(f"[{p}] table.fix has {n} data rows (need >= 4)")
        have = set(_honest_ids(sub))
        for hid, parts in HONEST.items():
            if p in parts and hid not in have and not pending:
                errors.append(f"[{p}] missing honesty block data-honest='{hid}'")
        for hid in have - set(HONEST):
            errors.append(f"[{p}] unknown data-honest id '{hid}'")

    # 5. forbidden text
    vis = _visible(chunk)
    attrs = " ".join(re.findall(r'\b(?:alt|title|aria-label)="([^"]*)"', chunk))
    scan = vis + " " + attrs
    base_rules = [
        (re.compile(r"qgis", re.I), "qgis"), (re.compile(r"\bECW\b"), "ECW"), (re.compile(r"\bAI\b"), "AI"),
        (re.compile(r"artificial intelligence", re.I), "artificial intelligence"),
        (re.compile("ذكاء اصطناعي"), "ذكاء اصطناعي"), (re.compile("المساعد الذكي"), "المساعد الذكي"),
        (re.compile(r"C:\\Users", re.I), r"C:\Users"),
    ]
    seen = set()
    for rx, label in base_rules + [(rx, name) for name, rx in deny]:
        m = rx.search(scan)
        if m and m.group(0).lower() not in seen:
            seen.add(m.group(0).lower())
            errors.append(f"[{ctx}] forbidden text ({label}): {m.group(0)!r}")
    for m in re.finditer(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", scan):
        if not m.group(0).lower().endswith("@example.com"):
            errors.append(f"[{ctx}] e-mail outside example.com: {m.group(0)!r}")
    if lang == "en":
        stripped = re.sub(r'<span\b[^>]*\blang="ar"[^>]*>.*?</span>', " ", chunk, flags=re.S)
        stripped = re.sub(r"<!--.*?-->", " ", _visible(stripped), flags=re.S)
        m = re.search(r"[\u0600-\u06FF\u0750-\u077F]+", stripped)
        if m:
            errors.append(f"[{ctx}] Arabic text outside <span lang=\"ar\"> in the EN edition: {m.group(0)!r}")

    # 6. numbers with units must be in facts
    for m in NUM_UNIT_RE.finditer(_visible(chunk, drop_code=True).translate(ARABIC_DIGITS)):
        num = m.group(1).replace(",", "")
        if num not in facts:
            errors.append(f"[{ctx}] number with unit not in facts/*.md: {m.group(0)!r}")

    # SVG rules
    bchunk = _extract_part(built, pid) if pid else built
    for sm in re.finditer(r"<svg\b.*?</svg>", bchunk or "", re.S):
        svg = sm.group(0)
        if "<bdi" in svg.lower():
            errors.append(f"[{ctx}] <bdi inside <svg> in built HTML")
        if lang == "ar" and re.search(r"و[A-Za-z]", _strip_tags(svg)):
            errors.append(f"[{ctx}] 'و' directly before Latin letter in SVG")
        if lang == "en" and "<text" in svg and 'direction="ltr"' not in svg.split(">", 1)[0]:
            errors.append(f"[{ctx}] EN <svg> with text lacks direction=\"ltr\"")


# --------------------------------------------------------------------------- 1, 7: build and book-wide
def check_build(lang, src_path, pdf_path, html_only, errors):
    cmd = [sys.executable, BUILD_SCRIPT, "--src", src_path, "--pdf", pdf_path]
    cmd.append("--html-only" if html_only else "--outline")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        errors.append(f"[build] build_guide.py failed: {(res.stderr or res.stdout)[-300:]}")


def check_book_wide(lang, src, errors):
    m = re.search(r"<html\b[^>]*>", src)
    want = 'lang="ar"' if lang == "ar" else 'lang="en"'
    wdir = 'dir="rtl"' if lang == "ar" else 'dir="ltr"'
    if not m or want not in m.group(0) or wdir not in m.group(0):
        errors.append(f"[build] <html> tag must carry {want} {wdir}")
    if "<body>" not in src:
        errors.append("[build] <body> must be written without attributes")
    if "{{" in re.sub(r"<(style|script)\b.*?</\1>", "", src, flags=re.S):
        errors.append("[version] unresolved {{...}} placeholder in the source (run assemble.py)")
    ver = _version()
    chip = re.search(r'<span\s+class="ver"[^>]*>(.*?)</span>', src, re.S)
    if not chip:
        errors.append("[version] no <span class=\"ver\"> chip on the cover")
    else:
        found = re.findall(r"\d+\.\d+\.\d+", _strip_tags(chip.group(1)))
        if found != [ver]:
            errors.append(f"[version] cover chip {found} != version.py VERSION {ver!r}")
    ids = _all_part_ids(src)
    if ids != [p for p in PARTS if p in ids]:
        errors.append(f"[order] parts out of order: {ids}")
    for p in PARTS:
        if p not in ids:
            errors.append(f"[order] part missing from the book: {p}")


# --------------------------------------------------------------------------- 8: PDF
def _norm(text):
    """Compare PDF-extracted text with the source: PDF extraction splits lam-alef/hamza forms, so drop those."""
    return re.sub(r"[\s\u0621-\u0626\u0627\u0622\u0623\u0625\u0671\u064b-\u065f\u0640]+", "", text)


def check_pdf(src, pdf_path, pages_dir, errors):
    import warnings
    warnings.simplefilter("ignore")
    import fitz
    from PIL import Image, ImageStat

    if not os.path.exists(pdf_path):
        errors.append(f"[pdf] missing {pdf_path}")
        return
    size = os.path.getsize(pdf_path)
    if size >= PDF_MAX_BYTES:
        errors.append(f"[pdf] size {size / 1048576:.1f} MB >= 30 MB")
    doc = fitz.open(pdf_path)
    n = len(doc)
    if not (PDF_PAGES[0] <= n <= PDF_PAGES[1]):
        errors.append(f"[pdf] page count {n} outside {PDF_PAGES[0]}-{PDF_PAGES[1]}")
    fonts = set()
    for i, page in enumerate(doc):
        r = page.rect
        if abs(r.width - 595.28) > 4 or abs(r.height - 841.89) > 4:
            errors.append(f"[pdf] page {i + 1} not A4: {r.width:.1f}x{r.height:.1f}")
            break
        fonts.update(f[3] for f in page.get_fonts())
    if not any("Cairo" in f for f in fonts):
        errors.append(f"[pdf] Cairo font not embedded; found {sorted(fonts)}")
    if any("Times" in f or "Arial" in f for f in fonts):
        errors.append(f"[pdf] forbidden fallback font: {sorted(fonts)}")
    foot = " ".join(b[4] for b in doc[0].get_text("blocks") if b[1] > 780)
    if re.fullmatch(r"\s*\d+\s*", foot):
        errors.append("[pdf] cover page carries a page number")

    os.makedirs(pages_dir, exist_ok=True)
    targets = {"cover": 0, "last": n - 1}
    for pid in PARTS:
        sub = _extract_part(src, pid)
        h = re.search(r'<h1\b[^>]*>(.*?)</h1>', sub or "", re.S)
        if not h:
            continue
        title = _norm(_strip_tags(h.group(1)))[:16]
        for i, page in enumerate(doc):
            top = "".join(b[4] for b in page.get_text("blocks") if b[1] < 250)
            top = _norm(top)
            # PDF extraction can swap Arabic letter pairs (e.g. "اكرث" for "اكثر"), so also accept the title's
            # letters as a multiset inside the top of the page
            if title and (title in top or title[::-1] in top or not (Counter(title) - Counter(top))):
                targets.setdefault(pid, i)
                break
        else:
            errors.append(f"[pdf] first page of part '{pid}' not found (heading {title!r})")
    for label, pno in targets.items():
        out = os.path.join(pages_dir, f"{label}_p{pno + 1}.png")
        doc[pno].get_pixmap(dpi=80).save(out)
        if sum(ImageStat.Stat(Image.open(out).convert("RGB")).stddev) < 1.0:
            errors.append(f"[pdf] rendered page {pno + 1} ({label}) looks blank")
    doc.close()


# --------------------------------------------------------------------------- 9: parity
def _signature(sub):
    return {
        "h2": len(re.findall(r"<h2\b", sub)),
        "steps": len(re.findall(r"<li\b", " ".join(re.findall(r'<ol\b[^>]*class="[^"]*\bsteps\b[^>]*>.*?</ol>', sub, re.S)))),
        "figures": len(re.findall(r"<figure\b", sub)),
        "fix_rows": _fix_rows(sub),
        "images": sorted(os.path.basename(i) for i in _imgs(sub) if "images/fieldbook/" in i.replace("\\", "/")),
        "honest": sorted(_honest_ids(sub)),
    }


def check_parity(pid, src_ar, src_en, errors):
    if pid:
        ids = [pid]
    else:
        ids = _all_part_ids(src_ar)
        if ids != _all_part_ids(src_en):
            errors.append(f"[parity] part lists differ: AR {ids} vs EN {_all_part_ids(src_en)}")
    for p in ids:
        a, e = _extract_part(src_ar, p), _extract_part(src_en, p)
        if a is None or e is None:
            errors.append(f"[parity] part '{p}' missing in {'AR' if a is None else 'EN'}")
            continue
        sa, se = _signature(a), _signature(e)
        for k in sa:
            if sa[k] != se[k]:
                errors.append(f"[parity] {p}: {k} differs: AR {sa[k] if k != 'images' else len(sa[k])} vs "
                              f"EN {se[k] if k != 'images' else len(se[k])}"
                              + (f" (only AR: {sorted(set(sa[k]) - set(se[k]))[:4]}; only EN: {sorted(set(se[k]) - set(sa[k]))[:4]})"
                                 if k == "images" else ""))


# --------------------------------------------------------------------------- 10: regression
def check_regression(errors):
    for src in ("guide-ar.src.html", "link-team-guide-ar.src.html"):
        res = subprocess.run([sys.executable, BUILD_SCRIPT, "--src", src, "--html-only"], capture_output=True, text=True)
        if res.returncode != 0:
            errors.append(f"[regression] rebuild of {src} failed: {res.stderr[-200:]}")
    diff = subprocess.run(["git", "-C", ROOT, "diff", "--stat", "HEAD", "--", "docs/guide/guide-ar.html",
                           "docs/guide/link-team-guide-ar.html"], capture_output=True, text=True)
    if diff.stdout.strip():
        errors.append("[regression] an old guide rebuilt differently from HEAD:\n" + diff.stdout.strip())


# --------------------------------------------------------------------------- main
def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Check the Field Data Collection book.")
    ap.add_argument("--lang", required=True, choices=["ar", "en"])
    ap.add_argument("--part", help="check only this part id (checks 2-7, HTML only)")
    ap.add_argument("--parity", action="store_true", help="also compare AR and EN structure")
    ap.add_argument("--assemble", action="store_true", help="run assemble.py first")
    ap.add_argument("--src", help="source html (default docs/guide/field-data-guide-<lang>.src.html)")
    ap.add_argument("--pdf", help="pdf path (default docs/guide/Biruni-Field-Data-Guide-<lang>.pdf)")
    ap.add_argument("--other-src", help="the other language's source for --parity (default: its docs/guide path)")
    ap.add_argument("--pages-dir", help=r"default T\pages\<lang>")
    args = ap.parse_args()
    lang = args.lang
    errors = []

    if args.assemble:
        r = subprocess.run([sys.executable, ASSEMBLE, "--lang", lang], capture_output=True, text=True)
        if r.returncode != 0:
            errors.append(f"[assemble] failed: {r.stderr[-300:]}")
    src_path = os.path.abspath(args.src) if args.src else os.path.join(GUIDE_DIR, f"field-data-guide-{lang}.src.html")
    pdf_path = os.path.abspath(args.pdf) if args.pdf else os.path.join(GUIDE_DIR, f"Biruni-Field-Data-Guide-{lang}.pdf")
    pages_dir = args.pages_dir or os.path.join(T, "pages", lang)
    out_html = src_path[:-9] + ".html" if src_path.endswith(".src.html") else os.path.splitext(src_path)[0] + ".html"

    if not os.path.exists(src_path):
        print(f"FAIL: [build] missing {src_path} (run assemble.py --lang {lang})")
        raise SystemExit(1)

    check_build(lang, src_path, pdf_path, html_only=bool(args.part), errors=errors)
    src = _read(src_path)
    built = _read(out_html) if os.path.exists(out_html) else ""
    ctx = {"uncaptured": _load_uncaptured(), "facts": _load_facts_numbers(), "deny": _load_deny()}
    if not ctx["facts"]:
        errors.append(f"[facts] no numbers found in {FACTS_DIR}\\*.md")
    if not ctx["deny"]:
        errors.append(f"[deny] no entries in {DENY_TXT}")

    if not args.part:
        check_book_wide(lang, src, errors)
    check_content(lang, src, built, args.part, ctx, errors)

    if args.parity:
        other = args.other_src or os.path.join(GUIDE_DIR, "field-data-guide-%s.src.html" % ("en" if lang == "ar" else "ar"))
        mine = src
        ar_src, en_src = (mine, _read(other) if os.path.exists(other) else "") if lang == "ar" else \
            (_read(other) if os.path.exists(other) else "", mine)
        if not ar_src or not en_src:
            errors.append("[parity] one of the two sources is missing")
        else:
            check_parity(args.part, ar_src, en_src, errors)

    if not args.part:
        check_pdf(src, pdf_path, pages_dir, errors)
        check_regression(errors)

    if errors:
        for e in errors[:80]:
            print("FAIL:", e)
        if len(errors) > 80:
            print(f"... and {len(errors) - 80} more")
        print(f"{len(errors)} problem(s) [{lang}{' ' + args.part if args.part else ''}]")
        raise SystemExit(1)
    print(f"PASS ({lang} {args.part or 'full'}{' +parity' if args.parity else ''})")


if __name__ == "__main__":
    main()
