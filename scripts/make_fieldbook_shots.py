"""Capture desktop and phone screenshots for the "Field Data Collection with Biruni GIS" book (AR + EN).

Run with the engine's Python:
    engine\\bin\\python-qgis.bat scripts\\make_fieldbook_shots.py --lang ar|en [--only probe|tracking|jobs|all] [--group desktop|phone|both]

Output: docs\\guide\\images\\fieldbook\\<lang>\\<name>.png and <scratch>\\SHOTS-<lang>.json.
Demo data: <scratch>\\demo\\demo_data.py (one fictional distributor, example.com e-mails only).
Logs: <scratch>\\missing_ui.txt (odd or untranslated UI text), <scratch>\\UNCAPTURED.md (shots not made),
<scratch>\\ISSUES.md (plugin faults).  Nothing here touches the network (dead ports, local-only web profile).
"""
import argparse
import getpass
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_DIR = os.path.join(ROOT, "app", "plugins", "biruni")
SCRATCH = r"D:\Claude Code - Online\biruni\_scratch\field_book"
DEMO_DIR = os.path.join(SCRATCH, "demo")
IMG_ROOT = os.path.join(ROOT, "docs", "guide", "images", "fieldbook")
MISSING_UI = os.path.join(SCRATCH, "missing_ui.txt")
UNCAPTURED = os.path.join(SCRATCH, "UNCAPTURED.md")
ISSUES = os.path.join(SCRATCH, "ISSUES.md")
AR_JSON = os.path.join(PLUGIN_DIR, "i18n", "ar.json")
GROUPS = ("probe", "tracking", "jobs", "dock", "drive", "reports", "protect", "channels", "analysis", "app")

sys.path.insert(0, DEMO_DIR)
os.makedirs(SCRATCH, exist_ok=True)


def out_dir(lang):
    d = os.path.join(IMG_ROOT, lang)
    os.makedirs(d, exist_ok=True)
    return d


def shots_json(lang):
    return os.path.join(SCRATCH, f"SHOTS-{lang}.json")


def free_port():
    for _ in range(50):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
        try:
            with socket.socket() as a:
                a.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
    raise RuntimeError("no free port")


def update_shots(lang, new_entries):
    path = shots_json(lang)
    data = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
    data.update(new_entries)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)


def _append_unique(path, lines, header=None):
    if not lines:
        return
    existing = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            existing = {ln.rstrip("\n") for ln in f}
    elif header:
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(header + "\n")
    added = [ln for ln in lines if ln not in existing]
    if added:
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            for ln in added:
                f.write(ln + "\n")


def log_missing(lang, lines):
    _append_unique(MISSING_UI, [f"[{lang}] {ln}" for ln in lines])


def log_uncaptured(lang, name, reason):
    reason = " ".join(str(reason).split())[:300]
    _append_unique(UNCAPTURED, [f"- [{lang}] {name}: {reason}"], header="# Shots not captured\n")


def log_issue(lang, where, text):
    text = " ".join(str(text).split())[:600]
    _append_unique(ISSUES, [f"- [{lang}] {where}: {text}"], header="# Plugin or harness issues\n")


class Refused(Exception):
    """A grab was refused (forbidden text, or a flat image)."""


def text_problems(lang, texts, ar_keys=None, allow=()):
    """(refusals, missing-ui lines) for the visible texts of one shot."""
    from demo_data import forbidden_reason

    user = getpass.getuser()
    refuse, odd = [], []
    latin_words = re.compile(r"[A-Za-z]{2,}(?:\s+[A-Za-z]{2,})+")
    arabic = re.compile(r"[\u0600-\u06FF]")
    for t in texts:
        why = forbidden_reason(t, user)
        if why:
            refuse.append(f"{why}: {t[:60]!r}")
            continue
        if "[WinError" in t:
            continue
        if lang == "en":
            if arabic.search(t):
                odd.append(f"ARABIC IN EN: {t[:80]}")
        else:
            if ar_keys is not None and t in ar_keys and len(t) >= 4 and t not in allow:
                odd.append(f"UNTRANSLATED: {t[:80]}")
            elif latin_words.search(t) and not any(p in t for p in allow) and "://" not in t and "\\" not in t:
                if not re.match(r"^[A-Z0-9]{4}(-[A-Z0-9]{4})+$", t):
                    odd.append(f"LATIN IN AR: {t[:80]}")
    return refuse, odd


PRODUCT_ALLOW = {"Biruni GIS", "Google Drive", "Cloudflare", "Cloudflare Workers", "Google Chrome", "Safari", "Android",
                 "iOS", "iPhone", "Windows", "Excel", "GeoPackage", "QR", "GPS", "GPX", "USB", "Wi-Fi", "HTTPS", "WebRTC",
                 "JSON", "PDF", "CSV", "HTML", "My Drive", "Home Screen", "ntfy", "MQTT", "Biruni", "Chrome", "4G",
                 "Wi-Fi", "Total", "Today"}


