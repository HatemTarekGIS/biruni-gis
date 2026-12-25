"""Publishing a dashboard through Google Drive, against a fake Google on this PC (never the real one).

The publisher's page (dashboard/pub_dialog.py): sign-in, upload in pieces, sharing, old versions deleted, pause, removal, a new
link, the limits of the day, what the user chose (totals only, a personal column ticked back, a password, an expiry), full storage,
an organisation that forbids links, a lost sign-in. The reader's side, in a browser: one question and one download, the saved
copy, a newer version, a network that Google refuses, a password, an expiry, and copies erased when the dashboard is paused.

Run:  engine\\bin\\python-qgis.bat tests\\test_pubdash_drive.py     (BIRUNI_SHOTS=<folder> to also take pictures of the page)
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
import pubdash_lib as lib  # noqa: E402
from pubdash_lib import G, err  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


# ---- the reader's browser, in a process of its own ------------------------------------------------------------------------
def page_main(base, fake, frag, pw_frag, exp_frag, out_json):
    c = lib.Chrome(420, 800, fake)
    res = {}
    root = base + "d/"
    card = "!document.getElementById('gate').hidden && document.getElementById('gSpin').hidden"
    head = "document.getElementById('gHead').textContent"
    txt = "document.getElementById('gText').textContent"
    title = "document.title"

    def go(f=frag):
        c.go(root + "#" + f)

    def forget():
        c.go(root)
        c.wait("!!document.getElementById('gate')", 10)
        c.js("localStorage.clear()")
        c.js("window.__d=0;(()=>{const r=indexedDB.deleteDatabase('biruni-dash');r.onsuccess=r.onerror=r.onblocked=()=>{window.__d=1}})()")
        c.wait("window.__d===1", 5)
        c.pg.load(c._url("about:blank"))
        c.pump(0.5)

    def kept():
        c.js("window.__n=-1;(()=>{const r=indexedDB.open('biruni-dash',1);r.onupgradeneeded=()=>r.result.createObjectStore('maps',{keyPath:'slot'});"
             "r.onsuccess=()=>{const q=r.result.transaction('maps').objectStore('maps').count();q.onsuccess=()=>{window.__n=q.result;r.result.close()}}})()")
        c.wait("window.__n>=0", 5)
        return c.js("window.__n")

    def age():                                  # as if the saved copy had not been checked for a long time
        c.js("window.__a=0;(()=>{const r=indexedDB.open('biruni-dash',1);r.onsuccess=()=>{const t=r.result.transaction('maps','readwrite'),s=t.objectStore('maps');"
             "s.getAll().onsuccess=e=>{for(const x of e.target.result){x.checked=0;s.put(x)}};t.oncomplete=()=>{r.result.close();window.__a=1}}})()")
        c.wait("window.__a===1", 5)

    def note():
        return c.js("document.getElementById('gNote').hidden?'':document.getElementById('gNoteText').textContent")

    c.ctl("reset")
    forget()
    go()
    res["first"] = c.wait(lib.SHOWN)
    res["first_calls"] = c.ctl("calls")
    res["first_title"] = c.js(title)
    res["kept"] = kept()
    res["widgets"] = c.js("Object.keys(window.BiruniDash.state.widgets).length")
    c.ctl("reset")
    go()
    res["second"] = c.wait(lib.SHOWN)
    c.pump(0.5)
    res["second_calls"] = c.ctl("calls")

    # a newer version: offered, shown on a tap
    c.ctl("v2")
    age()
    go()
    res["offer"] = c.wait("!document.getElementById('gNote').hidden", 20)
    res["still_old"] = c.js(title)
    c.js("document.getElementById('gNoteBtn').click()")
    res["swap"] = c.wait("document.title.startsWith('Survey v2')")
    res["swap_note"] = note()
    # a newer version that waits while the page is closed
    c.ctl("v3")
    age()
    go()
    c.wait("!document.getElementById('gNote').hidden", 20)
    go()
    res["waited"] = c.wait("document.title.startsWith('Survey v3')")
    # the host brings back an old version
    c.ctl("old")
    age()
    go()
    c.wait(lib.SHOWN)
    c.pump(1.5)
    res["old_back"] = c.js(title)
    c.ctl("v3")

    # Google refuses this network
    forget()
    c.ctl("reset")
    c.ctl("block")
    go()
    c.wait(card)
    res["block"] = c.js(txt)
    res["block_dl"] = c.js("document.getElementById('gDl').hidden?'':document.getElementById('gDl').href")
    res["block_calls"] = c.ctl("calls")
    go()
    c.wait(card)
    res["block_reload_calls"] = c.ctl("calls")
    c.js("document.getElementById('gAgain').click()")
    c.pump(3.5)
    c.wait(card)
    res["block_again_calls"] = c.ctl("calls")
    c.ctl("open")
    c.js("document.getElementById('gAgain').click()")
    res["unblocked"] = c.wait(lib.SHOWN, 40)

    # a password: wrong, then right; downloaded once
    forget()
    c.ctl("reset")
    go(pw_frag)
    res["pw_card"] = c.wait("!document.getElementById('gForm').hidden")
    res["pw_head"] = c.js(head)
    c.js("document.getElementById('gPass').value='nope';document.getElementById('gForm').requestSubmit()")
    c.wait("document.getElementById('gText').textContent.length>5 && !document.getElementById('gForm').hidden")
    res["pw_wrong"] = c.js(txt)
    res["pw_wrong_kept"] = kept()
    c.js("document.getElementById('gPass').value='open sesame';document.getElementById('gForm').requestSubmit()")
    res["pw_open"] = c.wait(lib.SHOWN, 40)
    res["pw_calls"] = c.ctl("calls")
    res["pw_kept"] = kept()
    res["pw_saved_text"] = c.js("document.body.innerText.includes('open sesame')")
    go(pw_frag)                                    # from the device: the password is asked again, it was never kept
    res["pw_again"] = c.wait("!document.getElementById('gForm').hidden")

    # an expiry: opens now, is erased once it has passed
    forget()
    c.ctl("mkexp")
    go(exp_frag)
    res["exp_open"] = c.wait(lib.SHOWN)
    res["exp_kept"] = kept()
    c.pump(16.5)
    go(exp_frag)
    c.wait(card)
    res["exp_head"] = c.js(head)
    res["exp_kept_after"] = kept()

    # paused: the page says so and the copy is erased
    forget()
    c.ctl("reset")
    go()
    c.wait(lib.SHOWN)
    res["kept_before"] = kept()
    c.ctl("pause")
    age()
    go()
    c.wait(card)
    res["gone"] = c.js(txt)
    res["gone_kept"] = kept()
    res["gone_title"] = c.js(title)
    c.ctl("resume")
    c.js("document.getElementById('gAgain').click()")
    res["resumed"] = c.wait(lib.SHOWN, 40)
    # reported ones are refused before Google is asked
    c.ctl("reset")
    c.ctl("report")
    forget()
    go()
    c.wait(card)
    res["reported"] = c.js(txt)
    res["reported_calls"] = c.ctl("calls")
    c.ctl("off")
    go()
    c.wait(card)
    res["off"] = c.js(txt)
    c.save(res, out_json)


if len(sys.argv) > 1 and sys.argv[1] == "--page":
    page_main(*sys.argv[2:])

fake = lib.start_google()
os.environ["BIRUNI_PUBMAP_API"] = fake

from qgis.core import QgsApplication, QgsProject, QgsSettings  # noqa: E402
from qgis.PyQt.QtCore import QSettings, Qt  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = root = tempfile.mkdtemp(prefix="pubdash_drive_")
QSettings.setDefaultFormat(QSettings.Format.IniFormat)
QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, root)
app = QgsApplication([], True)
app.initQgis()
app.setOrganizationName("BiruniTest")
app.setApplicationName("pubdashdrive")
check(root.replace("\\", "/").lower() in QgsSettings().fileName().replace("\\", "/").lower(), "settings of the test only")
from biruni import i18n  # noqa: E402
from biruni.dashboard import model, pub_build, pub_dialog, pub_pack, pub_store  # noqa: E402
from biruni.mapservice import core as ms  # noqa: E402
from biruni.pubmap import gdrive, page  # noqa: E402

ms._TEST_SEED.append(b"\x05" * 32)
gdrive.RETRY = (0.01, 0.01)
prj = QgsProject.instance()
zones, parcels = lib.make_layers(prj)
D = lib.make_dashboard(model, zones, parcels)
D["private"] = {"s1": ["owner_name", "phone"]}
D["title"] = "Survey"
model.save(prj, D)
app.processEvents()


class Plugin:
    pass


class Dlg(pub_dialog.PublishPage):
    said, asked, answer = [], [], True

    def _tell(self, text, quiet=False):
        self.said.append(text)
        self._say("danger", text)

    def _ask(self, text):
        self.asked.append(text)
        return self.answer

    def _open_browser(self, url):
        """Stands for the sign-in page (its own test: test_pubmap_signin.py): posts the answer to this PC."""
        G.pages.append(url)
        _page, _, frag = url.partition("#")
        q = dict(urllib.parse.parse_qsl(frag))
        home = f"http://127.0.0.1:{q['port']}/"

        def post(path="", **f):
            try:
                return urllib.request.urlopen(home + path, urllib.parse.urlencode(f).encode(), timeout=10).status
            except urllib.error.HTTPError as e:
                return e.code

        def go():
            G.junk = [post(state="0" * 32, token="evil"), post(token="evil")]
            if G.mode in ("deny", "noscope"):
                post(state=q["state"], error={"deny": "denied", "noscope": "scope"}[G.mode])
                return
            G.n += 1
            G.access.add(f"tok{G.n}")
            post(state=q["state"], token=f"tok{G.n}", seconds="3599")
        threading.Thread(target=go, daemon=True).start()


def said():
    r = " | ".join(Dlg.said)
    Dlg.said.clear()
    return r


def fresh():
    return Dlg(Plugin(), "d_pub")


d = fresh()
d.show()
check(d.minimumWidth() >= 860 and d.minimumHeight() >= 520, "the page asks for 860 x 520 at least")
check([b for b in d.findChildren(pub_dialog.QPushButton) if b.autoDefault() or b.isDefault()] == [d.ok], "Enter publishes, nothing else")
got = []
d.closed.connect(lambda: got.append(1))
d.back.click()
check(got == [1], "Back says so with `closed`")
tops = [d.tree.topLevelItem(i) for i in range(d.tree.topLevelItemCount())]
cols = {c.data(0, pub_dialog.ROLE): c for t in tops for c in (t.child(k) for k in range(t.childCount()))}
check(set(cols) == {"district", "status", "area", "day", "owner_name", "phone", "crew"} and cols["owner_name"].checkState(0) == Qt.CheckState.Unchecked
      and cols["owner_name"].data(0, pub_dialog.ROLE + 1) and d.include() == [], "the columns are listed, the personal ones are not ticked")
check("Left out" in d.out_title.text() and "personal" in d.out_list.text(), "and the widgets that need them are said to be left out")
check(d.publish() is None and "Save the project" in said() and not G.calls, "a project that was never saved is not published")
prj.setFileName(os.path.join(root, "p.qgz"))

G.mode = "deny"
check(d.publish() is None and "permission" in said() and not G.files, "permission refused at Google: nothing is uploaded")
G.mode = "noscope"
check(d.publish() is None and "not ticked" in said() and not G.files, "the box was not ticked: said so")
G.mode = "org"
check(d.publish() is None and "does not allow sharing" in said() and not G.files and not d.item["file"], "the organisation forbids links: the new file is deleted again")
G.mode = ""

gdrive.CHUNK, G.max_piece = 256 * 16, 0
d.title.setText("Survey")
link = d.publish()
check(link and not said(), "published")
fid = d.item["file"]
F = G.files[fid]
check(f"#f={fid}&k=" in link and d.link == link and not d.result_box.isHidden(), "one link, with the file's address in it")
check(F["name"].startswith("biruni-dash-") and F["name"].endswith(".bdash") and "Survey" not in json.dumps({k: v for k, v in F.items() if k != "data"})
      and b"Survey" not in F["data"], "Google sees a name that says nothing and encrypted content")
check(G.max_piece <= 4096 < len(F["data"]), "uploaded in pieces")
check({"role": "reader", "type": "anyone", "allowFileDiscovery": False} in G.forms and G.perms[fid] == ["anyoneWithLink"], "shared by link, read only, not searchable")
check(all(u.startswith("https://drive.biruni-gis.com/desktop/#port=") for u in G.pages) and G.junk == [404] * 2, "the sign-in goes through Biruni's page; an answer that is not its own is ignored")
check("tok" not in open(QgsSettings().fileName(), encoding="utf-8").read(), "the permission is not written on this computer")
idx, parts = pub_pack.unpack_dashboard(F["data"], d.item["key"], d.item["pub"][:32])
check(idx["mode"] == "rows" and idx["title"] == "Survey" and "SECRET" not in json.dumps(parts["xf.json.gz"].hex()), "the file is what was chosen: every row, no personal column")
st = pub_store.load("d_pub")
check(st["id"] == d.item["id"] and st["rev"] == d.item["rev"] and st["file"] == fid and st["state"] == "live" and st["key"] == d.item["key"], "the key and the file are kept for the next version")
check("tok" not in open(QgsSettings().fileName(), encoding="utf-8").read() and d.item["key"].hex() not in open(QgsSettings().fileName(), encoding="utf-8").read(),
      "the key is not written in the clear")

check(d.publish() is None and "moment ago" in said(), "two publishes in a minute are refused")
d.item["pubs"] = [time.time() - 4000] * 30
check(d.publish() is None and "30" in said(), "thirty a day")
d.item["pubs"] = []
v1 = dict(F)
d.title.setText("Survey v2")
gdrive.Drive._memory["until"] = 0                # an hour later
check(d.publish() == link and G.revs[fid] == [G.files[fid]["rev"]], "the next version: same link, the old version deleted from Drive")
v2 = dict(G.files[fid])
d.item["pubs"] = []
G.keep_revs = True
d.title.setText("Survey v3")
check(d.publish() == link and "30 days" in d.banner.text(), "an old version that Drive keeps is reported")
G.keep_revs = False
v3 = dict(G.files[fid])
revs = [pub_pack.read_header(v["data"])["rev"] for v in (v1, v2, v3)]
check(revs[0] < revs[1] < revs[2], f"the version numbers grow {revs}")

# what the user chooses
d.item["pubs"] = []
d.mode.set_current("totals")
d._on_mode()
d.title.setText("Survey totals")
check("Counts and sums only" in d.mode_note.text() and "table" in d.out_list.text().lower(), "totals only: the note, and the tables of rows are left out")
check(d.publish() == link, "published as totals only")
idx, parts = pub_pack.unpack_dashboard(G.files[fid]["data"], d.item["key"], d.item["pub"][:32])
check(idx["mode"] == "totals" and idx["k"] == 5 and "src" not in json.loads(__import__("gzip").decompress(parts["xf.json.gz"])), "the file is totals only: no rows in it")
d.item["pubs"] = []
d.mode.set_current("rows")
d._on_mode()
own = cols["owner_name"]
d.tree.blockSignals(False)
for i in range(d.tree.topLevelItemCount()):
    for k in range(d.tree.topLevelItem(i).childCount()):
        c = d.tree.topLevelItem(i).child(k)
        if c.data(0, pub_dialog.ROLE) == "owner_name":
            c.setCheckState(0, Qt.CheckState.Checked)
check(d.include() == [model.private_key("s1", "owner_name")] and "Personal columns chosen: 1" in d.warn.text() and d.warn.isVisible(), "a personal column ticked back: the page warns")
d.password.setText("open sesame")
d.days.set_current("7")
d.title.setText("Survey with owners")
check(d.publish() == link, "published with the personal column, a password and an expiry")
idx, parts = pub_pack.unpack_dashboard(G.files[fid]["data"], d.item["key"], d.item["pub"][:32], "open sesame")
check("SECRET-OWNER-7" in __import__("gzip").decompress(parts["xf.json.gz"]).decode() and 6 * 86400 < idx["exp"] - time.time() <= 7 * 86400, "the column, the password and the expiry are in the file")
check(model.get(prj, "d_pub")["private"] == {"s1": ["phone"]}, "the column is no longer on the dashboard's list of private columns")
st = pub_store.load("d_pub")
check(st["password"] == "open sesame" and st["include"] == [model.private_key("s1", "owner_name")] and st["days"] == 7 and st["mode"] == "rows", "what was chosen is kept for the next time, the password protected")
# back to the plain file for the reader's tests
d.password.setText("")
d.days.set_current("0")
d.item["pubs"] = []
d.title.setText("Survey v3")
d.publish()
v3 = dict(G.files[fid])

# troubles while publishing
d.item["pubs"] = []
rev = d.item["rev"]
G.trouble[:] = [(lambda m, p: p.startswith("/upload"), err(403, "storageQuotaExceeded"))]
check(d.publish() is None and "full" in said() and d.item["state"] == "live" and G.files[fid]["rev"] == v3["rev"], "a full Drive: said so, the old version stays online")
check(pub_store.load("d_pub")["rev"] == rev + 1, "a number that was tried is not used again")
G.trouble[:] = [(lambda m, p: m == "PUT", err(503, "backendError"))] * 2
check(d.publish() == link and not said(), "a busy Google is tried again")
d.item["pubs"] = []
G.access.clear()
check(d.publish() == link and not said(), "a lost sign-in asks for a new one and goes on")
d.item["pubs"] = []
d2 = fresh()
check(d2.link == link and not d2.result_box.isHidden() and d2.item["file"] == fid, "the page shows the published dashboard when it opens again")
d2.pause_or_resume()
check(G.perms[fid] == [] and d2.item["state"] == "paused" and pub_store.load("d_pub")["state"] == "paused", "paused: the link is closed at Google")
check("Nobody is counted" in " ".join(n.text() for n in d2.notes) and "10 minutes" in " ".join(n.text() for n in d2.notes), "the page says that nobody is counted, and how fast a pause works")
d2.pause_or_resume()
check(G.perms[fid] and d2.item["state"] == "live", "resumed")

# ---- the reader ----
site = os.path.join(root, "site")
page.write_site(site)
check("https://www.googleapis.com" in page.headers_file() and "AIza" not in open(os.path.join(site, "build.sh")).read(), "the policy names Google's file service; no key in the site's sources")


def conf(**kw):
    lib.write_config(site, fake, **kw)
    return {}


def use(v):
    def go():
        G.files[fid] = dict(v)
        return {}
    return go


def setmode(m):
    def go():
        G.mode = m
        return {}
    return go


def calls():
    return [k for k, _r in G.calls]


# other files for the reader: a password, an expiry
KP, KE = bytes(range(40, 72)), bytes(range(80, 112))
SEED = b"\x05" * 32
pw_blob = pub_build.build(D, KP, SEED, "d_pw", 1, project=prj, password="open sesame", title="Secret Survey")["data"]
ex_parts = pub_pack.unpack_dashboard(pub_build.build(D, KE, SEED, "d_ex", 1, project=prj, title="Short lived")["data"], KE)[1]


def mkexp():                                      # a file that stops opening 15 seconds from now
    G.files["file-that-expires"] = {"data": pub_pack.pack_dashboard(ex_parts, {"v": 1, "title": "Short lived", "mode": "rows", "k": 0}, KE, SEED, "ef" * 16, 1,
                                                                    exp=time.time() + 15), "rev": "r1"}
    return {}


for name, blob in (("file-with-password", pw_blob), ("file-that-expires", b"")):
    G.files[name] = {"data": blob, "rev": "r1", "name": "biruni-dash-x.bdash"}
    G.perms[name] = ["anyoneWithLink"]
pub = d.item["pub"]
G.ctl = {"mkexp": mkexp, "reset": lambda: G.calls.clear() or {}, "calls": calls, "v2": use(v2), "v3": use(v3), "old": use(dict(v1, rev="odd")),
         "block": setmode("block"), "open": setmode(""), "busy": setmode("busy"),
         "pause": lambda: G.perms.update({fid: []}) or setmode("")(), "resume": lambda: G.perms.update({fid: ["anyoneWithLink"]}) or {},
         "report": lambda: conf(blocked=[hashlib.sha256(fid.encode()).hexdigest()]), "off": lambda: conf(driveEnabled=False)}
conf()
use(v1)()
G.mode = ""
ws = lib.start_site(site, {"HEADERS": page.HEADERS, "DRIVE": page.DRIVE}, fake)
out = os.path.join(root, "page.json")
base = f"http://localhost:{ws.server_port}/"
pr = subprocess.run([sys.executable, os.path.abspath(__file__), "--page", base, fake, link.split("#")[1],
                     pub_pack.link(KP, pub, "file-with-password").split("#")[1], pub_pack.link(KE, pub, "file-that-expires").split("#")[1], out],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
R = json.load(open(out, encoding="utf-8")) if os.path.exists(out) else {}
if not R:
    print(pr.stdout[-3000:], pr.stderr[-3000:])
print(json.dumps(R, ensure_ascii=False, indent=1)[:3000])
T = json.load(open(os.path.join(page.WEB, "d", "texts.json"), encoding="utf-8"))["en"]
g = R.get
check(g("first") and g("first_calls") == ["meta", "media"] and g("kept") == 1 and (g("first_title") or "").startswith("Survey"), "the link alone opens the dashboard: one question, one download")
check(g("second") and g("second_calls") == [], "opened again soon after: from the device, Google is not asked")
check(g("offer") and (g("still_old") or "").startswith("Survey") and "v2" not in g("still_old") and g("swap"), "a newer version is offered and shown on a tap")
check(g("swap_note") == "", "once shown, the offer goes away")
check(g("waited"), "a version that arrived before the page was closed shows next time")
check((g("old_back") or "").startswith("Survey v3"), "an old version from the host never replaces a newer one")
check(g("block") == T["netblock"] and (g("block_dl") or "").startswith("https://drive.google.com/uc?"), "a refused network: plain words and a download by hand")
check(g("block_calls") == ["meta", "media"], "a refusal is never retried")
check((g("block_reload_calls") or []).count("media") == 1, "opening the page again does not knock again")
check((g("block_again_calls") or []).count("media") == 2 and g("unblocked"), "a tap tries once; another network opens the dashboard")
check(g("pw_card") and g("pw_head") == T["pw_h"], "a password is asked for")
check(g("pw_wrong") == T["wrongpw"] and g("pw_wrong_kept") == 0, "a wrong one is told, and nothing is kept")
check(g("pw_open") and g("pw_calls") == ["meta", "media"] and g("pw_kept") == 1, "the right one opens it; the file was downloaded once")
check(g("pw_again"), "the password is asked again from the device copy: it is never kept in the browser")
check(g("exp_open") and g("exp_kept") == 1 and g("exp_head") == T["expired_h"] and g("exp_kept_after") == 0, "an expired dashboard stops opening and its copy is erased")
check(g("kept_before") == 1 and g("gone") == T["gone"] and g("gone_kept") == 0 and g("gone_title") == "Biruni GIS", "paused: the copy on the device is erased")
check(g("resumed"), "resumed: it opens again")
check(g("reported") == T["gone"] and g("reported_calls") == [], "a reported dashboard is refused before Google is asked")
check(g("off") == T["needfile"], "with Drive switched off the page asks for the file")
check(g("logs") == [], "nothing blocked by the page's policy")
check(all(not ref or ref.rstrip("/") == f"http://localhost:{ws.server_port}" for k, ref in G.calls if k in ("meta", "media")), "the link's key never reaches Google")

# ---- the end of a dashboard ----
Dlg.answer = False
d2.new_link()
check(fid in G.files and d2.item["file"] == fid, "a new link: the question can be refused")
Dlg.answer = True
G.trouble[:] = [(lambda m, p: m == "DELETE", err(500, "x"))] * 3
d2.new_link()
check(fid in G.files and d2.item["file"] == fid and said(), "Google did not delete it: the page keeps its record")
oldkey = d2.item["key"]
d2.new_link()
check(fid not in G.files and not d2.item["file"] and d2.item["key"] != oldkey, "a new link closes the old one")
d2.item["pubs"] = []
link2 = d2.publish()
check(link2 and link2 != link, "and publishes under another")
del G.files[d2.item["file"]]
d2.item["pubs"] = []
link3 = d2.publish()
check(link3 not in (None, link2) and "not found" in Dlg.asked[-1], "a file deleted by hand in Drive: offers a new link")
d2.remove()
check(not [k for k in G.files if k.startswith("file-0")] and not pub_store.load("d_pub")["file"] and d2.result_box.isHidden(), "removed for good")
d2.sign_out()
check(not gdrive.Drive.signed_in() and gdrive.Drive._memory is None, "signed out")
d2.save_file(os.path.join(root, "x.bdash"), quiet=True)
check(os.path.getsize(os.path.join(root, "x.bdash")) > 500 and "#f=" not in d2.link and "#k=" in d2.link and not d2.folder_btn.isHidden(), "or saved as a file instead, with a link that carries no Drive address")
check(pub_pack.unpack_dashboard(open(os.path.join(root, "x.bdash"), "rb").read(), d2.item["key"], d2.item["pub"][:32])[0]["rev"] == d2.item["rev"], "the saved file opens with its link")

SHOTS = os.environ.get("BIRUNI_SHOTS", "")
if SHOTS:
    from qgis.PyQt.QtGui import QFont
    from qgis.PyQt.QtWidgets import QMainWindow

    from biruni.theme import ThemeManager

    app.setFont(QFont("Segoe UI", 9))
    mw = QMainWindow()
    th = ThemeManager(mw)

    class Themed:
        theme = th

    strings = json.load(open(os.path.join(HERE, "data", "strings", "pubdash.json"), encoding="utf-8"))
    pub_store.forget("d_pub")
    for lang, mode in (("ar", "light"), ("ar", "dark"), ("en", "light")):
        i18n.init(lang)
        if lang != "en":
            i18n._strings.update(strings.get(lang) or {})
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft if lang == "ar" else Qt.LayoutDirection.LeftToRight)
        th.set_mode(mode)
        for step in ("before", "after"):
            w = Dlg(Themed(), "d_pub", mw)
            w.resize(980, 700)
            if step == "after":
                w.item["pubs"] = []
                w.title.setText("Survey")
                w.mode.set_current("rows")
                w._on_mode()
                w.password.setText("open sesame")
                w.publish()
                w.item["pubs"] = []
                gdrive.Drive._memory["until"] = 0
            w.show()
            app.processEvents()
            w.grab().save(os.path.join(SHOTS, f"pub_{lang}_{mode}_{step}.png"))
            if mode == "dark" and step == "after":                       # switched while open
                th.set_mode("light")
                app.processEvents()
                w.grab().save(os.path.join(SHOTS, "pub_live_switch.png"))
                th.set_mode("dark")
            w.shutdown()
            w.close()
            pub_store.forget("d_pub") if step == "after" else None
print("\nFAILED: " + "; ".join(failures) if failures else "\nALL PASSED", flush=True)
sys.stdout.flush()
os._exit(1 if failures else 0)
