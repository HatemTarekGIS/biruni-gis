"""Field-photo archive faults from the review of 2026-12-24 (L03-10, L03-29 to L03-32).

Run:  engine\\bin\\python-qgis.bat tests\\test_sweep_archive.py
"""
import glob
import hashlib
import json
import os
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], True)
app.initQgis()

from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402

from biruni.field_photos import archive as arch  # noqa: E402
from biruni.field_photos import archive_drive as ad  # noqa: E402
from biruni.field_photos import capture_templates as ct  # noqa: E402
from biruni.field_photos import copies  # noqa: E402
from biruni.field_photos import server as fs  # noqa: E402
from biruni.seal import core as seal_core  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


def jpeg(shade):
    img = QImage(320, 240, QImage.Format.Format_RGB32)
    img.fill(QColor(shade, 80, 120))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPG", 90)
    return bytes(ba)


seal_core.set_office("Office")
work = tempfile.mkdtemp(prefix="biruni_sweep_arch_")


def office(name, data, title="Tower of Mr Client"):
    store = fs.PhotoStore(os.path.join(work, name))
    job = store.jobs.create(ct.building_template(), data=data, title=title, loc=[46.6, 24.6], to="x", job_id="J" + name)
    for n, key in enumerate((":front", ":entrance"), 1):
        raw = jpeg(n * 40)
        store.save({"id": f"ph-{name}-{n}", "lat": 24.6, "lon": 46.6, "acc": 3.0, "t": 1763620000000 + n, "surveyor": "s",
                    "by": "s", "device_id": "d", "note": "", "cap": {"j": job["id"], "k": key, "pl": key, "ch": []}},
                   raw, ssha=hashlib.sha256(raw).hexdigest())
    return store, job


# ---- L03-10: a copy on the photos' own disk is not a second copy ------------------------------------------------------
store, job = office("one", {"job_no": "BLD 7", "client": "Client"})
res = arch.build_job_archive(store.jobs, job["id"])
check(store.ledger.non_mailbox_count("ph-one-1") == 1,
      f"the archive inside the photo folder adds no copy: {store.ledger.get('ph-one-1')['places']}")
again = copies.CopyLedger(store.folder)
check(again.non_mailbox_count("ph-one-1") == 1 and again.receipt_info("ph-one-1")[0] == 1, "... after reading it again too")
ad.archive_job_to_drive(store.jobs, job["id"], res, target=os.path.join(work, "plain"), fmt="folder", level="original",
                        ledger=store.ledger)
check(store.ledger.non_mailbox_count("ph-one-1") == 1, "a plain folder on the same disk adds none either")
real = copies.different_volume
ad.different_volume = arch.different_volume = lambda a, b: True
arch.build_job_archive(store.jobs, job["id"], ledger=store.ledger)
ad.archive_job_to_drive(store.jobs, job["id"], res, target=os.path.join(work, "other"), fmt="folder", level="original",
                        ledger=store.ledger)
check(store.ledger.non_mailbox_count("ph-one-1") == 3, "on another disk each counts")
ad.different_volume = arch.different_volume = real
old = os.path.join(work, "oldledger")
os.makedirs(old)
with open(os.path.join(old, copies.LEDGER_NAME), "w", encoding="utf-8") as f:
    f.write('{"id": "z", "sha": "a", "places": {"office": 1, "archive": 2, "gdrive": 3}}\n')
check(copies.CopyLedger(old).non_mailbox_count("z") == 3, "an earlier ledger counts as it did")

# ---- L03-29 / L03-30: the encrypted ZIP shows job codes only, and the seal stays beside its report --------------------
pw = ad.generate_password()
out = ad.archive_job_to_drive(store.jobs, job["id"], res, target=os.path.join(work, "aes"), fmt="aes", level="original",
                              ledger=store.ledger, password=pw)
got = ad.read_aes_zip(out["target_path"], pw)
code = "BLD-7"
hidden = [n for n in got if not (n.startswith(code) or n.endswith("biruni-job.json") or n.endswith("biruni-files.json")
                                  or n == "names.json")]
check(out["ok"] and not hidden and all(n.isascii() for n in got), f"only job codes show: {sorted(got)}")
seals = [n for n in got if ".seal" in n]
check(bool(seals) and f"{code}.pdf" in got and all(n.startswith(code + ".pdf.") for n in seals),
      f"the seal files follow their report: {seals}")