def image_ok(path):
    """The PNG exists, is over 3 KB and is not one flat colour."""
    if not os.path.isfile(path) or os.path.getsize(path) < 3000:
        return False
    try:
        from qgis.PyQt.QtGui import QImage
        img = QImage(path)
        if img.isNull():
            return False
        seen = set()
        step_x, step_y = max(1, img.width() // 40), max(1, img.height() // 40)
        for y in range(0, img.height(), step_y):
            for x in range(0, img.width(), step_x):
                seen.add(img.pixel(x, y))
                if len(seen) > 4:
                    return True
        return False
    except Exception:  # noqa: BLE001
        return True


# ---------------------------------------------------------------------------
# Desktop worker (QgsApplication)
# ---------------------------------------------------------------------------
def _run_desktop(lang, only, platform):
    os.environ["QT_QPA_PLATFORM"] = platform
    os.environ["QT_QPA_FONTDIR"] = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    settings_dir = tempfile.mkdtemp(prefix="biruni_qgs_")
    os.environ["QGIS_CUSTOM_CONFIG_PATH"] = settings_dir
    os.environ["QT_SCALE_FACTOR"] = "2"

    # No network: every outward route points at a dead local port, before any plugin module is imported
    dead_port = free_port()
    os.environ["BIRUNI_BRIDGE_RELAYS"] = f"ws://127.0.0.1:{dead_port}"
    os.environ["BIRUNI_BRIDGE_MQTT"] = f"ws://127.0.0.1:{dead_port}"
    os.environ["BIRUNI_BRIDGE_NTFY"] = f"https://127.0.0.1:{dead_port}/"
    os.environ["BIRUNI_BRIDGE_OWN"] = f"wss://127.0.0.1:{dead_port}/"
    os.environ["BIRUNI_CF_API"] = f"http://127.0.0.1:{dead_port}/"

    sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
    sys.path.insert(0, os.path.join(ROOT, "app", "python"))

    from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
                           QgsGeometry, QgsMapRendererSequentialJob, QgsMapSettings, QgsPointXY, QgsProject,
                           QgsRectangle, QgsSettings, QgsVectorLayer)
    app = QgsApplication([], True)
    app.initQgis()

    from biruni import i18n, theme
    i18n.init("ar" if lang == "ar" else "en_US")

    from qgis.PyQt.QtCore import QPoint, QRect, QSize, QTranslator, Qt
    from qgis.PyQt.QtGui import QColor, QFont, QPixmap
    from qgis.PyQt.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QGroupBox, QInputDialog, QLabel,
                                     QLineEdit, QListWidget, QMainWindow, QMenu, QMessageBox, QPushButton,
                                     QRadioButton, QTabWidget, QTableWidget, QTreeWidget)
    from qgis.gui import QgsMapCanvas, QgsMessageBar

    if lang == "ar":
        _qt_tr = QTranslator(app)
        if _qt_tr.load("qtbase_ar", os.path.join(ROOT, "engine", "apps", "Qt6", "translations")):
            app.installTranslator(_qt_tr)

    tokens = theme.TOKENS["light"]
    app.setPalette(theme.build_palette(tokens))
    app.setStyleSheet(theme.app_qss(tokens))
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if lang == "ar" else Qt.LayoutDirection.LeftToRight)
    app.setFont(QFont("Segoe UI", 9))
    for _fam in ("Segoe UI Symbol", "Segoe UI Emoji", "Arial Unicode MS"):   # the link-quality bars need a symbol font
        QFont.insertSubstitution("Segoe UI", _fam)
    QgsSettings().setValue("locale/overrideFlag", False)

    from demo_data import DEMO, new_secret, synthetic_photo_jpeg
    D = DEMO[lang]
    OUT = out_dir(lang)
    work = tempfile.mkdtemp(prefix="fb_book_")

    grab_queue = []
    captured = {}
    ar_keys = None
    if lang == "ar":
        with open(AR_JSON, encoding="utf-8") as f:
            ar_keys = set(json.load(f).keys())

    # ---- modal patches: a dialog.exec() inside the plugin grabs the next queued name and returns --------------
    modal_opts = {}

    def _next_modal_grab(widget, default_width=None):
        if not grab_queue:
            return
        name, part, w, temp_paths = grab_queue.pop(0)
        if modal_opts.get("min_h"):
            widget.setMinimumHeight(modal_opts.pop("min_h"))
        try:
            if isinstance(widget, QMessageBox) and (w or 0) > 440:
                save_grab(msgbox_replica(widget, w), name, part, width=w)
            else:
                save_grab(widget, name, part, width=w or default_width)
        except Refused as e:
            log_uncaptured(lang, name, e)

    def msgbox_replica(box, width):
        """The offscreen QMessageBox caps its own width; rebuild the same box (icon, text, buttons) at a book width."""
        from qgis.PyQt.QtWidgets import QHBoxLayout, QVBoxLayout
        dlg = QDialog()
        dlg.setWindowTitle(box.windowTitle())
        outer = QVBoxLayout(dlg)
        row = QHBoxLayout()
        ic = QLabel()
        ic.setPixmap(box.iconPixmap())
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        txt = QLabel(box.text())
        txt.setWordWrap(True)
        txt.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        row.addWidget(ic)
        row.addWidget(txt, 1)
        outer.addLayout(row)
        brow = QHBoxLayout()
        brow.addStretch(1)
        for b in box.buttons():
            nb = QPushButton(b.text())
            brow.addWidget(nb)
        outer.addLayout(brow)
        return dlg

    def _patch_modals():
        def _msg_exec(self):
            _next_modal_grab(self, 440)
            return QDialog.DialogCode.Rejected

        def _dlg_exec(self):
            _next_modal_grab(self, 560)
            return QDialog.DialogCode.Rejected

        def _menu_exec(self, *_a, **_kw):
            _next_modal_grab(self, None)
            return None

        QMessageBox.exec = _msg_exec
        QDialog.exec = _dlg_exec
        QMenu.exec = _menu_exec
        QInputDialog.getText = classmethod(lambda cls, *_a, **_kw: ("", False))
        QInputDialog.getItem = classmethod(lambda cls, *_a, **_kw: ("", False))
        QFileDialog.getOpenFileName = classmethod(lambda cls, *_a, **_kw: ("", ""))
        QFileDialog.getSaveFileName = classmethod(lambda cls, *_a, **_kw: ("", ""))
        QFileDialog.getExistingDirectory = classmethod(lambda cls, *_a, **_kw: "")

    _patch_modals()

    from biruni.field_photos import drive
    drive.suggest_roots = lambda: [D["paths"]["drive"]]

    class Bar:
        def createMessage(self, *_a, **_kw):
            return None

        def pushWidget(self, *_a, **_kw):
            pass

        def pushWarning(self, *_a):
            pass

        def pushMessage(self, *_a, **_kw):
            pass

        def pushSuccess(self, *_a, **_kw):
            pass

        def pushInfo(self, *_a, **_kw):
            pass

    class Iface:
        def __init__(self):
            self.mw = QMainWindow()
            self.canvas = QgsMapCanvas(self.mw)
            self.mw.setCentralWidget(self.canvas)

        def mainWindow(self):
            return self.mw

        def mapCanvas(self):
            return self.canvas

        def messageBar(self):
            return Bar()

        def setActiveLayer(self, _l):
            pass

        def activeLayer(self):
            return None

    class ThemeStub:
        def tokens(self):
            return dict(tokens)

    class ActivityStub:
        def __init__(self):
            self.logged = []

        def log(self, *a):
            self.logged.append(a)

    class PluginStub:
        def __init__(self):
            self.iface = Iface()
            self.theme = ThemeStub()
            self.activity = ActivityStub()
            self.toolbox = None
            self.runner = None

    # ---- text scrubbing, collection and the guarded grab ---------------------------------------------------
    real_dirs = [work, settings_dir]
    scrub_pairs = []   # (real path, shown path) checked before the general project-path rule

    def _scrub(txt):
        # the fake Drive roots of the Drive and archive groups (they live outside `work` and outlast their group)
        txt = re.sub(r"[A-Za-z]:\\[^\s\"']*?\\fb_gd[a-z]?_[A-Za-z0-9_]+(?:\\My Drive)?", lambda _m: D["paths"]["drive"], txt, flags=re.I)
        for real, shown in scrub_pairs:
            txt = re.sub(re.escape(real), lambda _m, sh=shown: sh, txt, flags=re.I)
        for rd in real_dirs:
            if rd:
                txt = re.sub(re.escape(rd), lambda _m: D["paths"]["project"], txt, flags=re.I)
        return txt

    def sanitize_widget(w):
        for lbl in w.findChildren(QLabel):
            lbl.setText(_scrub(lbl.text()))
        for le in w.findChildren(QLineEdit):
            le.setText(_scrub(le.text()))
        for lw in w.findChildren(QListWidget):
            for i in range(lw.count()):
                it = lw.item(i)
                it.setText(_scrub(it.text()))
        for tw in w.findChildren(QTreeWidget):
            def _walk(it, tw=tw):
                for c in range(tw.columnCount()):
                    it.setText(c, _scrub(it.text(c)))
                for j in range(it.childCount()):
                    _walk(it.child(j))
            for i in range(tw.topLevelItemCount()):
                _walk(tw.topLevelItem(i))

    def collect_texts(w):
        texts = []

        def add(t):
            t = (t or "").strip()
            if t:
                texts.append(t)

        for cls in (QLabel, QLineEdit):
            for ch in w.findChildren(cls):
                add(ch.text())
                if cls is QLineEdit:
                    add(ch.placeholderText())
        for cls in (QPushButton, QCheckBox, QRadioButton):
            for ch in w.findChildren(cls):
                add(ch.text())
        for ch in w.findChildren(QGroupBox):
            add(ch.title())
        for tb_ in w.findChildren(QTabWidget):   # the dock's tab titles (Photos / Team / Setup / Safety)
            for i_ in range(tb_.count()):
                add(tb_.tabText(i_))
        for ch in w.findChildren(QComboBox):
            add(ch.currentText())
        for lw in w.findChildren(QListWidget):
            for i in range(lw.count()):
                add(lw.item(i).text())
        for tw in w.findChildren(QTreeWidget):
            hdr = tw.headerItem()
            if hdr is not None:
                for c in range(tw.columnCount()):
                    add(hdr.text(c))

            def walk(it, tw=tw):
                for c in range(tw.columnCount()):
                    add(it.text(c))
                for j in range(it.childCount()):
                    walk(it.child(j))
            for i in range(tw.topLevelItemCount()):
                walk(tw.topLevelItem(i))
        for tb in w.findChildren(QTableWidget):
            for c in range(tb.columnCount()):
                hi = tb.horizontalHeaderItem(c)
                if hi is not None:
                    add(hi.text())
            for r in range(tb.rowCount()):
                for c in range(tb.columnCount()):
                    it = tb.item(r, c)
                    if it is not None:
                        add(it.text())
                    cw = tb.cellWidget(r, c)
                    if isinstance(cw, QComboBox):
                        add(cw.currentText())
        return texts

    def finish_grab(pm, name, part, texts):
        refuse, odd = text_problems(lang, texts, ar_keys, PRODUCT_ALLOW)
        for ln in odd:
            print(ln, flush=True)
        log_missing(lang, [f"{name}: {ln}" for ln in odd])
        if refuse:
            raise Refused("; ".join(refuse))
        out_path = os.path.join(OUT, f"{name}.png")
        pm.save(out_path)
        if not image_ok(out_path):
            os.remove(out_path)
            raise Refused("image is flat or under 3 KB")
        sz = os.path.getsize(out_path)
        print(f"SHOT desktop {part} {name}.png {sz}B", flush=True)
        captured[name] = {"part": part, "size": sz, "kind": "desktop", "lang": lang}

    def save_grab(widget, name, part, width=420, rect=None, extra_texts_from=None):
        sanitize_widget(widget)
        widget.ensurePolished()
        if isinstance(widget, (QDialog, QMessageBox)):
            widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            widget.show()
            if width and not isinstance(widget, QMessageBox):
                widget.setFixedWidth(width)
            widget.adjustSize()
            if widget.hasHeightForWidth():   # wrapped text needs its full height
                widget.resize(width, max(widget.height(), widget.heightForWidth(width)))
        elif width and not isinstance(widget, QMainWindow):
            widget.setFixedWidth(width)
            widget.adjustSize()
            if widget.hasHeightForWidth():   # wrapped text needs its full height
                widget.resize(width, max(widget.height(), widget.heightForWidth(width)))
        app.processEvents()
        texts = collect_texts(extra_texts_from or widget)
        pm = widget.grab(rect) if rect is not None else widget.grab()
        if width and not isinstance(widget, (QDialog, QMessageBox, QMainWindow)):   # the next shot may hold this one's card
            widget.setMinimumWidth(0)
            widget.setMaximumWidth(16777215)
        if isinstance(widget, (QDialog, QMessageBox)):
            from qgis.PyQt.QtWidgets import QWidget as _QW
            _QW.hide(widget)
        finish_grab(pm, name, part, texts)

    def message_bar_shot(text, level, name, part, width=640):
        """The answer to a dock button is now shown by the message bar above the map: build the real QgsMessageBar
        with the dock's own text and grab it."""
        from qgis.core import Qgis
        from biruni.version import APP_NAME
        bar = QgsMessageBar()
        bar.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        bar.resize(width, 44)
        bar.show()
        lv = {"ok": Qgis.MessageLevel.Success, "warn": Qgis.MessageLevel.Warning}.get(level, Qgis.MessageLevel.Info)
        bar.pushWidget(bar.createMessage(APP_NAME, _scrub(text)), lv, 0)
        for _ in range(12):
            app.processEvents()
            time.sleep(0.03)
        bar.adjustSize()
        bar.resize(width, max(bar.height(), 40))
        app.processEvents()
        finish_grab(bar.grab(), name, part, [APP_NAME, text])
        bar.hide()

    def shown_dialog(dlg, width):
        """Lay a dialog out off-screen so that its children can be grabbed one by one."""
        sanitize_widget(dlg)
        dlg.ensurePolished()
        dlg.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        dlg.show()
        dlg.setFixedWidth(width)
        dlg.adjustSize()
        app.processEvents()
        return dlg

    def grab_children(dlg, widgets, name, part, pad=6):
        """Grab the union rectangle of child widgets of a laid-out dialog."""
        rect = None
        for w in widgets:
            tl = w.mapTo(dlg, QPoint(0, 0))
            r = QRect(tl, w.size())
            rect = r if rect is None else rect.united(r)
        rect = rect.adjusted(-pad, -pad, pad, pad).intersected(dlg.rect())
        texts = []
        for w in widgets:
            texts += collect_texts(w)
        finish_grab(dlg.grab(rect), name, part, texts)

    def lay_out(widget, width):
        """Give a top-level panel its real layout off-screen (rows must not overlap), at a fixed width."""
        if widget.parentWidget() is not None:   # a panel inside a hidden dock is never really shown: make it top-level
            widget.setParent(None)
        widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        widget.setMinimumSize(0, 0)
        widget.setMaximumSize(16777215, 16777215)
        widget.setFixedWidth(width)
        widget.show()
        lay = widget.layout()
        for _ in range(4):
            app.processEvents()
            if lay is not None:
                lay.invalidate()
                h = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
                h = max(h, lay.totalMinimumSize().height())
                widget.resize(width, h)
                lay.activate()
        app.processEvents()

    def step(name, fn):
        try:
            fn()
        except Refused as e:
            print(f"REFUSED {name}: {e}", flush=True)
            log_uncaptured(lang, name, f"refused: {e}")
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc().strip().splitlines()
            print(f"FAILED {name}: {e}", flush=True)
            log_uncaptured(lang, name, f"failed: {e}")
            log_issue(lang, name, f"{type(e).__name__}: {e} @ {tb[-3].strip() if len(tb) >= 3 else ''}")

    # ---- shared seeding: surveyors, jobs, states, photos, recipes ------------------------------------------
    from biruni.field_photos import capture as cap, capture_jobs as cj, dock as fd
    from biruni.field_photos import policy, server as fs
    from biruni.gps.browser import qr_png

    state = {}

    def sector_template(tid):
        """A sector template by id. The sector templates (outlet census, asset audit, ...) are template functions only:
        they are no longer built in, so the library does not list them and `template_by_id` does not find them."""
        from biruni.field_photos import capture_templates as ct
        return getattr(ct, f"{tid}_template")()

    def seed():
        if state:
            return state
        import random
        import time as _t
        rnd = random.Random(7)
        folder = os.path.join(work, "Field photos")
        os.makedirs(folder, exist_ok=True)
        QgsSettings().setValue(fd.KEY + "folder", folder)
        QgsSettings().setValue(fd.KEY + "mode", "bridge")
        QgsSettings().setValue(fd.KEY + "kinds", "، ".join(D["kinds"]) if lang == "ar" else ", ".join(D["kinds"]))
        QgsSettings().setValue(fd.KEY + "qr-mode", "shared")
        # the sector templates straight from their functions: a job freezes its own copy, so the shots need no library
        recipes = {"outlet_census": sector_template("outlet_census"), "asset_audit": sector_template("asset_audit")}
        store = fs.PhotoStore(folder)
        by_key = {f["key"]: f for f in D["field"]}
        for f in D["field"]:
            f["srv"] = store.issue_surveyor_key(f["name"], surveyor_id=f["srv"])["id"]   # the store makes the real id
            f["dev"] = f["srv"]   # with a personal QR code the phone's device id is its surveyor id
        now_ms = int(_t.time() * 1000)
        counter = [0]

        def save_photo(job_id, dev_key, outlet_no, label, cap_bind=None, minutes_ago=30, preview=False, kind=""):
            f = by_key[dev_key]
            o = D["outlets"][outlet_no - 1]
            counter[0] += 1
            meta = {"id": f"{(job_id or 'free')}-{counter[0]:03d}-{f['key']}", "lat": o["lat"] + rnd.uniform(-2e-5, 2e-5),
                    "lon": o["lon"] + rnd.uniform(-2e-5, 2e-5), "acc": rnd.choice([4, 5, 6, 8]), "t": now_ms - minutes_ago * 60000,
                    "by": f["name"], "device_id": f["dev"], "kind": kind, "note": "", "preview": preview,
                    "route": "relay" if preview else ""}
            if cap_bind:
                meta["cap"] = cap_bind
            store.save(meta, synthetic_photo_jpeg(label, counter[0]))

        # jobs ------------------------------------------------------------------------------------------------
        jobs = {}
        for j in D["jobs"]:
            o = D["outlets"][j["outlet"] - 1]
            f = by_key[j["to"]]
            sch = recipes[j["tpl"]]
            job = store.jobs.create(sch, data={"job_no": j["no"], "client": o["name"], "district": o["district"]},
                                    title=o["name"], loc=[o["lon"], o["lat"]], to=f["name"], job_id=j["id"])
            jobs[j["id"]] = job
        job_ids = [j["id"] for j in D["jobs"]]
        ch_of = lambda k: k.split(":")[0]   # noqa: E731

        def put_state(jid, dev_key, inst, ans, skip=None, rev=5):
            f = by_key[dev_key]
            t = now_ms - 5 * 60000
            a = {k: {n: [v, t] for n, v in qs.items()} for k, qs in ans.items()}
            sk = {k: [v, t] for k, v in (skip or {}).items()}
            store.jobs.take_state(jid, f["dev"], {
                "v": 1, "job": jid, "dev": f["dev"], "by": f["name"], "rev": rev, "t": t, "s": jobs[jid]["s"],
                "inst": {iid: {"n": n, "p": "", "o": o_, "t": t, "del": 0} for iid, (n, o_) in inst.items()},
                "ans": a, "note": {}, "ph": {}, "skip": sk, "closed": None}, item_id=f"js{rev}-{f['key']}{jid[-4:].lower()}")

        def chs(cl, iid, order):
            return [[cl, iid, order]]

        def L(ar, en):
            return ar if lang == "ar" else en

        ol, asl = recipes["outlet_census"], recipes["asset_audit"]
        o_lbl = ol["nodes"][0]["label"]
        sf_lbl = ol["nodes"][0]["nodes"][0]["label"]
        in_lbl = ol["nodes"][0]["nodes"][1]["label"]
        a_lbl = asl["nodes"][0]["label"]
        tag_lbl = asl["nodes"][0]["nodes"][0]["label"]
        front_lbl = asl["nodes"][0]["nodes"][1]["label"]
        o_type = ol["nodes"][0]["q"][1]["choices"]
        cond = asl["nodes"][0]["q"][2]["choices"]
        act = asl["nodes"][0]["q"][6]["choices"]

        def on(n):
            return D["outlets"][n - 1]["name"]

        # census 1 (Sara): two outlets, the first one complete, the second one half done
        j1 = "JW3K7M2P"
        for n, mins in ((1, 55), (2, 52)):
            save_photo(j1, "sara", 14, f"storefront {n}", {"j": j1, "k": "ol0001:storefront", "pl": f"{o_lbl} 1 - {sf_lbl}", "ch": chs("outlets", "ol0001", 1)}, mins)
        save_photo(j1, "sara", 14, "inside", {"j": j1, "k": "ol0001:outlet_inside", "pl": f"{o_lbl} 1 - {in_lbl}", "ch": chs("outlets", "ol0001", 1)}, 48)
        save_photo(j1, "sara", 13, "storefront 2-1", {"j": j1, "k": "ol0002:storefront", "pl": f"{o_lbl} 2 - {sf_lbl}", "ch": chs("outlets", "ol0002", 2)}, 30)
        put_state(j1, "sara", {"ol0001": ("outlets", 1), "ol0002": ("outlets", 2)},
                  {"ol0001:outlets": {"outlet_name": on(14), "outlet_type": o_type[0], "outlet_open": True, "shelf_m": 6.5, "cold_drinks": True},
                   "ol0002:outlets": {"outlet_name": on(13), "outlet_type": o_type[2]}})
        # census 2 (Yusuf): one outlet, just the name and the storefront
        j2 = "JW4N8R5Q"
        save_photo(j2, "yusuf", 15, "storefront", {"j": j2, "k": "ol0001:storefront", "pl": f"{o_lbl} 1 - {sf_lbl}", "ch": chs("outlets", "ol0001", 1)}, 35)
        put_state(j2, "yusuf", {"ol0001": ("outlets", 1)}, {"ol0001:outlets": {"outlet_name": on(15), "outlet_type": o_type[0]}})
        # asset audit 3 (Huda): first asset complete, second one half done
        j3 = "JW5P2T6S"
        for n in (1, 2):
            save_photo(j3, "huda", 22, f"cooler 1 / {n}", {"j": j3, "k": "cl0001:assets", "pl": f"{a_lbl} 1", "ch": chs("assets", "cl0001", 1)}, 36 - n)
        save_photo(j3, "huda", 22, "tag CL-2201", {"j": j3, "k": "cl0001:tag_photo", "pl": f"{a_lbl} 1 - {tag_lbl}", "ch": chs("assets", "cl0001", 1)}, 33)
        save_photo(j3, "huda", 22, "outlet front", {"j": j3, "k": "cl0001:outlet_front", "pl": f"{a_lbl} 1 - {front_lbl}", "ch": chs("assets", "cl0001", 1)}, 31)
        save_photo(j3, "huda", 22, "cooler 2", {"j": j3, "k": "cl0002:assets", "pl": f"{a_lbl} 2", "ch": chs("assets", "cl0002", 2)}, 20)
        put_state(j3, "huda", {"cl0001": ("assets", 1), "cl0002": ("assets", 2)},
                  {"cl0001:assets": {"asset_tag": "CL-2201", "site_name": on(22), "condition": cond[0], "powered": True, "temp_c": 4,
                                     "own_share": 70, "action": act[0]},
                   "cl0002:assets": {"asset_tag": "CL-2202", "site_name": on(22)}})
        # asset audit 4 (Omar): just started
        j4 = "JW6Q3V7U"
        save_photo(j4, "omar", 23, "outlet front", {"j": j4, "k": "cl0001:outlet_front", "pl": f"{a_lbl} 1 - {front_lbl}", "ch": chs("assets", "cl0001", 1)}, 25)
        put_state(j4, "omar", {"cl0001": ("assets", 1)}, {"cl0001:assets": {"asset_tag": "CL-2310", "site_name": on(23)}})
        # census 5 (Layla, closed): complete
        j5 = "JW7R4W8X"
        save_photo(j5, "layla", 7, "storefront", {"j": j5, "k": "ol0001:storefront", "pl": f"{o_lbl} 1 - {sf_lbl}", "ch": chs("outlets", "ol0001", 1)}, 70)
        put_state(j5, "layla", {"ol0001": ("outlets", 1)},
                  {"ol0001:outlets": {"outlet_name": on(7), "outlet_type": o_type[0], "outlet_open": True, "shelf_m": 4, "cold_drinks": False}})
        store.jobs.set_status(j5, "closed")
        # free photos of the day (so every row of the team table has counts)
        for key, outs, n in (("sara", (12, 13, 16), 3), ("yusuf", (17, 18), 2), ("huda", (24, 25), 2),
                             ("omar", (26, 27, 28), 3), ("layla", (8, 9), 2)):
            for i in range(n):
                save_photo("", key, outs[i % len(outs)], f"{D['outlets'][outs[i % len(outs)] - 1]['name']}", None,
                           minutes_ago=100 + i * 7, kind=D["kinds"][i % len(D["kinds"])])
        for i in range(2):   # two photos that arrived as small previews: their originals are still on the phone
            save_photo("", "omar", 29 + i, "preview", None, minutes_ago=9 + i, preview=True, kind=D["kinds"][0])
        recs = fs.read_log(folder)
        state.update(folder=folder, store=store, recipes=recipes, jobs=jobs, recs=recs, by_key=by_key,
                     now_ms=now_ms, job_ids=job_ids)
        return state

    def make_dock():
        s = seed()
        plugin = PluginStub()
        d = fd.FieldPhotosDock(plugin)
        d._poll.stop()
        d._team_tick.stop()
        d.refresh_theme()
        d.folder.setText(D["paths"]["photos"])
        d.mirror_folder.setText(D["paths"]["mirror"])
        d.archive_root.setText(D["paths"]["archive"])
        d.mirror_warn.hide()   # the shot shows a second copy folder that is set: no "not set" warning
        return plugin, d, s

    def fake_qr(d, url):
        pm = QPixmap()
        pm.loadFromData(qr_png(url, 5))
        d.qr.setPixmap(pm)

    def demo_url():
        return f"https://photos.biruni-gis.com/p/#k={new_secret(24)}&l={'ar' if lang == 'ar' else 'en'}"

    # =====================================================================================================
    # PROBE: the v0.3 Field Photos dock, top part
    # =====================================================================================================
    def shoot_probe():
        plugin, d, s = make_dock()
        d.mode.setCurrentIndex(d.mode.findData("bridge"))
        d._show_hint()
        url = demo_url()
        fake_qr(d, url)
        d.url.setText("photos.biruni-gis.com/p/")
        d.start_btn.setText(i18n.tr("Stop"))
        d._status(i18n.tr("Ready. Scan the code with the phone's camera - it works on mobile data too."))
        d.count.setText(i18n.tr("Photos received: {n}").format(n=len(s["recs"])))
        last = next((r for r in reversed(s["recs"]) if r.get("photo") and not r.get("preview")), None)
        if last:   # the last photo, as the dock shows it after one arrives
            pm = QPixmap(last["photo"])
            if not pm.isNull():
                d.thumb.setPixmap(pm.scaled(280, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            d.last_info.setText(" · ".join(x for x in (last.get("kind"), last.get("taken", "").replace("T", " ")[:19]) if x))
        body = dock_body(d, 600, "photos")   # the fixed header and the Photos tab
        save_grab(body, "fb-dock-top", "probe", width=None, rect=QRect(0, 0, 600, body.height()))
        d.shutdown()

    # =====================================================================================================
    # TRACKING group
    # =====================================================================================================
    def team_setup(d, s):
        """Five phones on the dock: three heard now, one silent for 7 minutes, one with tracking off."""
        now = time.time()
        folder = s["folder"]
        sk = fs.read_surveyor_keys(folder)
        sk["qr_mode"] = "per_surveyor"
        fs.write_surveyor_keys(folder, sk)
        spec = {   # key: (tm, net, eff, ping, battery, charging, route, ago_s, outlet)
            "sara": ("15", "wifi", "", 80, 0.84, False, "direct", 20, 14),
            "yusuf": ("photo", "", "", None, None, False, "org", 35, 18),   # an iPhone: no network or battery data
            "huda": ("5", "cellular", "4g", 240, 0.57, True, "drive", 60, 22),
            "omar": ("15", "cellular", "3g", 700, 0.23, False, "relay", 420, 27),
            "layla": ("off", "wifi", "", 130, 0.91, False, "lan", 90, 8),
        }
        d._photo_records = dict(s["store"].records)
        d.team = {}
        pres = d._get_presence()
        for key, (tm, net, eff, ping, bat, chg, route, ago, onum) in spec.items():
            f = s["by_key"][key]
            o = D["outlets"][onum - 1]
            pos = {"id": f["dev"], "name": f["name"], "lat": o["lat"], "lon": o["lon"], "acc": 6, "heading": 90, "t": int((now - ago) * 1000),
                   "seen": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - ago)), "tm": tm, "net": net, "eff": eff,
                   "ping": ping, "bat": bat, "chg": chg, "route": route}
            pres.note_pos(dict(pos), now=now - ago)
            d.team[f["dev"]] = {"pos": pos, "at": now - ago}
        # two phones on a shift: Sara in the browser (screen on, sf 1) and Huda in the Android app (sf 2)
        for key, sf in (("sara", 1), ("huda", 2)):
            pres.note_hs({"id": s["by_key"][key]["dev"], "sf": sf}, now=now - spec[key][7])
        return spec

    def shoot_tracking():
        plugin, d, s = make_dock()
        folder = s["folder"]
        cert = d._cert_folder()
        os.makedirs(cert, exist_ok=True)
        spec = team_setup(d, s)
        # the policy: every 15 min, Sunday-Thursday 08:00-17:00, two overrides by surveyor, one by job
        per = {s["by_key"]["sara"]["srv"]: "live", s["by_key"]["huda"]["srv"]: "5"}
        policy.set_policy(cert, mode="15", hours=[[dd, 480, 1020] for dd in (0, 1, 2, 3, 4)], tz=180, per_ids=per,
                          jobs={"JW5P2T6S": "1"})
        from biruni.field_photos.tracking_dialog import TrackingDialog
        dlg = TrackingDialog(d)
        for tb in (dlg.surv_table, dlg.jobs_table):
            tb.setMaximumHeight(240)
            tb.setMinimumHeight(215)
        shown_dialog(dlg, 640)
        step("fb-track-dialog", lambda: finish_grab(dlg.grab(), "fb-track-dialog", "tracking", collect_texts(dlg)))
        step("fb-track-hours", lambda: grab_children(dlg, [dlg.hours_box], "fb-track-hours", "tracking"))
        step("fb-track-overrides", lambda: grab_children(dlg, [dlg.surv_box, dlg.jobs_box], "fb-track-overrides", "tracking"))
        from qgis.PyQt.QtWidgets import QWidget as _QW
        _QW.hide(dlg)

        # team table (13 columns), wide
        d._show_team()
        d.team_list.setMaximumHeight(170)
        body = dock_body(d, 1180, "team")

        def table_shot():
            team_table_grab(d, "fb-team-table", "tracking")
        step("fb-team-table", table_shot)

        def map_shot():
            live, track = fd.team_layers(folder)
            d.team_live, d.team_track = live, track
            # a short walk on the way to each phone, so the tracks show
            now = time.time()
            for key, (tm, net, eff, ping, bat, chg, route, ago, onum) in spec.items():
                f = s["by_key"][key]
                path = [max(1, onum - 3), max(1, onum - 2), max(1, onum - 1), onum]
                for i, on in enumerate(path):
                    o = D["outlets"][on - 1]
                    pos = {"id": f["dev"], "name": f["name"], "lat": o["lat"], "lon": o["lon"], "acc": 6, "heading": 90,
                           "seen": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - ago - (3 - i) * 240))}
                    fd._TRACK_LAST.pop(f["dev"], None)
                    fd.update_team(live, track, pos, "on" if ago < 150 else "off")
            d._sync_live_layer_states(d._surveyor_rows(), now)
            pts = QgsVectorLayer("Point?crs=EPSG:4326&field=code:string", "outlets", "memory")
            prov = pts.dataProvider()
            feats = []
            for o in D["outlets"]:
                ft = QgsFeature(pts.fields())
                ft.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(o["lon"], o["lat"])))
                ft["code"] = o["code"]
                feats.append(ft)
            prov.addFeatures(feats)
            from qgis.core import QgsMarkerSymbol
            pts.renderer().setSymbol(QgsMarkerSymbol.createSimple(
                {"name": "circle", "color": "#a9b2bd", "size": "1.8", "outline_color": "#ffffff", "outline_width": "0.2"}))
            dest = QgsCoordinateReferenceSystem("EPSG:32638")
            tr_ = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), dest, QgsProject.instance())
            ext = tr_.transformBoundingBox(QgsRectangle(46.6732, 24.7110, 46.6778, 24.7160))
            W, H = 1000, 640
            cx, cy = ext.center().x(), ext.center().y()
            half_w = max(ext.width(), ext.height() * W / H) / 2 * 1.08
            ms = QgsMapSettings()
            ms.setDestinationCrs(dest)
            ms.setOutputSize(QSize(W, H))
            ms.setExtent(QgsRectangle(cx - half_w, cy - half_w * H / W, cx + half_w, cy + half_w * H / W))
            ms.setBackgroundColor(QColor("#f6f4ee"))
            ms.setLayers([live, track, pts])
            job = QgsMapRendererSequentialJob(ms)
            job.start()
            job.waitForFinished()
            img = job.renderedImage()
            texts = [f["name"] for f in D["field"]]
            pm = QPixmap.fromImage(img)
            finish_grab(pm, "fb-team-map", "tracking", texts)
            QgsProject.instance().removeMapLayers([pts.id()])
        step("fb-team-map", map_shot)
        d.shutdown()

    # =====================================================================================================
    # JOBS group
    # =====================================================================================================
    def shoot_jobs():
        plugin, d, s = make_dock()
        from biruni.field_photos import capture_progress as cp
        store, recs = s["store"], s["recs"]
        from biruni.field_photos import capture_editdoc as edoc, capture_editor as cedit, capture_library as clib
        from biruni.field_photos import capture_wizard as cwiz

        # the jobs home (cards), and the same jobs as a list
        jdlg = cj.JobsDialog(store.jobs, records=recs)
        jdlg.table.setColumnWidth(2, 300)
        step("fb-jobs-list", lambda: save_grab(jdlg, "fb-jobs-list", "jobs", width=1180))

        # a profile library that holds the one template this shot needs (the sector templates are no longer built in)
        lib_dir = os.path.join(work, "template_library")
        os.makedirs(lib_dir, exist_ok=True)
        clib.save_office_schema(sector_template("outlet_census"), lib_dir)
        clib.save_office_schema(sector_template("asset_audit"), lib_dir)

        def new_job_shot():
            # the new-job wizard on its second step: the job's data, its place and its due date
            dlg = cwiz.NewJobWizard(store.jobs, None, recs, None, template_id="outlet_census", settings_dir=lib_dir)
            o = D["outlets"][15]
            dlg.form.set_value("job_no", "V-0143")
            dlg.form.set_value("client", o["name"])
            dlg.form.set_value("district", o["district"])
            dlg.title_edit.setText(o["name"])
            dlg.place.set_point(o["lon"], o["lat"])
            dlg.go(1)
            save_grab(dlg, "fb-job-new", "jobs", width=1040)
        step("fb-job-new", new_job_shot)

        sch = s["recipes"]["asset_audit"]
        ed = cedit.TemplateEditor(sch, None, lib_dir, None)
        ed.resize(1280, 780)
        ed.select(edoc.node_ref(sch["nodes"][0]["id"]))

        def wait_preview(timeout=40.0):
            """Show the editor (off screen) until its phone preview has drawn the latest state."""
            from biruni.field_photos.phone_preview import PhonePreviewPanel
            ed.show()
            pv = ed.findChild(PhonePreviewPanel)
            end = time.time() + timeout
            while pv is not None and time.time() < end:
                app.processEvents()
                time.sleep(0.05)
                if pv.frames and not pv._ids and not pv._dirty:
                    break
            for _ in range(10):
                app.processEvents()
                time.sleep(0.05)

        def editor_shot():
            wait_preview()
            save_grab(ed, "fb-tpl-editor", "jobs", width=1280)
        step("fb-tpl-editor", editor_shot)

        def node_shot():
            ed.select(edoc.node_ref("tag_photo"))   # an item with photos, its instructions and its rules
            wait_preview()
            save_grab(ed, "fb-tpl-node", "jobs", width=1280)
        step("fb-tpl-node", node_shot)

        def questions_shot():
            # the questions are no longer a separate dialog: the editor shows them under their item
            q0 = sch["nodes"][0]["q"][0]["name"]
            ed.select(edoc.q_ref(sch["nodes"][0]["id"], q0))   # the repeated "assets" item, its first question open
            wait_preview()
            save_grab(ed, "fb-tpl-questions", "jobs", width=1280)
        step("fb-tpl-questions", questions_shot)

        def progress_shot(jid, name, missing_only):
            def run():
                dlg = cp.ProgressDialog(store.jobs, jid, recs, iface=None, layer=None)
                dlg.missing_box.setChecked(bool(missing_only))
                dlg.setMinimumHeight(430)
                for col, w in ((1, 60), (2, 190), (3, 300), (4, 60), (5, 200)):
                    dlg.tree.header().resizeSection(col, w)
                save_grab(dlg, name, "jobs", width=1250)
            return run
        step("fb-job-progress", progress_shot("JW5P2T6S", "fb-job-progress", False))
        step("fb-job-progress-missing", progress_shot("JW5P2T6S", "fb-job-progress-missing", True))
        d.shutdown()

    # =====================================================================================================
    # DOCK group (desktop): crops of the Field Photos dock card
    # =====================================================================================================
    def find_label(body, text):
        for lb in body.findChildren(QLabel):
            if lb.text() == text:
                return lb
        raise Refused(f"label not found: {text}")

    def dock_crop(body, first, last, name, part, pad=8):
        """Grab the part of a laid-out dock body from the top of `first` to the bottom of `last`."""
        y0 = max(0, first.mapTo(body, QPoint(0, 0)).y() - min(pad, 3))
        y1 = min(body.height(), last.mapTo(body, QPoint(0, last.height())).y() + min(pad, 4))
        save_grab(body, name, part, width=None, rect=QRect(0, y0, body.width(), y1 - y0), extra_texts_from=body)

    def dock_body(d, width=600, tab=None):
        """The dock body laid out at `width`. With `tab` ("photos" | "team" | "setup" | "safety") that tab is shown and
        its scroll area is grown to the whole page (no scroll bars), so the crops of that tab are not cut."""
        body = getattr(d, "_fb_body", None) or d.widget()   # lay_out makes the body top-level: keep our own handle
        d._fb_body = body
        for area in d.pages.values():
            area.setMinimumHeight(0)
        if tab is None:
            lay_out(body, width)
            return body
        d.show_tab(tab)
        area = d.pages[tab]
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lay_out(body, width)
        page = area.widget()
        vw = area.viewport().width() or width
        lay = page.layout()
        h = lay.heightForWidth(vw) if lay.hasHeightForWidth() else lay.sizeHint().height()
        h = max(h, lay.sizeHint().height(), lay.minimumSize().height(), page.sizeHint().height())
        area.setMinimumHeight(h + 2 * area.frameWidth() + 2)
        lay_out(body, width)
        return body

    def tab_bottom(d, body, tab):
        """The bottom (in `body` coordinates) of the last card of a tab: the empty space under it is not part of a shot."""
        lay = d.pages[tab].widget().layout()
        ys = [it.widget().mapTo(body, QPoint(0, it.widget().height())).y()
              for it in (lay.itemAt(i) for i in range(lay.count())) if it.widget() is not None and it.widget().isVisible()]
        return min(body.height(), max(ys) + 8)

    def team_table_grab(d, name, part, width=1180):
        d._show_team()
        d.team_list.setMaximumHeight(170)
        body = dock_body(d, width, "team")
        card = d.team_list.parentWidget()
        top = d.team_info.mapTo(body, QPoint(0, 0)).y() - 6
        tl = d.team_list
        last = tl.topLevelItem(tl.topLevelItemCount() - 1)   # crop under the last row, not under the empty rest of the table
        row_bottom = tl.viewport().mapTo(body, QPoint(0, tl.visualItemRect(last).bottom())).y() if last is not None else 0
        bottom = min(tl.mapTo(body, QPoint(0, tl.height())).y(), row_bottom + 14) + 6
        left = card.mapTo(body, QPoint(0, 0)).x()
        save_grab(body, name, part, width=None, rect=QRect(left, top, card.width(), bottom - top))

    def shoot_dock():
        from biruni.field_photos import form_dialog as fdiag
        plugin, d, s = make_dock()
        d.mode.setCurrentIndex(d.mode.findData("bridge"))
        d._show_hint()
        fake_qr(d, demo_url())
        d.url.setText("photos.biruni-gis.com/p/")
        d._status(i18n.tr("Ready. Scan the code with the phone's camera - it works on mobile data too."))
        d.start_btn.setText(i18n.tr("Stop"))
        def folders_shot():
            body = dock_body(d, 600, "setup")
            dock_crop(body, find_label(body, i18n.tr("Photos are saved in")), d.drive_archive_box, "fb-dock-folders", "dock")
        step("fb-dock-folders", folders_shot)

        def keys_shot():
            body = dock_body(d, 600, "safety")
            dock_crop(body, find_label(body, i18n.tr("Keys and recipients")), d.keys_hint, "fb-dock-keys", "dock")
        step("fb-dock-keys", keys_shot)

        def tab_whole(tab, name, header=False):
            def go():
                body = dock_body(d, 600, tab)
                top = 0 if header else d.tabs.mapTo(body, QPoint(0, 0)).y()
                save_grab(body, name, "dock", width=None, rect=QRect(0, top, body.width(), tab_bottom(d, body, tab) - top))
            return go
        def setup_shot():
            """The Setup tab down to the end of Phone options (the Folders card has its own shot, fb-dock-folders)."""
            body = dock_body(d, 600, "setup")
            top = d.tabs.mapTo(body, QPoint(0, 0)).y()
            card = d.kinds.parentWidget()
            bottom = card.mapTo(body, QPoint(0, card.height())).y() + 8
            save_grab(body, "fb-dock-setup", "dock", width=None, rect=QRect(0, top, body.width(), bottom - top))
        step("fb-dock-setup", setup_shot)
        step("fb-dock-safety", tab_whole("safety", "fb-dock-safety"))

        def options_shot():
            body = dock_body(d, 600, "setup")
            card = d.kinds.parentWidget()
            tl = card.mapTo(body, QPoint(0, 0))
            save_grab(body, "fb-dock-options", "dock", width=None,
                      rect=QRect(0, tl.y() - 3, body.width(), card.height() + 6), extra_texts_from=body)
        step("fb-dock-options", options_shot)

        def team_tab_shot():
            team_setup(d, s)
            d._show_team()
            d.team_list.setMaximumHeight(140)
            d.team_list.clearSelection()
            d.team_list.topLevelItem(0).setSelected(True)   # the member's own buttons appear with the selection
            body = dock_body(d, 600, "team")
            top = d.tabs.mapTo(body, QPoint(0, 0)).y()
            save_grab(body, "fb-dock-team", "dock", width=None, rect=QRect(0, top, body.width(), tab_bottom(d, body, "team") - top))
            d.team_list.clearSelection()
        step("fb-dock-team", team_tab_shot)

        def qr_mode_shot():
            d.set_qr_mode("per_surveyor")
            d._on_qr_mode_changed()
            b = dock_body(d, 600, "photos")
            dock_crop(b, d.qr_mode, d.shared_qr_btn, "fb-qr-mode", "dock")
        step("fb-qr-mode", qr_mode_shot)

        def surveyor_qr_shot():
            d.set_qr_mode("per_surveyor")
            d._base_qr_url = f"https://photos.biruni-gis.com/p/#k={new_secret(24)}&l={'ar' if lang == 'ar' else 'en'}"
            d.server = type("SrvStub", (), {"store": s["store"], "set_guide": lambda self, items: len(items),
                                            "set_indoor": lambda self, payload: 0, "stop": lambda self: None})()
            info = d.issue_surveyor_qr(D["field"][0]["name"], surveyor_id=D["field"][0]["srv"])
            d._status(i18n.tr("Ready. Scan the code with the phone's camera - it works on mobile data too."))
            d.url.setText(f"{info['name']} ({info['id']})")
            b = dock_body(d, 600, "photos")
            qr_card = d.qr.parentWidget()
            top = qr_card.mapTo(b, QPoint(0, 0)).y() - 4
            bottom = qr_card.mapTo(b, QPoint(0, qr_card.height())).y() + 4
            save_grab(b, "fb-surveyor-qr", "dock", width=None, rect=QRect(0, top, b.width(), bottom - top))
            d.server = None
        step("fb-surveyor-qr", surveyor_qr_shot)

        def form_shot():
            fdlg = fdiag.FormDialog(fdiag.example_form())
            shown_dialog(fdlg, 740)
            fdlg.resize(740, 430)
            app.processEvents()
            from biruni.field_photos.phone_preview import PhonePreviewPanel
            pv, end = fdlg.findChild(PhonePreviewPanel), time.time() + 40
            while pv is not None and time.time() < end and not (pv.frames and not pv._ids and not pv._dirty):
                app.processEvents()
                time.sleep(0.05)
            finish_grab(fdlg.grab(), "fb-form", "dock", collect_texts(fdlg))
            from qgis.PyQt.QtWidgets import QWidget as _QW
            _QW.hide(fdlg)
        step("fb-form", form_shot)
        d.shutdown()

    # =====================================================================================================
    # DRIVE group (desktop)
    # =====================================================================================================
    def shoot_drive():
        from biruni.field_photos import bridge as fbridge, drive as drv_mod
        plugin, d, s = make_dock()
        folder = s["folder"]
        drive_tmp = tempfile.mkdtemp(prefix="fb_gd_")   # outside `work`, so that the scrubber leaves it for us
        d_root = os.path.join(drive_tmp, "My Drive")
        os.makedirs(d_root, exist_ok=True)
        drv_mod.suggest_roots = lambda: [d_root]
        QgsSettings().setValue(fd.DRIVE_ROOTS, json.dumps([d_root]))
        QgsSettings().setValue(fd.DRIVE_MADE, "[]")
        QgsSettings().setValue(fd.KEY_BACKUP, "")
        proj = QgsProject.instance()
        for k in (fd.P_DRIVE, fd.P_NOTICE, fd.P_CLEAN):
            proj.removeEntry(fd.P_SCOPE, k)
        d._sync_drive()
        d._show_keys_state()
        gdrive = D["paths"]["drive"]

        def tidy():
            d.drive_list.clear()
            d.drive_list.addItem(gdrive)
            for lb in (d.drive_share, d.drive_state, d.key_hint):
                lb.setText(re.sub(re.escape(d_root), lambda _m: gdrive, lb.text(), flags=re.I))

        def drive_card(name, first, last, tab="setup"):
            """A crop of the header (any tab shows it) or of the Setup tab's Google Drive card."""
            body = dock_body(d, 640, tab)
            dock_crop(body, first, last, name, "drive")

        d.mode.setCurrentIndex(d.mode.findData("bridge"))   # the book's recommended mode: no compatibility note
        d._show_hint()
        d._show_drive_ui(False)
        tidy()
        step("fb-drive-off", lambda: drive_card("fb-drive-off", d.mode_label, d.drive_box, "photos"))

        def confirm():
            modal_opts["msg_w"] = 560
            grab_queue.append(("fb-drive-confirm", "drive", 560, ()))
            d._confirm_drive()
            if grab_queue:
                grab_queue.clear()
                raise Refused("confirmation did not open")
        step("fb-drive-confirm", confirm)

        # Drive on, the office folder made
        proj.writeEntryBool(fd.P_SCOPE, fd.P_DRIVE, True)
        proj.writeEntryBool(fd.P_SCOPE, fd.P_NOTICE, True)
        k_bridge = fbridge.load_key(QgsSettings())
        office_path, _ = drv_mod.ensure_office_folder([d_root], k_bridge)
        d._sync_drive()
        d.drive_box.blockSignals(True)
        d.drive_box.setChecked(True)
        d.drive_box.blockSignals(False)
        d._show_drive_ui(True)
        d.drive_list.clear()
        d.drive_list.addItem(d_root)
        d._office_folder_state(create=False)
        tidy()
        step("fb-drive-on", lambda: drive_card("fb-drive-on", d.drive_frame, d.drive_frame))

        def nudge():
            modal_opts["msg_w"] = 520
            grab_queue.append(("fb-key-nudge", "drive", 520, ()))
            d._nudge_backup()
            if grab_queue:
                grab_queue.clear()
                raise Refused("nudge did not open")
        step("fb-key-nudge", nudge)

        def pw():
            grab_queue.append(("fb-key-password", "drive", 460, ()))
            d._ask_backup_password()
            if grab_queue:
                grab_queue.clear()
                raise Refused("password dialog did not open")
        step("fb-key-password", pw)

        def backed():
            kid = d._pc_kid()
            d._record_key_backup(kid, time.strftime("%Y-%m-%d"))
            d._show_key_state()
            d._show_keys_state()
            tidy()
            drive_card("fb-key-backed", d.drive_clean_box, d.key_hint)
        step("fb-key-backed", backed)

        def route():
            spec = team_setup(d, s)
            team_table_grab(d, "fb-team-route-drive", "drive")
        step("fb-team-route-drive", route)

        def status():
            d._drive_last = {"new": 0, "refused": 0, "reasons": []}
            d._on_drive({"new": 4, "refused": [], "folders": 1, "at": time.time()})
            tidy()
            drive_card("fb-drive-status", d.drive_box, d.drive_info, "photos")
        step("fb-drive-status", status)

        def mode_note():
            d.mode.setCurrentIndex(d.mode.findData("local"))
            d._show_hint()
            d._show_drive_ui(True)
            drive_card("fb-drive-mode-note", d.mode_label, d.drive_info, "photos")
            d.mode.setCurrentIndex(d.mode.findData("bridge"))
            d._show_hint()
            d._show_drive_ui(True)
        step("fb-drive-mode-note", mode_note)
        d.shutdown()

    # =====================================================================================================
    # REPORTS AND ARCHIVE group (desktop): a real archive build on the demo jobs
    # =====================================================================================================
    DUMPS = os.path.join(SCRATCH, "dumps", lang)

    def scrub_paths(obj, extra=()):
        """Replace the real temp folders with the demo paths inside a JSON-able structure."""
        pairs = [(work, D["paths"]["project"]), (settings_dir, D["paths"]["project"])] + list(extra)

        def fix(t):
            for real, shown in pairs:
                t = re.sub(re.escape(real), lambda _m, sh=shown: sh, t, flags=re.I)
            return t.replace("\\\\", "\\") if False else t
        if isinstance(obj, str):
            return fix(obj)
        if isinstance(obj, list):
            return [scrub_paths(x, extra) for x in obj]
        if isinstance(obj, dict):
            return {scrub_paths(k, extra): scrub_paths(v, extra) for k, v in obj.items()}
        return obj

    def xlsx_dump(path):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=False, data_only=True)
        out = {"file": os.path.basename(path), "sheets": []}
        for ws in wb.worksheets:
            rows = []
            for row in ws.iter_rows(values_only=True):
                if any(c not in (None, "") for c in row):
                    rows.append([("" if c is None else (c if isinstance(c, (int, float, bool)) else str(c))) for c in row])
            out["sheets"].append({"name": ws.title, "rtl": bool(getattr(ws, "sheet_view", None) and ws.sheet_view.rightToLeft),
                                  "rows": rows})
        return out

    def archive_tree(root):
        tree = []
        for dp, dns, fns in os.walk(root):
            dns.sort()
            rel = os.path.relpath(dp, root)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            tree.append({"path": "" if rel == "." else rel, "depth": depth, "dir": True})
            for fn in sorted(fns):
                tree.append({"path": os.path.join("" if rel == "." else rel, fn), "depth": depth + 1, "dir": False,
                             "size": os.path.getsize(os.path.join(dp, fn))})
        return tree

    def build_archive_once():
        """Build the demo archive (3 jobs) and dump the tree and sheets. Cached in `state`."""
        s = seed()
        if "archive" in s:
            return s["archive"]
        from biruni.field_photos import archive as arch
        from biruni.seal import core as _seal_core
        _seal_core.set_office(D["company"])   # the seal then names the office, like a real one
        store, recs = s["store"], s["recs"]
        ar_root = os.path.join(work, "Archive")
        results = {}
        for jid in ("JW7R4W8X", "JW3K7M2P", "JW5P2T6S"):
            results[jid] = arch.build_job_archive(store.jobs, jid, records=recs, archive_root=ar_root, ledger=store.ledger)
        os.makedirs(DUMPS, exist_ok=True)
        tree = archive_tree(ar_root)
        with open(os.path.join(DUMPS, "archive_tree.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(scrub_paths({"root": D["paths"]["archive"], "tree": tree}), f, ensure_ascii=False, indent=1)
        xl = []
        for dp, _dn, fns in os.walk(ar_root):
            for fn in sorted(fns):
                if fn.lower().endswith(".xlsx"):
                    xl.append(os.path.join(dp, fn))
        for i, pth in enumerate(xl):
            with open(os.path.join(DUMPS, f"xlsx_{i + 1:02d}.json"), "w", encoding="utf-8", newline="\n") as f:
                json.dump(scrub_paths(xlsx_dump(pth)), f, ensure_ascii=False, indent=1)
        s["archive"] = {"root": ar_root, "results": results}
        return s["archive"]

    def render_pdf_pages(pdf_path, names, part, width=1000):
        """Render the first pages of a PDF with PyMuPDF (system Python; the engine's Python has no fitz)."""
        outs = [os.path.join(OUT, f"{nm}.png") for nm in names]
        script = os.path.join(SCRATCH, "render_pdf.py")
        py = os.environ.get("BOOK_SYSTEM_PYTHON") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Python",
                                                                     "Python311", "python.exe")
        clean_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PYTHON")}   # drop the engine's PYTHONHOME
        res = subprocess.run([py, "-I", "-W", "ignore", script, pdf_path, str(width)] + outs, capture_output=True, text=True,
                             env=clean_env)
        if res.returncode != 0:
            raise Refused("fitz render failed: " + (res.stderr or "")[-200:])
        n = int((res.stdout or "0").strip().splitlines()[-1])
        for i, (nm, out_path) in enumerate(zip(names, outs)):
            if i >= n:
                log_uncaptured(lang, nm, f"the report has only {n} pages")
                continue
            if not image_ok(out_path):
                os.remove(out_path)
                raise Refused(f"{nm}: page image is flat")
            szb = os.path.getsize(out_path)
            print(f"SHOT desktop {part} {nm}.png {szb}B", flush=True)
            captured[nm] = {"part": part, "size": szb, "kind": "desktop", "lang": lang}
        return n

    def shoot_reports():
        from biruni.field_photos import archive_drive as adrv, archive_search as asrch, capture_progress as cp
        arc = build_archive_once()
        s = seed()
        store, recs = s["store"], s["recs"]
        os.makedirs(DUMPS, exist_ok=True)

        # the sealed PDF of the closed job: its pages and its seal link
        res = arc["results"]["JW7R4W8X"]
        pdf = res.get("pdf_path") or ""
        if not pdf or not os.path.isfile(pdf):
            raise Refused("no sealed PDF in the archive result")
        try:
            n = render_pdf_pages(pdf, ["fb-report-p1", "fb-report-p2", "fb-report-p3", "fb-report-p4"], "reports")
            print("report pages:", n, flush=True)
        except Exception as e:  # noqa: BLE001
            log_uncaptured(lang, "fb-report-p1..p4", f"failed: {e}")
            print("FAILED report pages:", e, flush=True)
        from biruni.seal import core as seal_core
        seal = seal_core.read_seal(pdf + seal_core.SEAL_EXT)
        with open(os.path.join(DUMPS, "seal_link.json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump({"url": seal["url"], "name": seal.get("name"), "office": seal.get("office")}, f, ensure_ascii=False)

        # the daily report (HTML), rendered by the phone worker (a web view)
        day_html = os.path.join(DUMPS, "daily_report.html")
        fd.write_daily_report(day_html, list(recs.values()) if isinstance(recs, dict) else list(recs))

        # archive search
        def search_shot():
            dlg = asrch.ArchiveSearchDialog(store=store.jobs, archive_root=arc["root"], records=recs, iface=None,
                                            opener=lambda p: None)
            dlg.table.setMinimumHeight(170)
            save_grab(dlg, "fb-archive-search", "reports", width=980)
        step("fb-archive-search", search_shot)

        # closed job progress
        def progress_closed():
            dlg = cp.ProgressDialog(store.jobs, "JW7R4W8X", recs, iface=None, layer=None)
            dlg.setMinimumHeight(330)
            for col, w in ((1, 60), (2, 190), (3, 300), (4, 60), (5, 200)):
                dlg.tree.header().resizeSection(col, w)
            save_grab(dlg, "fb-job-progress-closed", "reports", width=1250)
        step("fb-job-progress-closed", progress_closed)

        # the Google Drive archive box and its password
        def box_shots():
            root = tempfile.mkdtemp(prefix="fb_gda_")
            target = os.path.join(root, "My Drive", "Biruni archive")
            os.makedirs(target, exist_ok=True)
            adrv.set_config(enabled=True, target=target, fmt="folder", level="high")
            box = adrv.DriveArchiveBox(None, work)
            box.target.setText(D["paths"]["drive"] + "\\" + ("أرشيف بيروني" if lang == "ar" else "Biruni archive"))
            box.quota_lbl.setText(box.quota_lbl.text())
            save_grab(box, "fb-drive-archive-box", "reports", width=560)
            box.fmt.setCurrentIndex(box.fmt.findData("aes"))
            pw = getattr(box, "_pw_box", None)
            if pw is None:
                raise Refused("the password box did not open")
            save_grab(msgbox_replica(pw, 560), "fb-drive-archive-password", "reports", width=560)
            adrv.set_config(enabled=False)
        step("fb-drive-archive-box", box_shots)

    # =====================================================================================================
    # PROTECTION group (desktop): recipients, backup PC, emergency key, health, owners, someone left,
    # backup and sync, bundle imported
    # =====================================================================================================
    PW = {}

    def protect_world():
        """The seeded office keys, recipients, presence rows and owners (built once, shared by Protection and Channels)."""
        if PW:
            return PW
        from biruni.field_photos import emergency as emerg, recipients as recips
        from biruni.field_photos.handover import HandoverKey
        from biruni.field_photos.presence import Presence
        from biruni.health import Ctx, checks as hchecks, owners as howners
        from biruni.health.dialog import HealthDialog, owners_dialog, someone_left_dialog
        from biruni.backup.dialog import BackupDialog

        from biruni.field_photos import copies as _copies
        _copies.different_volume = lambda a, b: True   # the demo's second copy is "on E:"; the real temp folders share one disk
        L = lambda ar, en: ar if lang == "ar" else en   # noqa: E731
        plugin, d, s = make_dock()
        cert = d._cert_folder()
        hk = HandoverKey(cert)
        offs = D["office"]
        holders = [o["name"] for o in offs[:3]] + [f["name"] for f in D["field"][:2]]
        today = time.strftime("%Y-%m-%d")
        now_s = time.time()

        # the office list: a branch computer and a 3-of-5 emergency key
        other = HandoverKey(os.path.join(work, "branch_pc"))
        recips.add(cert, other.public, "backup", L("حاسوب الفرع", "Branch computer"), office_pub=hk.public)
        em_pub, _paths = emerg.create(os.path.join(work, "em5"), holders)
        recips.add(cert, em_pub, "emergency", i18n.tr("Emergency key"), office_pub=hk.public)
        doc = recips.load(cert)
        doc["emergency"] = {"made": today, "holders": holders}
        recips.save(cert, doc)

        # ---- health: keys, second copy, field members, owners --------------------------------------------
        photos = os.path.join(work, "hp_photos")
        mirror = os.path.join(work, "E_Backup", "Field photos")
        os.makedirs(photos, exist_ok=True)
        os.makedirs(mirror, exist_ok=True)
        scrub_pairs.append((os.path.join(work, "E_Backup"), r"E:\Backup"))
        pres = Presence(photos)
        f = D["field"]
        for fm, q, age_h in ((f[0], [0, 0, 0, 0], 0), (f[1], [4, 0, 0, 0], 84), (f[2], [2, 0, 0, 0], 2),
                             (f[3], [6, 0, 0, 0], 125), (f[4], [0, 0, 0, 0], 0)):
            old = int((now_s - age_h * 3600) * 1000) if age_h else 0
            pres.note_hs({"d": fm["dev"], "n": fm["name"], "q": q, "old": old, "lp": 0, "t": int(now_s * 1000)}, now=now_s)
        pres._write_locked(now_s)   # the health check reads the saved file
        howners.set_org(cert, D["company"])
        howners.set_owner(cert, "drive", offs[0]["name"], offs[0]["email"])
        howners.set_owner(cert, "cloudflare", offs[1]["name"], offs[1]["email"])
        howners.set_owner(cert, "domain", offs[2]["name"], offs[2]["email"])
        howners.set_key_backup(cert, offs[2]["name"], L("خزنة المكتب، فلاشة 1", "Office safe, USB stick 1"))
        settings = {hchecks.KEY_BACKUP_SETTING: json.dumps({"kid": hk.kid, "at": today, "v": 2, "ts": now_s}),
                    hchecks.MIRROR_FOLDER_SETTING: mirror}
        ctx_ = Ctx(get_setting=settings.get, cert_folder=cert, photos_folder=photos, now=now_s)

        PW.update(plugin=plugin, d=d, cert=cert, hk=hk, offs=offs, ctx=ctx_, settings=settings, mirror=mirror,
                  photos=photos, now_s=now_s, today=today, L=L)
        return PW

    def shoot_protect():
        from biruni.field_photos import emergency as emerg, recipients as recips
        from biruni.field_photos.handover import HandoverKey
        from biruni.field_photos.presence import Presence
        from biruni.health import Ctx, checks as hchecks, owners as howners
        from biruni.health.dialog import HealthDialog, owners_dialog, someone_left_dialog
        from biruni.backup.dialog import BackupDialog

        w = protect_world()
        L, d, cert, offs, ctx_ = w["L"], w["d"], w["cert"], w["offs"], w["ctx"]

        def prefilled(fn, fill):
            """Run fn with the next dialog exec() first filling some fields (the plugin's own exec grabs and returns)."""
            cur = QDialog.exec

            def ex(self):
                try:
                    fill(self)
                except Exception:   # noqa: BLE001
                    pass
                return cur(self)
            QDialog.exec = ex
            try:
                fn()
            finally:
                QDialog.exec = cur

        def modal(name, width, fn):
            def go():
                grab_queue.append((name, "protect", width, ()))
                fn()
                if grab_queue:
                    grab_queue.clear()
                    raise Refused("dialog did not open")
            step(name, go)

        def widen(dlg):
            from qgis.PyQt.QtWidgets import QTableWidget as _TW
            t = dlg.findChild(_TW)
            t.resizeColumnToContents(1)
            t.resizeColumnToContents(2)
        modal("fb-recipients", 700, lambda: prefilled(d._recipients_dialog, widen))

        def fill_backup(dlg):
            for le in dlg.findChildren(QLineEdit):
                if "branch" in (le.placeholderText() or "").lower() or "الفرع" in (le.placeholderText() or ""):
                    le.setText(L("حاسوب الفرع الشمالي", "North branch computer"))
        modal("fb-backup-pc", 620, lambda: prefilled(d._backup_pc_dialog, fill_backup))
        modal("fb-emergency", 600, d._emergency_dialog)

        def health(name):
            def go():
                dlg = HealthDialog(None, ctx_factory=lambda: ctx_)
                end = time.time() + 30          # the checks run in the background
                while not dlg.refresh_btn.isEnabled() and time.time() < end:
                    app.processEvents()
                    time.sleep(0.02)
                save_grab(dlg, name, "protect", width=860)
            return go
        step("fb-health", health("fb-health"))

        def owners_fill(dlg):
            # filled fields never show their placeholder; the book guard still reads it, so keep it on example.com
            for le in dlg.findChildren(QLineEdit):
                ph = le.placeholderText() or ""
                if "@company.com" in ph:
                    le.setPlaceholderText(ph.replace("company.com", "example.com"))
        modal("fb-owners", 600, lambda: prefilled(lambda: owners_dialog(None, cert), owners_fill))

        def left_fill(dlg):
            cb = dlg.findChild(QComboBox)
            cb.setCurrentText(offs[1]["name"])
        modal("fb-someone-left", 460, lambda: prefilled(lambda: someone_left_dialog(None, cert), left_fill))

        # the same health screen once he is marked as left (an extra shot for the "Someone left" section)
        howners.mark_left(cert, offs[1]["name"])
        step("fb-health-left", health("fb-health-left"))

        # ---- backup and sync ------------------------------------------------------------------------------
        def backup_sync():
            dlg = BackupDialog(None)
            dlg.enabled.setChecked(True)
            dlg.repo.setText(r"E:\Backup\Biruni")
            dlg.setMinimumHeight(450)
            save_grab(dlg, "fb-backup-sync", "protect", width=700)
        step("fb-backup-sync", backup_sync)

        # ---- a sealed bundle imported ---------------------------------------------------------------------
        def bundle():
            plugin2, d2, _s2 = make_dock()
            message_bar_shot(i18n.tr("Imported {n} items from bundle ({s} already present).").format(n=12, s=0), "ok",
                             "fb-bundle-imported", "protect")
            d2.shutdown()
        step("fb-bundle-imported", bundle)

    # =====================================================================================================
    # CHANNELS group (desktop): modes, organisation relay, mailbox rows on the health screen
    # =====================================================================================================
    def shoot_channels():
        import json as _json
        from biruni.field_photos import bridge as fbridge
        from biruni.field_photos.org_relay_dialog import OrgRelayDialog
        from biruni.health import Ctx, checks as hchecks
        from biruni.health.dialog import HealthDialog
        from qgis.PyQt.QtWidgets import QListWidget as _LW

        w = protect_world()
        d, cert, settings = w["d"], w["cert"], w["settings"]

        def example_mail(dlg):
            """The dialog's hint e-mail is company.com; the book uses example.com."""
            for lb in dlg.findChildren(QLabel):
                if "company.com" in lb.text():
                    lb.setText(lb.text().replace("company.com", "example.com"))
            for le in dlg.findChildren(QLineEdit):
                if "company.com" in (le.placeholderText() or ""):
                    le.setPlaceholderText(le.placeholderText().replace("company.com", "example.com"))

        def modes():
            lw = _LW()
            for i in range(d.mode.count()):
                lw.addItem(d.mode.itemText(i))
            lw.setCurrentRow(max(0, d.mode.findData("bridge")))
            lw.setFixedHeight(lw.sizeHintForRow(0) * lw.count() + 10)
            lw.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            lw.show()
            save_grab(lw, "fb-modes", "channels", width=520)
        step("fb-modes", modes)

        old_host = fbridge.org_host()
        try:
            def org_relay():
                fbridge.set_org_host("")
                dlg = OrgRelayDialog(cert_folder=cert)
                dlg.token_edit.setText("cfat_example_not_a_real_token")
                example_mail(dlg)
                save_grab(dlg, "fb-org-relay", "channels", width=560)
            step("fb-org-relay", org_relay)

            def org_deployed():
                fbridge.set_org_host(D["hosts"]["relay"])
                dlg = OrgRelayDialog(cert_folder=cert)
                dlg._refresh_addr()
                dlg.token_edit.clear()
                dlg.status_lbl.setText(i18n.tr("Relay deployed and active: {host}").format(host=D["hosts"]["relay"]))
                example_mail(dlg)
                save_grab(dlg, "fb-org-deployed", "channels", width=560)
            step("fb-org-deployed", org_deployed)
        finally:
            fbridge.set_org_host(old_host)

        def mailbox_health():
            now_s = w["now_s"]
            with open(os.path.join(cert, "mailbox_state.json"), "w", encoding="utf-8") as f:
                _json.dump({"rel": 3, "mb": True, "host": D["hosts"]["relay"], "at": now_s - 1800, "ok": True,
                            "new": 14, "refused": 0, "bytes": 38000000, "month_puts": 12400}, f)
            st = dict(settings)
            st[hchecks.ORG_RELAY_SETTING] = D["hosts"]["relay"]
            st["biruni/mailbox/on"] = True
            ctx2 = Ctx(get_setting=st.get, cert_folder=cert, photos_folder=w["photos"], now=now_s)
            dlg = HealthDialog(None, ctx_factory=lambda: ctx2)
            save_grab(dlg, "fb-health-mailbox", "channels", width=860)
        step("fb-health-mailbox", mailbox_health)

    # =====================================================================================================
    # ANALYSIS group (desktop): the photos layer, today's work, export, density map, coverage buffer
    # =====================================================================================================
    def shoot_analysis():
        from qgis.core import (QgsColorRampShader, QgsCoordinateTransform, QgsFeature, QgsFillSymbol, QgsGeometry,
                               QgsMapRendererCustomPainterJob, QgsMapSettings, QgsMarkerSymbol, QgsPointXY,
                               QgsProcessingContext, QgsProcessingFeedback, QgsRasterLayer, QgsRasterShader,
                               QgsSingleBandPseudoColorRenderer, QgsVectorLayer)
        from qgis.gui import QgsDualView
        from qgis.PyQt.QtGui import QImage, QPainter

        plugin, d, s = make_dock()
        folder = s["folder"]
        lyr = fd.open_layer(folder, add=True)
        fd.add_records(lyr, s["recs"])
        d.layer = lyr
        W84 = QgsCoordinateReferenceSystem("EPSG:4326")
        UTM = QgsCoordinateReferenceSystem("EPSG:32638")
        to_utm = QgsCoordinateTransform(W84, UTM, QgsProject.instance())

        # ---- the attribute table, with the job and field member columns -----------------------------------
        def layer_table():
            keep = ["taken", "kind", "surveyor", "job_id", "job_item", "accuracy_m"]
            cfg = lyr.attributeTableConfig()
            cols = cfg.columns()
            for c in cols:
                c.hidden = c.name not in keep
            order = {n: i for i, n in enumerate(keep)}
            cols.sort(key=lambda c: order.get(c.name, 99))
            cfg.setColumns(cols)
            lyr.setAttributeTableConfig(cfg)
            canvas = QgsMapCanvas()
            dv = QgsDualView()
            dv.init(lyr, canvas)
            dv.setView(QgsDualView.AttributeTable)
            dv.setAttributeTableConfig(cfg)
            dv.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
            dv.resize(1040, 430)
            dv.show()
            app.processEvents()
            dv.tableView().resizeColumnsToContents()
            app.processEvents()
            hh = dv.tableView().horizontalHeader()
            total = sum(hh.sectionSize(i) for i in range(hh.count()) if not hh.isSectionHidden(i)) + dv.tableView().verticalHeader().width() + 30
            dv.resize(min(1040, total), 430)
            app.processEvents()
            texts = []
            for f in lyr.getFeatures():
                texts += [str(f[n]) for n in keep if f[n] not in (None, "")]
            finish_grab(dv.grab(), "fb-layer-table", "analysis", texts + keep)
            dv.hide()
        step("fb-layer-table", layer_table)

        # ---- today's work and the export, on the team card -------------------------------------------------
        def team_crop(name):
            d._show_team()
            d.team_list.setMaximumHeight(170)
            d.team_list.clearSelection()
            d.team_list.topLevelItem(0).setSelected(True)   # "Export their work" lives in the member box (a row selected)
            body = dock_body(d, 1180, "team")
            card = d.team_list.parentWidget()
            top = d.team_info.mapTo(body, QPoint(0, 0)).y() - 6
            bottoms = [wd.mapTo(body, QPoint(0, wd.height())).y() for wd in (d.team_list, d.today_btn, d.export_surveyor_btn)]
            bottom = max(bottoms) + 6
            left = card.mapTo(body, QPoint(0, 0)).x()
            save_grab(body, name, "analysis", width=None, rect=QRect(left, top, card.width(), bottom - top))

        team_setup(d, s)

        def filter_today():
            d.filter_today(True)
            team_crop("fb-filter-today")
        step("fb-filter-today", filter_today)

        def export_work():
            out_dir_ = os.path.join(work, "Export")
            os.makedirs(out_dir_, exist_ok=True)
            sara = s["by_key"]["sara"]
            res = d.export_surveyor_work(sara["name"], os.path.join(out_dir_, "work.gpkg"))
            n = res["count"] if isinstance(res, dict) else 0
            message_bar_shot(i18n.tr("Exported {n} photos for {who}.").format(n=n, who=sara["name"]), "ok", "fb-export-work", "analysis")
        step("fb-export-work", export_work)
        d.show_all_photos()

        # ---- the two map pictures (no basemap) --------------------------------------------------------------
        def render(layers, ext, name, w=900, h=640):
            ms = QgsMapSettings()
            ms.setLayers(layers)
            ms.setDestinationCrs(UTM)
            ms.setExtent(ext)
            ms.setOutputSize(QSize(w, h))
            ms.setBackgroundColor(QColor("#FFFFFF"))
            img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(QColor("#FFFFFF"))
            p = QPainter(img)
            job = QgsMapRendererCustomPainterJob(ms, p)
            job.start()
            job.waitForFinished()
            p.end()
            finish_grab(QPixmap.fromImage(img), name, "analysis", [])

        def mem_points(label, pts, color, size="2.6"):
            ml = QgsVectorLayer("Point?crs=EPSG:32638", label, "memory")
            feats = []
            for xy in pts:
                f = QgsFeature()
                f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*xy)))
                feats.append(f)
            ml.dataProvider().addFeatures(feats)
            ml.renderer().setSymbol(QgsMarkerSymbol.createSimple(
                {"name": "circle", "color": color, "size": size, "outline_color": "#FFFFFF", "outline_width": "0.3"}))
            return ml

        photo_xy = []
        for r in s["recs"]:
            q = to_utm.transform(QgsPointXY(r["lon"], r["lat"]))
            photo_xy.append((q.x(), q.y()))
        outlet_xy = []
        for o in D["outlets"]:
            q = to_utm.transform(QgsPointXY(o["lon"], o["lat"]))
            outlet_xy.append((q.x(), q.y()))
        from qgis.core import QgsRectangle

        def fit(xy, pad):
            xs = [p[0] for p in xy]
            ys = [p[1] for p in xy]
            ext = QgsRectangle(min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)
            ratio = 900 / 640
            if ext.width() / ext.height() < ratio:
                grow = (ext.height() * ratio - ext.width()) / 2
                ext.setXMinimum(ext.xMinimum() - grow)
                ext.setXMaximum(ext.xMaximum() + grow)
            else:
                grow = (ext.width() / ratio - ext.height()) / 2
                ext.setYMinimum(ext.yMinimum() - grow)
                ext.setYMaximum(ext.yMaximum() + grow)
            return ext

        extent = fit(outlet_xy, 60)

        def density():
            from biruni.algorithms.ss_points import KernelDensity
            pts = mem_points("photos", photo_xy, "#14181D", "1.6")
            out_tif = os.path.join(work, "density.tif")
            alg = KernelDensity().create()
            ctx = QgsProcessingContext()
            fb = QgsProcessingFeedback()
            alg.initAlgorithm({})
            res, ok = alg.run({"INPUT": pts, "METHOD": 0, "OUTPUT": out_tif, "CELL_SIZE": 8.0}, ctx, fb)
            if not ok or not os.path.exists(out_tif):
                raise RuntimeError("density algorithm failed: " + str(res)[:200])
            rl = QgsRasterLayer(out_tif, "density")
            prov = rl.dataProvider()
            mx = prov.bandStatistics(1).maximumValue
            shader = QgsRasterShader()
            ramp = QgsColorRampShader()
            ramp.setColorRampType(QgsColorRampShader.Type.Interpolated)
            ramp.setColorRampItemList([
                QgsColorRampShader.ColorRampItem(0.0, QColor(255, 255, 255, 0)),
                QgsColorRampShader.ColorRampItem(mx * 0.15, QColor(214, 238, 232, 200)),
                QgsColorRampShader.ColorRampItem(mx * 0.45, QColor(94, 190, 170, 230)),
                QgsColorRampShader.ColorRampItem(mx * 0.75, QColor(18, 140, 124, 245)),
                QgsColorRampShader.ColorRampItem(mx, QColor(8, 70, 66, 255))])
            shader.setRasterShaderFunction(ramp)
            rl.setRenderer(QgsSingleBandPseudoColorRenderer(prov, 1, shader))
            render([pts, rl], fit(photo_xy, 140), "fb-density-map")
        step("fb-density-map", density)

        def coverage():
            buf_m = 45.0
            geoms = [QgsGeometry.fromPointXY(QgsPointXY(*xy)).buffer(buf_m, 24) for xy in photo_xy]
            union = QgsGeometry.unaryUnion(geoms)
            bl = QgsVectorLayer("Polygon?crs=EPSG:32638", "coverage", "memory")
            f = QgsFeature()
            f.setGeometry(union)
            bl.dataProvider().addFeatures([f])
            bl.renderer().setSymbol(QgsFillSymbol.createSimple(
                {"color": "18,165,148,70", "outline_color": "#12A594", "outline_width": "0.5"}))
            seen = [xy for xy in outlet_xy if union.contains(QgsGeometry.fromPointXY(QgsPointXY(*xy)))]
            missed = [xy for xy in outlet_xy if xy not in seen]
            render([mem_points("missed", missed, "#D64545", "3.0"), mem_points("seen", seen, "#0E7C6E", "3.0"), bl],
                   extent, "fb-coverage-buffer")
        step("fb-coverage-buffer", coverage)

        # ---- the live dashboard share dialog (the old book's show-dash-share) ------------------------------
        def dash_share():
            from biruni.dashboard import cards as _dcards, dock as _ddock, model as _dmodel, seals as _dseals
            L = lambda ar, en: ar if lang == "ar" else en   # noqa: E731
            proj = QgsProject.instance()
            tmp_dash = os.path.join(work, "dash")
            os.makedirs(tmp_dash, exist_ok=True)
            keep = [proj.readEntry("biruni", k, "")[0] for k in ("dashboards", "dashboard_cards", "dashboard_revoked")]
            try:
                _dcards._TEST_SEED[:] = [b"\x17" * 32]
                _dseals._PATH[:] = [os.path.join(tmp_dash, "seals.sqlite")]
                _dseals._CON.clear()
                d1 = {
                    "id": "d_field",
                    "title": L("متابعة العمل الميداني", "Field work follow-up"),
                    "sources": {"s1": {"filter": "job_id IS NOT NULL"}},
                    "widgets": [
                        {"id": "w1", "type": "kpi", "title": L("إجمالي الصور", "Total photos"), "source": "s1",
                         "measure": {"field": "photo_id"}},
                        {"id": "w2", "type": "bar", "title": L("الصور حسب العضو الميداني", "Photos per field member"),
                         "source": "s1", "group": {"field": "surveyor"}},
                        {"id": "w3", "type": "map", "title": L("خريطة المنافذ", "Outlet map"), "source": "s1"},
                    ],
                    "filters": [{"id": "f_dist", "label": L("الحي", "District"), "field": "district", "layer": "outlets"}],
                }
                d2 = {"id": "d_cov", "title": L("تغطية المنافذ اليومية", "Daily outlet coverage"),
                      "widgets": [{"id": "w4", "type": "kpi", "title": L("نسبة الإنجاز", "Completion")}]}
                _dmodel.save(proj, d1)
                _dmodel.save(proj, d2)
                offs = D["office"]
                _dcards.issue(d1["id"], offs[1]["name"], ["w1", "w2", "w3"], ["owner_phone"],
                              "POLYGON((46.670 24.708, 46.680 24.708, 46.680 24.718, 46.670 24.718, 46.670 24.708))",
                              {"f_dist": [D["districts"][0]]}, days=30, project=proj)
                _dcards.issue(d1["id"], offs[2]["name"], "*", (), days=-2, project=proj)
                dd = _ddock.DashboardDock(PluginStub())
                dd.timer.stop()
                for cb in (dd.on_lan, dd.on_any):
                    cb.blockSignals(True)
                    cb.setChecked(True)
                    cb.blockSignals(False)
                dd.refresh()
                dd.state.setText(i18n.tr("Shared {where}. Viewers now: {n}.").format(
                    where=i18n.tr("on this network") + " + " + i18n.tr("from anywhere"), n=3))
                save_grab(dd.widget(), "fb-dash-share", "analysis", width=460)
            finally:
                for k, v in zip(("dashboards", "dashboard_cards", "dashboard_revoked"), keep):
                    proj.writeEntry("biruni", k, v)
        step("fb-dash-share", dash_share)

    # =====================================================================================================
    # TRACKING group, extra (desktop): the phone GPS panel, QR and receiving (the English book's gps shots)
    # =====================================================================================================
    def shoot_gps():
        import datetime as _dt
        from biruni import tracking
        from biruni.gps.nmea import Fix

        QgsSettings().setValue(tracking.KEY + "mode", "bridge")
        QgsSettings().setValue(tracking.KEY + "detail", "normal")
        QgsSettings().setValue(tracking.KEY + "drive", False)
        plugin = PluginStub()
        td = tracking.TrackingDock(plugin)
        td.refresh_theme()
        td._clock.stop()
        td._dr_timer.stop()

        def qr():
            td.mode.setCurrentIndex(td.mode.findData("bridge"))
            pm = QPixmap()
            pm.loadFromData(qr_png("https://photos.biruni-gis.com/p/#k=%s&m=gps&l=%s" % (
                new_secret(24), "ar" if lang == "ar" else "en"), 5))
            td.qr.setPixmap(pm)
            td._qr_shown(True)
            td.qr_url.setText("photos.biruni-gis.com/p/")
            td.connect_btn.setText(i18n.tr("Disconnect"))
            td.state.setText(i18n.tr("Waiting for the phone…"))
            save_grab(td.mode.parentWidget(), "fb-gps-qr", "tracking", width=420)
        step("fb-gps-qr", qr)

        def receiving():
            fix1 = Fix(time=_dt.datetime.now(_dt.timezone.utc), lat=24.713642, lon=46.675318, alt=612.0,
                       speed_kmh=5.4, course=62.0, hdop=0.8, satellites=11, quality=1, valid=True,
                       sentences={"browser"})
            td.source.is_active = lambda: True
            td._on_fix(fix1)
            td._last_data = _dt.datetime.now()
            td._refresh_clock()
            td._on_link({"via": "direct", "backlog": 0})
            save_grab(td.body, "fb-gps-receiving", "tracking", width=420)
        step("fb-gps-receiving", receiving)
        td.close()

    def shoot_tracking_all():
        shoot_tracking()
        shoot_gps()

    # ---- run ---------------------------------------------------------------------------------------------
    todo = GROUPS if only == "all" else (only,)
    funcs = {"probe": shoot_probe, "tracking": shoot_tracking_all, "jobs": shoot_jobs, "dock": shoot_dock, "drive": shoot_drive, "reports": shoot_reports, "protect": shoot_protect, "channels": shoot_channels, "analysis": shoot_analysis}
    for g in todo:
        if g in funcs:
            step(f"group:{g}", funcs[g])
    update_shots(lang, captured)
    print("DESKTOP DONE", len(captured), "shots", flush=True)


