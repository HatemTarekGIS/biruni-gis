r"""What the office keeps of a photo (review 12-24): a torn line swallows no record (L08-3), answers arrive even where
the form is not known (L08-2), and "Unknown" is nobody's name (L05-3).

Run:  engine\bin\python-qgis.bat tests\test_office_records.py
"""
import os
import shutil
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))
sys.path.insert(0, HERE)

from qgis.core import QgsApplication, QgsProject  # noqa: E402

app = QgsApplication([], True)
app.initQgis()

from biruni.field_photos import dock as fd  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from office_panel import map_dock  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp(prefix="biruni-records-")
NOW = 1_763_370_000_000
FORM = [{"name": "poles", "label": "Poles", "type": "integer"}, {"name": "state", "label": "State", "type": "choice",
        "choices": ["good", "bad"]}, {"name": "lit", "label": "Lit", "type": "yesno"}]


def jpg(i):
    return b"\xff\xd8\xff\xe0" + bytes([i % 256]) * 600


def meta(i, name="", dev="", **more):
    return {"id": f"photo-{i:05d}", "t": NOW + i * 60_000, "lat": 24.7 + i / 1000, "lon": 46.7, "surveyor": name,
            "device_id": dev, **more}


# ---- L08-3
for log, first, second in ((fs.LOG_NAME, 1, 2),):
    folder = os.path.join(work, "torn")
    st = fs.PhotoStore(folder)
    st.save(meta(first), jpg(first))
    with open(os.path.join(folder, log), "ab") as f:
        f.write(b'{"id": "photo-torn", "lat": 24.')
    st = fs.PhotoStore(folder)
    st.save(meta(second), jpg(second))
    ids = {r["id"] for r in fs.read_log(folder)}
    check(ids == {"photo-00001", "photo-00002"}, f"the photo after a torn line is in the log ({sorted(ids)})")
with open(os.path.join(folder, fs.LOG_NAME), "ab") as f:      # as an older version left it: two on one line
    f.write(b'{"id": "photo-torn", "lat": 24.{"id": "photo-old01", "photo": "x.jpg", "lat": 1, "lon": 2}\n')
check("photo-old01" in {r["id"] for r in fs.read_log(folder)},
      "a record an older version glued to a torn line is found")
led = st.ledger
with open(led.path, "ab") as f:
    f.write(b'{"id":"x","pla')
led.mark("item-after", "office", sha="ab")
check("item-after" in type(led)(folder).records, "the copies ledger too")

# a disk that fills between the picture and its line
if hasattr(fs, "append_line"):
    real, fs.append_line = fs.append_line, lambda *_a, **_k: (_
                                                              for _ in ()).throw(OSError(28, "No space left on device"))
    try:
        st.save(meta(3), jpg(3))
        check(False, "a photo without its line is not said to be here")
    except OSError:
        left = [n for _b, _d, ns in os.walk(folder) for n in ns if n.endswith((".jpg", ".part"))]
        check(len(left) == 2 and "photo-00003" not in st.records,
              f"nothing of a refused photo stays behind ({len(left)} pictures)")
    fs.append_line = real
    check(st.save(meta(3), jpg(3))[1] is True, "and it is taken when it comes again")

# ---- L08-2
folder = os.path.join(work, "answers")
answers = {"poles": 7, "state": "good", "lit": False, "bad name!": "x", "gone": "from an older form"}
bare = fs.PhotoStore(folder)          # a backup PC, or a pack opened while nothing is received
rec, _new = bare.save(meta(10, "Ali", "devAAAA1", f=answers), jpg(10))
again = {r["id"]: r for r in fs.PhotoStore(folder, FORM).records.values()}["photo-00010"]
check(again["fields"] == {"poles": 7, "state": "good", "lit": False},
      f"the answers are there when the form is ({again['fields']})")
check("bad name!" not in again.get("f_raw", {}) and again.get("f_raw", {}).get("gone") == "from an older form",
      "an answer to a removed question is kept, a bad name is not")