x = os.path.join(work, "x")
os.makedirs(x)
for n, data in got.items():
    with open(os.path.join(x, n), "wb") as f:
        f.write(data)
check(seal_core.check_file(os.path.join(x, f"{code}.pdf"))[0] == seal_core.UNCHANGED, "... and the seal checks out")
names = json.loads(got.get("names.json", b"{}"))
check(any(v.endswith(".jpg") and "/" in v for v in names.values()), "the names inside say which photo is which")

store2, job2 = office("two", {"client": "Secret Client"})
res2 = arch.build_job_archive(store2.jobs, job2["id"])
out2 = ad.archive_job_to_drive(store2.jobs, job2["id"], res2, target=os.path.join(work, "aes2"), fmt="aes",
                               level="original", ledger=store2.ledger, password=pw)
check("Tower" not in os.path.basename(out2["target_path"]) and "Jtwo" in os.path.basename(out2["target_path"]),
      f"without a job number the ZIP is named by the job id: {os.path.basename(out2['target_path'])}")

# ---- L03-31: cut-short copies ------------------------------------------------------------------------------------------
left = tempfile.mkdtemp(prefix="biruni_drive_")
os.utime(left, (time.time() - 3 * 86400,) * 2)
fresh = tempfile.mkdtemp(prefix="biruni_drive_")
ad.set_config(enabled=True, target=os.path.join(work, "hook"), fmt="folder", level="original")
running, most = [], []
real_copy = ad._copy_items


def slow(*a):
    running.append(1)
    most.append(len(running))
    time.sleep(0.5)
    try:
        return real_copy(*a)
    finally:
        running.pop()


ad._copy_items = slow
ad.schedule_after_archive(store.jobs, job["id"], res)
ad.schedule_after_archive(store.jobs, job["id"], res)
app.aboutToQuit.emit()
check(not [t for t in ad._THREADS if t.is_alive()], "closing waits for the copy")
ad.wait_all()
ad._copy_items = real_copy
check(max(most) == 1, "two copies of one job do not write at once")
check(not os.path.isdir(left) and os.path.isdir(fresh), "an old working folder is cleared, a new one is left")
os.rmdir(fresh)

# ---- L03-32: renamed sections and jobs ---------------------------------------------------------------------------------
store3, job3 = office("three", {"job_no": "R-1", "client": "c"})
first = arch.build_job_archive(store3.jobs, job3["id"])
before = {p["id"]: p["archive_path"] for p in first["photos"]}
schema = json.loads(json.dumps(store3.jobs.get(job3["id"])["schema"]))
schema["nodes"][0]["label"] = "Renamed section"
real_clean = arch.clean_schema
arch.clean_schema = lambda s: real_clean(schema)
second = arch.build_job_archive(store3.jobs, job3["id"])
arch.clean_schema = real_clean
after = {p["id"]: p["archive_path"] for p in second["photos"]}
moved = [i for i in before if os.path.dirname(before[i]) != os.path.dirname(after[i])]
check(bool(moved) and all(os.path.isfile(after[i]) and not os.path.exists(before[i]) for i in moved),
      "a renamed section takes its photos with it")
check(len(glob.glob(os.path.join(second["job_dir"], "**", "*.jpg"), recursive=True)) == 2, "no photo twice")
check(all(os.listdir(os.path.dirname(before[i])) for i in moved if os.path.isdir(os.path.dirname(before[i]))),
      "no empty folder of the old name is left")
store3.jobs.get(job3["id"])["title"] = "Another title"
real_get = store3.jobs.get
store3.jobs.get = lambda j: dict(real_get(j), title="Another title")
third = arch.build_job_archive(store3.jobs, job3["id"])
store3.jobs.get = real_get
check(third["job_dir"] != second["job_dir"] and os.path.isdir(second["job_dir"])
      and third["older_folders"] == [os.path.basename(second["job_dir"])]
      and any(os.path.basename(second["job_dir"]) in t for t, _w in arch.archive_notes(third)),
      "a renamed job says where its earlier folder is")

print("ALL PASSED" if not failures else f"FAILED: {len(failures)}")
sys.exit(1 if failures else 0)