# ---------------------------------------------------------------------------
# Phone worker (QApplication + QWebEngineView)
# ---------------------------------------------------------------------------
def _run_phone(lang, only, platform):
    os.environ["QT_QPA_PLATFORM"] = platform
    os.environ["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --no-sandbox"
    dead_port = free_port()
    os.environ["BIRUNI_BRIDGE_RELAYS"] = f"ws://127.0.0.1:{dead_port}"
    os.environ["BIRUNI_BRIDGE_MQTT"] = f"ws://127.0.0.1:{dead_port}"
    os.environ["BIRUNI_BRIDGE_NTFY"] = f"https://127.0.0.1:{dead_port}/"
    os.environ["BIRUNI_BRIDGE_OWN"] = f"wss://127.0.0.1:{dead_port}/"
    os.environ["BIRUNI_CF_API"] = f"http://127.0.0.1:{dead_port}/"
    settings_dir = tempfile.mkdtemp(prefix="biruni_qgs_")
    os.environ["QGIS_CUSTOM_CONFIG_PATH"] = settings_dir

    sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
    sys.path.insert(0, os.path.join(ROOT, "app", "python"))

    from PyQt6.QtCore import QCoreApplication, Qt, QUrl
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings,
                                       QWebEngineUrlRequestInterceptor)
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    app = QApplication(sys.argv[:1])
    app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if lang == "ar" else Qt.LayoutDirection.LeftToRight)
    if hasattr(app, "styleHints") and hasattr(app.styleHints(), "setColorScheme"):
        app.styleHints().setColorScheme(Qt.ColorScheme.Light)

    from biruni import i18n
    i18n.init("ar" if lang == "ar" else "en_US")
    from biruni.field_photos import bridge, capture as cap, handover, policy, recipients, server as fs
    from biruni.field_photos import capture_templates as ctpl
    for n in ("RELAYS", "LEGACY_RELAYS", "MQTT", "LEGACY_MQTT"):
        setattr(bridge, n, ())
    bridge.NTFY = ""
    bridge.OWN = ""

    from demo_data import DEMO, new_secret
    D = DEMO[lang]
    OUT = out_dir(lang)
    ar_keys = None
    captured = {}
    L = lambda ar, en: ar if lang == "ar" else en   # noqa: E731

    class LocalOnlyInterceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host()
            if host and host not in ("127.0.0.1", "localhost"):
                info.block(True)

    view = QWebEngineView()
    view.setFixedSize(390, 844)
    view.setZoomFactor(1.0)
    view.show()
    S = {"page": None, "profiles": []}

    class QuietPage(QWebEnginePage):
        def javaScriptConsoleMessage(self, level, message, line, source):   # noqa: N802
            if "Content Security Policy" in message or "Uncaught" in message:
                print("phone js:", message[:160], line, flush=True)

    def wait_js(expr, timeout=5.0):
        res, done = [None], [False]

        def cb(val):
            res[0] = val
            done[0] = True
        S["page"].runJavaScript(expr, cb)
        end = time.monotonic() + timeout
        while not done[0] and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
        return res[0]

    def ajs(expr, timeout=15.0):
        wait_js("window.__r=undefined;(async()=>{try{window.__r=JSON.stringify(await (%s))}"
                "catch(e){window.__r=JSON.stringify('error '+e)}})();true" % expr)
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            app.processEvents()
            if wait_js("window.__r!==undefined") is True:
                break
            time.sleep(0.03)
        v = wait_js("window.__r")
        return json.loads(v) if isinstance(v, str) else None

    def settle(n=15):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.02)

    def open_page(html, url, ready_js="document.readyState === 'complete'", timeout=15.0, plain=False, pre_js=None):
        """A fresh private web profile and page (no leftovers from the shot before).
        `pre_js` runs in the page's own world before any page script (the app shots define a fake window.BiruniNative)."""
        prof = QWebEngineProfile(view)
        icpt = LocalOnlyInterceptor()
        prof.setUrlRequestInterceptor(icpt)
        pg = QuietPage(prof, view)
        if pre_js:
            sc = QWebEngineScript()
            sc.setName("fb-pre")
            sc.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
            sc.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
            sc.setRunsOnSubFrames(False)
            sc.setSourceCode(pre_js)
            pg.scripts().insert(sc)
        pg.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
        S["profiles"].append((prof, icpt))
        S["page"] = pg
        view.setPage(pg)
        loaded = []
        pg.loadFinished.connect(loaded.append)
        pg.setHtml(html, QUrl(url))
        end = time.monotonic() + timeout
        while not loaded and time.monotonic() < end:
            app.processEvents()
            time.sleep(0.02)
        end2 = time.monotonic() + 8.0
        while time.monotonic() < end2:
            app.processEvents()
            if wait_js(ready_js):
                break
            time.sleep(0.05)
        settle(30)
        if not plain:
            calm()

    def calm(hide_drive=True):
        """No boot-time banners in a book shot: connected, storage persistent (own shots show those states),
        no scrollbars, and no Drive card unless the shot is about Drive."""
        css = DARK_CSS + "*::-webkit-scrollbar{display:none!important}html,body{overflow-x:hidden!important}"
        if hide_drive:
            css += "#driveCard{display:none!important}"
        # a constructed stylesheet is not an inline style, so the page's strict CSP lets it through
        wait_js("persistRefused=false;if(typeof updatePersistBanner==='function')updatePersistBanner();"
                "status(true,'connected');try{if(typeof fix==='object'&&fix&&$('shotHint'))$('shotHint').textContent=''}catch(e){}"
                "(()=>{try{const sh=new CSSStyleSheet();sh.replaceSync(%s);document.adoptedStyleSheets=[sh]}catch(e){}})();true"
                % json.dumps(css))

    def grab_phone(name, part, hint=""):
        time.sleep(0.32)
        settle(10)
        txt = wait_js("document.body.innerText") or ""
        sheets = wait_js("[...document.querySelectorAll('.sheet:not(.hide)')].map(x=>x.innerText).join('\\n')") or ""
        texts = [ln.strip() for ln in (txt + "\n" + sheets).splitlines() if ln.strip()]
        refuse, odd = text_problems(lang, texts, None, PRODUCT_ALLOW)
        # demo words and codes are fine; what matters is a leftover of the other language
        odd = [o for o in odd if not o.startswith("LATIN IN AR") or re.search(r"[A-Za-z]{3,}\s+[A-Za-z]{3,}", o)]
        for ln in odd:
            print(ln, flush=True)
        log_missing(lang, [f"{name}: {ln}" for ln in odd])
        if refuse:
            raise Refused("; ".join(refuse))
        pm = view.grab()
        out_path = os.path.join(OUT, f"{name}.png")
        pm.save(out_path)
        if os.path.getsize(out_path) < 3000:
            os.remove(out_path)
            raise Refused("image under 3 KB")
        sz = os.path.getsize(out_path)
        print(f"SHOT phone {part} {name}.png {sz}B", flush=True)
        captured[name] = {"part": part, "size": sz, "kind": "phone", "lang": lang}

    def step(name, fn):
        try:
            fn()
        except Refused as e:
            print(f"REFUSED {name}: {e}", flush=True)
            log_uncaptured(lang, name, f"refused: {e}")
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc().strip().splitlines()
            print(f"FAILED {name}: {e}", flush=True)
            log_uncaptured(lang, name, f"failed: {e}")
            log_issue(lang, name, f"{type(e).__name__}: {e} @ {tb[-3].strip() if len(tb) >= 3 else ''}")

    ALL_TEXTS = fs.all_phone_texts()
    RAW_PAGE = bridge.phone_page(ALL_TEXTS)
    PAGE_HTML = bridge.with_csp(RAW_PAGE)
    LCODE = "ar" if lang == "ar" else "en"
    # The page follows the system colour scheme, which Chromium reports as dark for the first page of a process and
    # light for the next ones. The old book's phone shots are dark, so force the page's own dark palette every time.
    _m = re.search(r"@media \(prefers-color-scheme:dark\)\{(:root\{[^}]*\})\}", PAGE_HTML)
    DARK_CSS = (_m.group(1) if _m else "") + ":root{color-scheme:dark}"
    # Book shots are light (printable); set BIRUNI_SHOTS_DARK=1 for the dark palette.
    if os.environ.get("BIRUNI_SHOTS_DARK") != "1":
        _l = re.search(r"(?<!\{):root\{--bg:[^}]*\}", PAGE_HTML)
        DARK_CSS = (_l.group(0) if _l else "") + ":root{color-scheme:light}"

    class Room:
        """A room key + office identity, so that a signed policy can be handed to the page like the office does."""

        def __init__(self):
            self.key = bridge.new_key()
            self.sk, self.pin = bridge.identity(self.key)
            self.room = self.key[:12]
            self.cert = tempfile.mkdtemp(prefix="fb_cert_")
            self.office = handover.HandoverKey(os.path.join(self.cert, "office"))
            self.backup = handover.HandoverKey(os.path.join(self.cert, "backup"))
            recipients.add(os.path.join(self.cert, "office"), self.backup.public, "backup", "Branch",
                           office_pub=self.office.public)
            self.rl = recipients.signed(os.path.join(self.cert, "office"), self.office.public, self.key)

        def url(self, pinned=True):
            u = f"https://photos.biruni-gis.com/p/#k={self.key}&l={LCODE}"
            if pinned:
                u += f"&i={self.pin}&d=1&pk={self.office.public}"
            return u

        def sign(self, seq, mode, hours=(), tz=180, per=None, jobs=None):
            lst = {"v": 1, "seq": seq, "room": self.room, "made": int(time.time()), "mode": mode, "hours": list(hours),
                   "tz": tz, "per": dict(per or {}), "jobs": dict(jobs or {})}
            l_text = policy.canonical(lst)
            ip, sig = recipients.sign_with(self.sk, l_text, prefix=policy.SIGN_PREFIX)
            return {"l": l_text, "ip": ip, "is": sig}

    READY = "!!document.getElementById('go') && !!T && !!T.hero"

    def enter_work(name_text=""):
        wait_js("""
            $('intro').classList.add('hide');
            $('work').classList.remove('hide');
            $('bar').classList.remove('hide');
            started = true;
            fix = {lat: 24.713642, lon: 46.675318, acc: 4.2, alt: 612, heading: 45, t: Date.now()};
            compass = 48;
            $('pos').textContent = '24.713642, 46.675318';
            $('acc').textContent = '± 4 m';
            $('accBar').style.width = '92%';
            $('shot').disabled = false;
            status(true, 'connected');
            true;
        """)
        if name_text:
            nm = json.dumps(name_text, ensure_ascii=False)
            wait_js("$('me').value=%s;keep('biruni-me',%s);true" % (nm, nm))

    # ---- probe -------------------------------------------------------------------------------------------
    def shoot_probe():
        r = Room()
        open_page(PAGE_HTML, r.url(), READY)
        grab_phone("fbp-start", "probe")

    # ---- tracking ----------------------------------------------------------------------------------------
    def tracking_page():
        r = Room()
        open_page(PAGE_HTML, r.url(), READY)
        wait_js("document.body.dataset.x='1';true")
        ajs("""(async()=>{$('me').value=%s;keep('biruni-me',%s);await rlTake(%s);return true})()"""
            % (json.dumps(D["field"][0]["name"], ensure_ascii=False), json.dumps(D["field"][0]["name"], ensure_ascii=False),
               json.dumps(r.rl)))
        enter_work()
        return r

    hours = [[dd, 480, 1020] for dd in (0, 1, 2, 3, 4)]

    def shoot_tracking():
        def consent():
            r = tracking_page()
            ajs("plTake(%s)" % json.dumps(r.sign(10, "5", hours=hours)))
            wait_js("plOpenConsent(false);true")
            grab_phone("fbp-consent", "tracking")
            ajs("recordConsent(true)")
            wait_js("document.getElementById('consSheet').classList.add('hide');window.scrollTo(0,0);true")
            S["room"] = r
        step("fbp-consent", consent)

        def pill():
            r = S.get("room")
            if r is None:
                raise Refused("no room after consent")
            wait_js("plUpdateUi(false);window.scrollTo(0,0);true")
            time.sleep(1.2)   # the page re-checks its link after a policy change; wait, then set the state
            settle(20)
            calm()
            time.sleep(0.3)
            grab_phone("fbp-track-pill", "tracking")
        step("fbp-track-pill", pill)

        def withdraw():
            if S.get("room") is None:
                raise Refused("no room after consent")
            wait_js("$('trkPill').click();true")
            time.sleep(1.0)   # the sheet slides in; do not grab it half way
            settle(20)
            calm()
            time.sleep(0.4)
            grab_phone("fbp-consent-withdraw", "tracking")
            wait_js("document.getElementById('consSheet').classList.add('hide');true")
        step("fbp-consent-withdraw", withdraw)

        def off():
            r = S.get("room")
            if r is None:
                raise Refused("no room after consent")
            ajs("plTake(%s)" % json.dumps(r.sign(11, "off")))
            wait_js("plUpdateUi(false);window.scrollTo(0,0);true")
            time.sleep(1.2)   # the page re-checks its link after a policy change; wait, then set the state
            settle(20)
            calm()
            time.sleep(0.3)
            grab_phone("fbp-track-off", "tracking")
        step("fbp-track-off", off)

    # ---- jobs --------------------------------------------------------------------------------------------
    def jobs_page():
        census, cooler = ctpl.outlet_census_template(), ctpl.asset_audit_template()   # no longer built in: the functions
        jobs = []
        for j in D["jobs"]:
            if j["st"] != "open":
                continue
            o = D["outlets"][j["outlet"] - 1]
            sch = census if j["tpl"] == "outlet_census" else cooler
            f = next(x for x in D["field"] if x["key"] == j["to"])
            jobs.append(cap.new_job(sch, data={"job_no": j["no"], "client": o["name"], "district": o["district"]},
                                    title=o["name"], loc=[o["lon"], o["lat"]], to=f["name"], job_id=j["id"]))
        payload = cap.cap_payload(jobs)
        r = Room()
        open_page(PAGE_HTML, r.url(pinned=False), READY)
        enter_work(D["field"][0]["name"])
        wait_js("setGuide(%s);true" % json.dumps({"v": 2, "items": [], "cap": payload}, ensure_ascii=False))
        settle()
        return payload, census, cooler

    def scroll_to_cap():
        wait_js("document.getElementById('capCard').scrollIntoView({block:'start'});window.scrollBy(0,-8);true")

    def shoot_jobs():
        state = {}
        try:
            payload, census, cooler = jobs_page()
        except Exception as e:  # noqa: BLE001
            raise Refused(f"jobs page did not load: {e}")
        state.update(payload=payload, census=census, cooler=cooler)
        o_type = census["nodes"][0]["q"][1]["choices"]
        cond = cooler["nodes"][0]["q"][2]["choices"]
        act = cooler["nodes"][0]["q"][6]["choices"]
        J = lambda v: json.dumps(v, ensure_ascii=False)   # noqa: E731
        first_inst = ("(nid)=>Object.keys(CAPST.inst).find(k=>CAPST.inst[k].n===nid&&!CAPST.inst[k].del)")

        def pick():
            wait_js("capSelectJob('JW3K7M2P');true")
            scroll_to_cap()
            grab_phone("fbp-job-pick", "jobs")
        step("fbp-job-pick", pick)

        def tree():
            wait_js("""capSelectJob('JW3K7M2P');
              (()=>{const a=(%s)('outlets');window.__o=a;
              CAPST.ans[a+':outlets']={outlet_name:[%s,Date.now()],outlet_type:[%s,Date.now()],outlet_open:[true,Date.now()]};
              CAPST.ph[a+':storefront']=['a1','a2'];capDraw();return true})()""" % (first_inst, J(D["outlets"][13]["name"]), J(o_type[0])))
            scroll_to_cap()
            grab_phone("fbp-job-tree", "jobs")
        step("fbp-job-tree", tree)

        def repeat():
            wait_js("capSelectJob('JW5P2T6S');true")
            wait_js("""(()=>{const n=capSchema().nodes.find(x=>x.id==='assets');
              const a=(%s)('assets');const b=capAdd(n,'');
              CAPST.ans[a+':assets']={asset_tag:['CL-2201',Date.now()],site_name:[%s,Date.now()]};
              CAPST.ans[b+':assets']={asset_tag:['CL-2202',Date.now()],site_name:[%s,Date.now()]};
              CAPST.ph[a+':assets']=['c1','c2'];CAPST.ph[a+':tag_photo']=['t1'];CAPST.ph[a+':outlet_front']=['f1'];capDraw();
              window.__a=a;window.__b=b;return true})()""" % (first_inst, J(D["outlets"][21]["name"]), J(D["outlets"][21]["name"])))
            scroll_to_cap()
            grab_phone("fbp-job-repeat", "jobs")
        step("fbp-job-repeat", repeat)

        def item():
            wait_js("""CAPST.ans[window.__a+':assets']={asset_tag:['CL-2201',Date.now()],site_name:[%s,Date.now()],condition:[%s,Date.now()],
              powered:[true,Date.now()],temp_c:[4,Date.now()],own_share:[70,Date.now()],action:[%s,Date.now()]};
              capDraw();capOpen(window.__a+':assets');true""" % (J(D["outlets"][21]["name"]), J(cond[0]), J(act[0])))
            time.sleep(0.8)   # the sheet slides in
            settle(10)
            grab_phone("fbp-job-item", "jobs")
        step("fbp-job-item", item)

        def skip():
            wait_js("capCloseSheet();capOpen(window.__b+':tag_photo');true")
            reason = D["skip_reason"]
            wait_js("$('capReason').value=%s;true" % json.dumps(reason, ensure_ascii=False))
            grab_phone("fbp-job-skip", "jobs")
            wait_js("capCloseSheet();true")
        step("fbp-job-skip", skip)

        def finish_missing():
            wait_js("capFinish();document.getElementById('toast').classList.remove('show');window.scrollTo(0,0);"
                    "document.getElementById('capMiss').scrollIntoView({block:'center'});true")
            grab_phone("fbp-job-finish-missing", "jobs")
        step("fbp-job-finish-missing", finish_missing)

        def closed():
            wait_js("capSelectJob('JW3K7M2P');true")
            wait_js("""(()=>{const a=(%s)('outlets');
              CAPST.ans[a+':outlets']={outlet_name:[%s,Date.now()],outlet_type:[%s,Date.now()],outlet_open:[true,Date.now()],
              shelf_m:[6.5,Date.now()],cold_drinks:[true,Date.now()]};
              CAPST.ph[a+':storefront']=['a1','a2'];CAPST.ph[a+':outlet_inside']=['b1'];capDraw();
              capFinish();document.getElementById('toast').classList.remove('show');return true})()""" % (first_inst, J(D["outlets"][13]["name"]), J(o_type[0])))
            scroll_to_cap()
            grab_phone("fbp-job-closed", "jobs")
        step("fbp-job-closed", closed)

    # =====================================================================================================
    # DOCK group (phone)
    # =====================================================================================================
    def work_page(pinned=True, name=None, pre_js=None):
        r = Room()
        open_page(PAGE_HTML, r.url(pinned=pinned), READY, pre_js=pre_js)
        enter_work(name or D["field"][0]["name"])
        return r

    def scroll_to(sel, back=8):
        wait_js("(()=>{const e=document.querySelector(%s);if(e){e.scrollIntoView({block:'start'});window.scrollBy(0,-%d)}return true})()"
                % (json.dumps(sel), back))

    def fake_queue(n_wait=0, n_prev=0, sent=0, n_stuck=0):
        """Put small fake photos in the phone's own store, then let the page count them like it does itself."""
        ajs("""(async()=>{const b=new Uint8Array([0xff,0xd8,0xff,0xe0,1,2,3,4,0xff,0xd9]),now=NOW();let k=0;
          const add=async(st,extra)=>{k++;const id='fq'+k;await put(Object.assign({id:id,blob:new Blob([b],{type:'image/jpeg'}),
            meta:{id:id,lat:24.7136,lon:46.6753,t:now-60000*k},t0:now-60000*k,at:now-60000*k,st:st,c:0,room:ROOM},extra||{}))};
          for(let i=0;i<%d;i++)await add(0);for(let i=0;i<%d;i++)await add(0,{prevSent:true});
          for(let i=0;i<%d;i++)await add(9);
          sent=%d;await count();return true})()""" % (n_wait, n_prev, n_stuck, sent))

    def shoot_dock():
        def name_shot():
            work_page()
            scroll_to("#meCard", 6)
            grab_phone("fbp-name", "dock")
        step("fbp-name", name_shot)

        def shoot():
            work_page()
            kinds = json.dumps(D["kinds"], ensure_ascii=False)
            form = json.dumps(fs.clean_form([
                {"label": L("اسم النقطة", "Outlet name"), "type": "text", "req": True},
                {"label": L("الحالة", "Condition"), "type": "choice", "req": True,
                 "choices": [L("جيدة", "Good"), L("تحتاج صيانة", "Needs service"), L("معطلة", "Out of order")]},
                {"label": L("عدد الأرفف", "Shelves"), "type": "integer", "min": 1, "max": 20},
            ]), ensure_ascii=False)
            wait_js("KINDS=%s;FORM=%s;kind=%s;drawKinds();drawForm();true" % (kinds, form, json.dumps(D["kinds"][0], ensure_ascii=False)))
            wait_js("document.querySelector('#kinds button').classList.add('sel');window.scrollTo(0,0);"
                    "document.getElementById('formCard').scrollIntoView({block:'start'});window.scrollBy(0,-70);true")
            grab_phone("fbp-shoot", "dock")
        step("fbp-shoot", shoot)

        def states():
            work_page()
            wait_js("status(false,'connecting');window.scrollTo(0,0);true")
            grab_phone("fbp-states", "dock")
        step("fbp-states", states)

        def counts():
            work_page()
            fake_queue(n_wait=3, sent=14)
            wait_js("(document.querySelector('.stats')||document.body).scrollIntoView({block:'center'});true")
            grab_phone("fbp-counts", "dock")
        step("fbp-counts", counts)

    # =====================================================================================================
    # DRIVE group (phone)
    # =====================================================================================================
    LINK_CSS = ("display:block;width:100%;min-height:44px;margin-top:8px;border:1px solid #0f766e;border-radius:6px;"
                "background:#0f766e;color:#fff;font-weight:600")

    def drive_page():
        r = work_page(pinned=True)
        wait_js("document.body.dataset.drv='1';true")
        if not wait_js("!!document.getElementById('driveCard')"):
            raise Refused("the Drive card did not appear (DRIVE_ON is off in this page)")
        calm(hide_drive=False)
        wait_js("DRV.tag='a1b2c3d4e5f60718';status(true,'connected');true")
        return r

    def drive_state(js_code, name):
        wait_js(js_code)
        settle(10)
        scroll_to("#driveCard", 14)
        grab_phone(name, "drive")

    def shoot_drive():
        def unlinked():
            drive_page()
            # the helper's frame holds one button; the page's policy lets no other document in, so draw the button here
            wait_js("(()=>{const f=DRV.frame;if(f){f.removeAttribute('src');f.style.height='0';const b=document.createElement('button');"
                    "b.textContent='Google Drive';b.style.cssText=%s;f.before(b)}return true})()" % json.dumps(LINK_CSS))
            drive_state("driveSay('unlinked');true", "fbp-drive-unlinked")
        step("fbp-drive-unlinked", unlinked)
        states = [
            ("fbp-drive-pick", "DRV.tok='tok';DRV.exp=Date.now()+3600000;DRV.fold=null;DRV.n=0;"
                               "if(DRV.frame)DRV.frame.style.display='none';driveSay('pick');true;"),
            ("fbp-drive-idle", "DRV.fold={t:DRV.tag,r:'f1',k:1,own:false};DRV.n=5;driveSay('idle');true;"),
            ("fbp-drive-up", "DRV.n=5;driveSay('up');true;"),
            ("fbp-drive-ro", "DRV.fold={t:DRV.tag,r:'f1',k:1,own:false};driveSay('ro');true;"),
            ("fbp-drive-full", "DRV.fold={t:DRV.tag,r:'f1',k:1,own:false};driveSay('full');true;"),
            ("fbp-drive-auth", "DRV.tok='';DRV.exp=0;DRV.w=3;driveSay('auth');"
                               "document.querySelector('.dpop').classList.remove('hide');true;"),
            ("fbp-drive-inapp", "DRV.tok='';DRV.exp=0;document.querySelector('.dpop').classList.add('hide');driveSay('inapp');true;"),
        ]

        def one(nm, js_code):
            def run():
                if S.get("drv") is None or S["drv"] != nm[:0] + "page":
                    drive_page()
                    S["drv"] = "page"
                drive_state(js_code, nm)
            return run
        S["drv"] = None
        for nm, js_code in states:
            step(nm, one(nm, js_code))

    # =====================================================================================================
    # REPORTS group (phone worker: the pages that open in a browser, not in the app)
    # =====================================================================================================
    def shoot_reports():
        dumps = os.path.join(SCRATCH, "dumps", lang)

        def wide(w, h, fn):
            view.setFixedSize(w, h)
            settle(20)
            try:
                fn()
            finally:
                view.setFixedSize(390, 844)
                settle(10)

        def daily():
            p = os.path.join(dumps, "daily_report.html")
            if not os.path.exists(p):
                raise Refused("daily_report.html not built yet: run the reports desktop group first")
            html = open(p, encoding="utf-8").read()

            def go():
                open_page(html, "http://127.0.0.1/daily-report.html", plain=True)
                wait_js("window.scrollTo(0,0);true")
                grab_phone("fb-daily-report", "reports")
            wide(900, 520, go)
        step("fb-daily-report", daily)

        def seal():
            p = os.path.join(dumps, "seal_link.json")
            if not os.path.exists(p):
                raise Refused("seal_link.json not built yet: run the reports desktop group first")
            link = json.load(open(p, encoding="utf-8"))
            frag = link["url"].split("#", 1)[1]
            from biruni.seal import page as _seal_page
            html = _seal_page.public_page()

            def go():
                open_page(html, "http://127.0.0.1/v/#" + frag,
                          "typeof result==='function' && !!T && !!T.ok", plain=True)
                m = re.search(r"(?<!\{):root\{--bg:[^}]*\}", html)
                wait_js("(()=>{try{const sh=new CSSStyleSheet();sh.replaceSync(%s);document.adoptedStyleSheets=[sh]}catch(e){}})();true"
                        % json.dumps((m.group(0) if m else "") + ":root{color-scheme:light}*::-webkit-scrollbar{display:none!important}"))
                wait_js("setLang(%s);result('ok');window.scrollTo(0,0);true" % json.dumps(LCODE))
                grab_phone("fb-seal-verify", "reports")
            wide(520, 940, go)
        step("fb-seal-verify", seal)

    # =====================================================================================================
    # PROTECTION group (phone) and CHANNELS group (phone): states of the phone page
    # =====================================================================================================
    IOS_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
              "Version/17.4 Mobile/15E148 Safari/604.1")
    AND_UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0.0.0 Mobile Safari/537.36")

    def spoof(ua, standalone=False):
        wait_js("Object.defineProperty(navigator,'userAgent',{value:%s,configurable:true});"
                "Object.defineProperty(navigator,'standalone',{value:%s,configurable:true});true"
                % (json.dumps(ua), "true" if standalone else "false"))

    def fake_old(n, days, st=0):
        """n waiting items whose oldest is `days` days old (the page's own banner counts them)."""
        ajs("""(async()=>{const b=new Uint8Array([0xff,0xd8,0xff,0xe0,1,2,3,4,0xff,0xd9]),now=NOW();
          for(let k=1;k<=%d;k++){const id='fo'+k,t=now-%d*86400000-k*60000;
            await put({id:id,blob:new Blob([b],{type:'image/jpeg'}),meta:{id:id,lat:24.7136,lon:46.6753,t:t},t0:t,at:t,st:%d,c:0,room:ROOM})}
          await count();await updateUnsentBanner();return true})()""" % (n, days, st))

    def shoot_protect():
        def ios_gate():
            r = Room()
            open_page(PAGE_HTML, r.url(pinned=True), READY)
            spoof(IOS_UA, False)
            wait_js("checkIosGate();window.scrollTo(0,0);true")
            grab_phone("fbp-ios-gate", "protect")
        step("fbp-ios-gate", ios_gate)

        def ios_paste():
            r = Room()
            open_page(PAGE_HTML, r.url(pinned=True), READY)
            spoof(IOS_UA, True)
            wait_js("keep('biruni-last-link',null);history.replaceState(null,'','/p/');KEYB='';ROOM='';"
                    "checkIosGate();window.scrollTo(0,0);true")
            grab_phone("fbp-ios-paste", "protect")
        step("fbp-ios-paste", ios_paste)

        def android():
            work_page()
            spoof(AND_UA, False)
            wait_js("checkIosGate();const ev=new Event('beforeinstallprompt',{cancelable:true});ev.prompt=async()=>{};"
                    "window.dispatchEvent(ev);window.scrollTo(0,0);true")
            grab_phone("fbp-android-install", "protect")
        step("fbp-android-install", android)

        def eod():
            work_page()
            fake_queue(n_wait=5, sent=9)
            ajs("checkEod(true)")
            grab_phone("fbp-eod", "protect")
        step("fbp-eod", eod)

        def unsent(name, days, st, n):
            def go():
                work_page()
                fake_old(n, days, st)
                wait_js("window.scrollTo(0,0);true")
                grab_phone(name, "protect")
            step(name, go)
        unsent("fbp-unsent-amber", 3, 2, 4)
        unsent("fbp-unsent-red", 6, 9, 5)

        def persist():
            work_page()
            wait_js("navigator.storage.persist=async()=>false;navigator.storage.persisted=async()=>false;true")
            ajs("checkPersist()")
            wait_js("window.scrollTo(0,0);true")
            grab_phone("fbp-persist-warn", "protect")
        step("fbp-persist-warn", persist)

        def quota():
            work_page()
            fake_queue(n_wait=3, sent=4)
            wait_js("navigator.storage.estimate=async()=>({usage:492*1048576,quota:500*1048576});true")
            ajs("checkStorageSpace(2*1048576)")
            wait_js("$('toast').classList.remove('show');window.scrollTo(0,0);true")
            grab_phone("fbp-quota-stop", "protect")
        step("fbp-quota-stop", quota)

        def bfx():
            work_page()
            fake_queue(n_wait=8, sent=3)
            wait_js("window.BIRUNI_NO_AUTODL=true;true")
            ajs("exportBundles()")
            wait_js("$('toast').classList.remove('show');true")
            scroll_to("#exportCard", 14)
            grab_phone("fbp-export-bfx", "protect")
        step("fbp-export-bfx", bfx)

    # =====================================================================================================
    # CHANNELS group (phone)
    # =====================================================================================================
    def shoot_channels():
        def state(name, key, hide_hint=True):
            def go():
                work_page()
                wait_js("status(false,%s);window.scrollTo(0,0);true" % json.dumps(key))
                grab_phone(name, "channels")
            step(name, go)
        state("fbp-relay-mode", "relayMode")
        state("fbp-via", "via")
        state("fbp-pcoff", "pcoff")
        state("fbp-blocked", "blocked")

        def incognito():
            work_page()
            wait_js("setPrivate(true);window.scrollTo(0,0);true")
            grab_phone("fbp-incognito", "channels")
        step("fbp-incognito", incognito)

        def hand(name, role):
            def go():
                work_page()
                fake_queue(n_wait=6, sent=2)
                code = new_secret(420)
                if role == "give":
                    wait_js("HAND={role:'give',got:new Set(),n:0};handOpen();handShow(%s);handText(T.handGive1);true"
                            % json.dumps("BFXo" + code))
                else:
                    wait_js("HAND={role:'take',n:0};handOpen();handText(T.handTake1);"
                            "document.getElementById('handScan').classList.remove('hide');true")
                grab_phone(name, "channels")
            step(name, go)
        hand("fbp-hand-give", "give")
        hand("fbp-hand-take", "take")

    # =====================================================================================================
    # APP group (phone): the same page inside Biruni Field, the Android app (a fake window.BiruniNative answers)
    # =====================================================================================================
    # the app's side of the bridge, as tests/test_phone_native.py fakes it: hello, shiftStart, shiftStop, drain, ack
    FAKE_APP = r"""(()=>{const F={shift:{on:false,paused:false,running:false}};
     window.BiruniNative={onmessage:null,postMessage(s){const m=JSON.parse(s);
      setTimeout(()=>{let r;switch(m.op){
       case 'hello':r={ok:true,api:1,app:'0.1.0',shift:F.shift};break;
       case 'shiftStart':F.shift={on:true,paused:false,running:true,rt:m.rt,sh:m.sh,since:Date.now(),lastFix:Date.now(),mode:m.mode};
        r={ok:true,shift:F.shift,battery:true};break;
       case 'shiftStop':F.shift={on:false,paused:false,running:false};r={ok:true};break;
       case 'shiftPolicy':case 'ack':r={ok:true,n:0};break;
       case 'drain':r={ok:true,items:[]};break;
       case 'driveLink':case 'drivePick':r={ok:true};break;
       default:r={ok:false,err:'op'}}
       if(this.onmessage)this.onmessage({data:JSON.stringify(Object.assign({id:m.id},r))})},5)},
      tick(){this.onmessage({data:JSON.stringify({ev:'tick',queued:0,shift:F.shift})})}}})();"""

    def shift_room(pre_js=None):
        """A tracking-enabled page: a signed policy (every 5 minutes, no hour limits) and the worker's consent."""
        r = Room()
        open_page(PAGE_HTML, r.url(), READY, pre_js=pre_js)
        wait_js("document.body.dataset.x='1';true")
        name = json.dumps(D["field"][0]["name"], ensure_ascii=False)
        ajs("""(async()=>{$('me').value=%s;keep('biruni-me',%s);await rlTake(%s);return true})()""" % (name, name, json.dumps(r.rl)))
        enter_work()
        ajs("plTake(%s)" % json.dumps(r.sign(10, "5")))
        ajs("recordConsent(true)")
        wait_js("document.getElementById('consSheet').classList.add('hide');plUpdateUi(false);window.scrollTo(0,0);true")
        time.sleep(1.2)
        settle(20)
        calm()
        return r

    def shift_card():
        """Scroll the shift card to the top of the screen and check that it is shown."""
        if not wait_js("!!document.getElementById('shiftCard')&&!document.getElementById('shiftCard').classList.contains('hide')"):
            raise Refused("the shift card is hidden (tracking mode does not allow a shift on this page)")
        wait_js("(()=>{const e=document.getElementById('shiftCard');e.scrollIntoView({block:'start'});window.scrollBy(0,-4);return true})()")

    def short_grab(name, height):
        """A phone shot of the top `height` px of the screen only (a card, not the whole page)."""
        view.setFixedSize(390, height)
        settle(20)
        wait_js("(()=>{try{const sh=new CSSStyleSheet();sh.replaceSync('#bar{display:none!important}');"
                "document.adoptedStyleSheets=[...document.adoptedStyleSheets,sh]}catch(e){}return true})()")
        try:
            grab_phone(name, "app")
        finally:
            view.setFixedSize(390, 844)
            settle(10)

    def shoot_app():
        def web_idle():
            shift_room()
            shift_card()
            short_grab("fbp-shift-web", 330)
        step("fbp-shift-web", web_idle)

        def web_on():
            shift_room()
            wait_js("""(()=>{Object.assign(SHIFT,{on:true,sh:'k3Fq9aXb',since:Date.now()-47*60000,n:212,g:2,lastFix:Date.now(),
              interrupted:false,paused:false});const nb=$('shiftNote');nb.textContent=T.shiftCharge||'';nb.classList.remove('hide');
              shiftDraw();return true})()""")
            shift_card()
            short_grab("fbp-shift-on", 330)
        step("fbp-shift-on", web_on)

        def app_on():
            shift_room(FAKE_APP)
            if not wait_js("APP.ok===true"):
                raise Refused("the page did not find the fake app")
            wait_js("document.getElementById('shiftBtn').click();true")
            time.sleep(0.8)
            settle(20)
            wait_js("(()=>{SHIFT.n=212;SHIFT.g=1;SHIFT.since=Date.now()-47*60000;shiftDraw();return true})()")
            shift_card()
            short_grab("fbp-shift-app", 330)
        step("fbp-shift-app", app_on)

        def drive_app():
            work_page(pinned=True, pre_js=FAKE_APP)
            wait_js("document.body.dataset.drv='1';true")
            if not wait_js("!!document.getElementById('driveCard')"):
                raise Refused("the Drive card did not appear (DRIVE_ON is off in this page)")
            if not wait_js("APP.ok===true"):
                raise Refused("the page did not find the fake app")
            calm(hide_drive=False)
            wait_js("DRV.tag='a1b2c3d4e5f60718';status(true,'connected');true")
            wait_js("driveSay('unlinked');true")
            settle(10)
            scroll_to("#driveCard", 6)
            short_grab("fbp-drive-app", 250)
        step("fbp-drive-app", drive_app)

        def drive_return():
            from biruni.field_photos import drive_return as dret
            state = "".join("0123456789abcdef"[(i * 7) % 16] for i in range(32))
            frag = f"access_token=ya29.demo&token_type=Bearer&expires_in=3600&scope=drive.file&state={state}"
            lang_js = "try{localStorage.setItem('biruni-lang',%s)}catch(e){};" % json.dumps(LCODE)
            view.setFixedSize(390, 400)
            settle(20)
            try:
                open_page(dret.return_page(), "https://photos.biruni-gis.com/p/drive/#" + frag,
                          "!!document.getElementById('m')&&document.getElementById('m').textContent.length>0",
                          plain=True, pre_js=lang_js)
                if not wait_js("!document.getElementById('back').classList.contains('hide')"):
                    raise Refused("the return button is not shown")
                wait_js("(()=>{try{const sh=new CSSStyleSheet();sh.replaceSync('*::-webkit-scrollbar{display:none!important}"
                        "html,body{overflow:hidden!important}');document.adoptedStyleSheets=[sh]}catch(e){}return true})()")
                grab_phone("fbp-drive-return", "app")
            finally:
                view.setFixedSize(390, 844)
                settle(10)
        step("fbp-drive-return", drive_return)

    todo = GROUPS if only == "all" else (only,)
    funcs = {"probe": shoot_probe, "tracking": shoot_tracking, "jobs": shoot_jobs, "dock": shoot_dock, "drive": shoot_drive, "reports": shoot_reports, "protect": shoot_protect, "channels": shoot_channels, "app": shoot_app}
    for g in todo:
        if g in funcs:
            step(f"group:{g}", funcs[g])
    update_shots(lang, captured)
    print("PHONE DONE", len(captured), "shots", flush=True)


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Capture screenshots for the Biruni field-data book.")
    ap.add_argument("--lang", choices=["ar", "en"], required=True)
    ap.add_argument("--only", default="all", help=" | ".join(GROUPS) + " | all")
    ap.add_argument("--group", choices=["desktop", "phone", "both"], default="both")
    ap.add_argument("--worker", choices=["desktop", "phone"], help=argparse.SUPPRESS)
    ap.add_argument("--platform", default="offscreen", help=argparse.SUPPRESS)
    args = ap.parse_args()
    if args.only not in GROUPS + ("all",):
        ap.error("--only must be one of " + ", ".join(GROUPS) + ", all")

    if args.worker == "desktop":
        _run_desktop(args.lang, args.only, args.platform)
        return
    if args.worker == "phone":
        _run_phone(args.lang, args.only, args.platform)
        return

    groups = ["desktop", "phone"] if args.group == "both" else [args.group]
    for grp in groups:
        cmd = [sys.executable, os.path.abspath(__file__), "--lang", args.lang, "--worker", grp, "--only", args.only,
               "--platform", args.platform]
        res = subprocess.run(cmd, check=False)
        if res.returncode != 0:
            raise SystemExit(f"{grp} worker failed with code {res.returncode}")


if __name__ == "__main__":
    main()