flood = {f"q{i}": "x" * 9000 for i in range(5000)}
rec, _new = bare.save(meta(11, "Ali", "devAAAA1", f=flood), jpg(11))
check(len(rec.get("f_raw", {"": 0})) <= 30 and all(len(str(v)) <= 250 for v in rec.get("f_raw", {}).values()),
      "within bounds")
bare.save(meta(12, "Ali", "devAAAA1"), jpg(12))         # kept by an older version: no answers at all
full = fs.PhotoStore(folder, FORM)
told = []
full.on_answers = told.append
rec, new = full.save(meta(12, "Ali", "devAAAA1", f=answers), jpg(12))
check(not new and rec["fields"].get("poles") == 7 and len(told) == 1,
      f"a second delivery brings the missing answers ({rec['fields']})")
full.save(meta(12, "Ali", "devAAAA1", f=dict(answers, poles=99)), jpg(12))
check(full.records["photo-00012"]["fields"].get("poles") == 7, "and changes none that is there")
check(fs.PhotoStore(folder, FORM).records["photo-00012"]["fields"].get("poles") == 7, "also after a restart")
lyr = fd.open_layer(folder)
old = [dict(r, fields={}) for r in fs.read_log(folder)]
for r in old:
    r.pop("f_raw", None)
fd.form_columns(lyr, full.form, old)
fd.add_records(lyr, old)
recs = fs.read_log(folder)
if hasattr(fs, "known_answers"):
    for r in recs:
        fs.known_answers(full.form, r)
fd.add_records(lyr, recs)
rows = {f["photo_id"]: f["poles"] for f in lyr.getFeatures()}
check(rows.get("photo-00010") == 7, f"a photo already on the map gets its answers ({rows})")

# ---- L05-3
folder = os.path.join(work, "names")
st = fs.PhotoStore(folder)
for i, dev in enumerate(("devAAAA1", "devBBBB1", "devCCCC1", "")):
    st.save(meta(20 + i, "", dev), jpg(20 + i))
st.save(meta(30, "Ali", "devAAAA1"), jpg(30))
st.save(meta(31, "Aly", "devDDDD1"), jpg(31))
d = map_dock(type("S", (), {"store": st, "stop": lambda self: None})())
d.layer = fd.open_layer(folder)
fd.add_records(d.layer, list(st.records.values()))
d._photo_records = {r["id"]: r for r in st.records.values()}
row = next(r for r in d._surveyor_rows(include_disk=True) if r["device_id"] == "devBBBB1")
expr = d.filter_by_surveyor(row)
check(d.layer.featureCount() == 1, f"only this nameless phone's photos are shown ({d.layer.featureCount()}: {expr})")
d.filter_by_surveyor("name:Unknown")
check(d.layer.featureCount() == 1, f"nobody's photos: those without a device ({d.layer.featureCount()})")
out = d.export_surveyor_work(row, os.path.join(work, "out.csv"))
check(out["count"] == 1, f"only theirs are exported, past the filter ({out['count']})")
n = d.unify_surveyor_name("Ahmed", device_id="devBBBB1", old_names=row["names"] | {row["name"]})
d.show_all_photos()
names = {f["photo_id"]: f["surveyor"] for f in d.layer.getFeatures()}
kept = {r["id"]: r["surveyor"] for r in fs.read_log(folder)}
check(n == 1 and [k for k, v in names.items() if v == "Ahmed"] == ["photo-00021"],
      f"one phone gets the name, not all ({names})")
check([k for k, v in kept.items() if v == "Ahmed"] == ["photo-00021"], "in the log as well")
n = d.unify_surveyor_name("Ali", old_names={"Ali", "Aly"})
check(n == 2, f"two spellings of a real name still become one ({n})")

print("\nFAILED: %d" % len(failures) if failures else "\nALL PASSED", flush=True)
d.server = None
QgsProject.instance().clear()
shutil.rmtree(work, ignore_errors=True)
os._exit(1 if failures else 0)
