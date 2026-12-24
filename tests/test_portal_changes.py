r"""Review 12-24, phase 3 (L11-05, L11-10): a portal change that fails half-way leaves every item openable, and deleting
groups never leaves an item nobody can open.

Run:  engine\bin\python-qgis.bat tests\test_portal_changes.py
"""
import json
import os
import shutil
import stat
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "plugins"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app", "python"))

from biruni import safe_write  # noqa: E402
from biruni.portal import core  # noqa: E402

FAILED = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        FAILED.append(msg)


SEED = bytes(range(32))


def make(n=3):
    work = tempfile.mkdtemp(prefix="biruni_portal_t_")
    folder = os.path.join(work, "portal")
    p = core.Portal.create(folder, "Office", "Owner", seed=SEED)
    g = p.add_group("Survey")
    ids = [p.add_file(data=f"file {i}".encode(), name=f"f{i}.txt", title=f"f{i}", groups=[g])["id"] for i in range(n)]
    return work, folder, p, g, ids


def all_open(folder, ids):
    """Reopened from the disk, every item opens with its own bytes."""
    try:
        q = core.Portal.open(folder, seed=SEED)
        return all(q.read(i) == f"file {n}".encode() for n, i in enumerate(ids))
    except Exception as e:  # noqa: BLE001
        print("   ", type(e).__name__, e)
        return False


def data_path(p, iid):
    return os.path.join(p.folder, json.loads(p.entry(iid)["m"])["file"]["path"])


def fail_writes_of(p, iid):
    """Every write into one item's folder fails, as with a lock or a full disk. -> undo"""
    bad = os.path.normcase(os.path.dirname(data_path(p, iid)))
    real_open, real_small = open, safe_write.write_small

    def guard(path):
        if os.path.normcase(os.path.dirname(os.path.abspath(str(path)))) == bad:
            raise PermissionError("locked by a sync tool")

    def small(path, data):
        guard(path)
        return real_small(path, data)

    def opener(path, mode="r", *a, **k):
        if "w" in mode:
            guard(path)
        return real_open(path, mode, *a, **k)

    core.safe_write.write_small = small
    core.open = opener

    def undo():
        core.safe_write.write_small = real_small
        del core.open

    return undo


# ---- a renewal that stops at the second file ---------------------------------------------------------------------------
for what in ("renew", "remove member"):
    work, folder, p, g, ids = make()
    priv_card = core.C.new_member_key("Sam")[1]
    p.add_member(g, card=priv_card)
    box = core.C.parse_card(priv_card)["box"]
    ver = p.group(g)["ver"]
    undo = fail_writes_of(p, ids[1])
    try:
        p.rotate_group(g) if what == "renew" else p.remove_member(g, box)
        check(False, f"{what}: the failure is reported")
    except core.PortalError as e:
        check("Nothing was changed" in str(e), f"{what}: the failure is reported in words ({e})")
    except Exception as e:  # noqa: BLE001
        check(False, f"{what}: the failure is reported in words ({type(e).__name__}: {e})")
    finally:
        undo()
    check(all_open(folder, ids), f"{what} failed half-way: every item still opens")
    check(p.group(g)["ver"] == ver and len(p.group(g)["members"]) == 2, f"{what}: the open window holds the old state")
    p.add_group("Another")        # a later action must not save a half-done renewal
    check(all_open(folder, ids), f"{what}: and still after the next change")
    names = sorted(f for i in ids for f in os.listdir(os.path.join(folder, "items", i)))
    check(names == ["data.bin"] * 3, f"{what}: no half-written files stay ({names})")
    p.rotate_group(g) if what == "renew" else p.remove_member(g, box)
    check(all_open(folder, ids) and p.group(g)["ver"] == ver + 1, f"{what}: it works when tried again")
    names = [f for i in ids for f in os.listdir(os.path.join(folder, "items", i))]
    check(len(names) == 3, f"{what}: the old sealed files are removed after ({names})")
    out = os.path.join(work, "published")
    p.publish(out)
    check(all_open(out, ids), f"{what}: the published copy opens")
    p.rotate_group(g)
    p.publish(out)
    check(all_open(out, ids) and sum(len(os.listdir(os.path.join(out, "items", i))) for i in ids) == 3,
          f"{what}: publishing again replaces the files there")
    shutil.rmtree(work, ignore_errors=True)

# ---- the index itself cannot be written --------------------------------------------------------------------------------
work, folder, p, g, ids = make(2)
index = os.path.join(folder, core.INDEX)
os.chmod(index, stat.S_IREAD)
for what, fn in (("remove item", lambda: p.remove_item(ids[0])), ("delete group", lambda: p.remove_group(g))):
    try:
        fn()
        check(False, f"{what} with a locked index: reported")
    except core.PortalError:
        check(True, f"{what} with a locked index: reported")
    except Exception as e:  # noqa: BLE001
        check(False, f"{what} with a locked index: reported in words ({type(e).__name__})")
    os.chmod(index, stat.S_IWRITE)
    check(all_open(folder, ids) and len(p.items()) == 2, f"{what} failed: no file was deleted, the list is unchanged")
    os.chmod(index, stat.S_IREAD)
os.chmod(index, stat.S_IWRITE)
shutil.rmtree(work, ignore_errors=True)

# ---- deleting groups ----------------------------------------------------------------------------------------------------
work, folder, p, g1, ids = make(1)
g2 = p.add_group("Municipality")
both = p.add_file(data=b"shared", name="s.txt", title="shared", groups=[g1, g2])["id"]
p.remove_group(g1)
m = json.loads(p.entry(both)["m"])
check(m["groups"] == [g2], f"the item's signed list no longer names the deleted group ({m['groups']})")
q = core.Portal.open(folder, seed=SEED)
rep = core.verify_doc(core.read_doc(folder))
check(q.read(both) == b"shared" and all(i["ok"] for i in rep["items"]), "it still opens and is still signed")
p.remove_group(g2)
check(p.items() == [] and not os.listdir(os.path.join(folder, "items")), "after the last group the item is gone")

# an item left behind by an older version: its manifest names a group that no longer exists
work2, folder2, p2, a, _ids = make(0)
b = p2.add_group("B")
stuck = p2.add_file(data=b"x", name="x.txt", title="x", groups=[a, b])["id"]
p2.index["groups"] = [x for x in p2.index["groups"] if x["id"] != a]
p2.entry(stuck)["keys"].pop(a)
p2.save()
p2.remove_group(b)
check(p2.items() == [], "an item an older version half-removed goes with its last real group")
shutil.rmtree(work, ignore_errors=True)
shutil.rmtree(work2, ignore_errors=True)

print("\n" + ("FAILED %d" % len(FAILED) if FAILED else "ALL PASSED"))
sys.exit(1 if FAILED else 0)
