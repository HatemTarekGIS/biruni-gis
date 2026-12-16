"""«Verify a File»: each kind of file is recognised by what it carries, and the only check that fits runs by itself."""
import json
import os
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
from biruni.ui_kit import testing  # noqa: E402

testing.boot("ar")
from biruni import verify_file as vf  # noqa: E402
from biruni.seal import core as seal  # noqa: E402

check, done = testing.checker()
plugin = testing.FakePlugin("dark" if "dark" in sys.argv else "light")
root = tempfile.mkdtemp()


def put(name, body=b"{}"):
    p = os.path.join(root, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(body)
    return p


def js(name, d):
    return put(name, json.dumps(d).encode())


check(vf.detect(js("a.biruni-proof.json", {"kind": "biruni-fingerprint"})) == ["certificate"], "a delivery certificate")
check(vf.detect(js("b.json", {"kind": "biruni-area-proof"})) == ["area"], "an area proof")
check(vf.detect(js("c.json", {"kind": "biruni-totals"})) == ["totals"], "a totals proof")
check(vf.detect(js("d.geojson", {"type": "FeatureCollection", "features": []})) == ["mark"], "a layer: whose copy")
check(vf.detect(js("odd.json", ["kind"])) == ["mark"], "a JSON list does not break it")
check(vf.detect(put("bad.json", b"\xff\xfe{")) == ["mark"], "nor a damaged JSON")
check(vf.detect(js("e.json", {"kind": ["x"]})) == ["mark"], "nor a kind that is not text")
pdf = put("plan.pdf", b"%PDF")
check(vf.detect(pdf) == [], "a plain file carries nothing")
put("plan.pdf.ots", b"x")
check(vf.detect(pdf) == ["stamp"] and vf.detect(pdf + ".ots") == ["stamp"], "a date stamp, from the file or from the stamp")
gp = os.path.join(root, "share #1 100%.gpkg")
db = sqlite3.connect(gp)
db.execute("CREATE TABLE biruni_shared(a)")
db.commit()
db.close()
check(vf.detect(gp) == ["shared", "mark"], "a copy with hidden fields, also with # and % in its name")
put("svc/manifest.json")
put("svc/manifest.sig", b"x")
check(vf.detect(os.path.join(root, "svc")) == ["service"] == vf.detect(os.path.join(root, "svc", "manifest.json")),
      "a map service folder, or its manifest")
check(vf.detect("https://example.org/map/") == ["service"], "an address, without touching the network")
check(vf.detect("") == [] == vf.detect(os.path.join(root, "nothing.gpkg")), "nothing chosen, or a missing file")

# the seal is told in the window itself
doc = put("deed.pdf", b"%PDF-1")
put("deed.pdf" + seal.SEAL_EXT, b"not a seal")
check(vf.detect(doc) == ["seal"], "a seal beside the file")
dlg = vf.open_ui(plugin)
check(dlg.look(doc) == ["seal"] and dlg.out.text() == vf.tr("No readable Biruni seal for this file."),
      "the only check that fits runs by itself, and a false seal is told")
check("color" in dlg.out.styleSheet(), "a bad answer has its colour")
alone = put("alone.pdf" + seal.SEAL_EXT, b"x")
dlg.look(alone)
check(dlg.out.text() == vf.tr("The sealed file itself is not beside its seal: put the two together and try "
                                "again."), "a seal without its file says so")
dlg.look(os.path.join(root, "none.pdf"))
check(dlg.out.text() == vf.tr("This file or folder does not exist."), "a missing file says so")
js("two.geojson", {"type": "FeatureCollection", "features": []})
put("two.geojson.ots", b"x")
check(dlg.look('"' + os.path.join(root, "two.geojson") + '"') == ["stamp", "mark"] and dlg.checks.count() == 2
      and dlg.out.isHidden(), "two checks fit: both are offered, none runs by itself")
testing.pump(80)
shot = os.environ.get("SHOT")
if shot:
    testing.grab(dlg, shot)
check(vf.open_ui(plugin) is dlg, "one window, not a new one each time")
vf.close_ui(plugin)
check(plugin._verify_dialog is None, "it goes with the plugin")
testing.gc_storm()
sys.exit(done())
