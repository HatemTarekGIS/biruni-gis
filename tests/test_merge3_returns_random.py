r"""Random sequences of returns of one Diwan copy: columns added on either side or renamed here, questions left for
later and answered from the record, copy and paste. The oracle below knows nothing of the engine: for every cell it
keeps the value last agreed with the copy.

* copy == agreed: nothing is expected. copy != agreed and here == agreed: the copy's value arrives by itself.
  Both changed and differ: asked, with the value of now, until it is taken or refused; then it is agreed.
* Every question the engine asks must be one the oracle expects, and every one it expects must be asked.
* A feature keeps its identity (here: its place); a pasted one is new.

Run:  engine\bin\python-qgis.bat tests\test_merge3_returns_random.py   [first seed] [seconds]
"""
import os
import random
import shutil
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, work, diwan_file, edit_copy, ogr  # noqa

from biruni.merge3 import record  # noqa: E402
from biruni.merge3.model import NEW, OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

COUNT = 10
GONE = "gone"


def x_of(i):
    return 500000 + i * 10


class World:
    def __init__(self, seed):
        self.rnd = random.Random(seed)
        self.ext = self.rnd.choice((".gpkg", ".gpkg", ".gpkg", ".geojson"))
        self.path = diwan_file(f"rand{seed}", ogr.wkbPoint,
                               [(f"POINT({x_of(i)} 2700000)", {"n": i, "owner": f"o{i}", "kind": f"k{i}"})
                                for i in range(COUNT)],
                               (("n", ogr.OFTInteger), ("owner", ogr.OFTString), ("kind", ogr.OFTString)))
        self.copy = os.path.join(work, f"rand{seed}_copy{self.ext}")
        road.export(self.path, "t", self.copy)
        self.owner = "owner"                              # its name here
        self.here = {i: {"owner": f"o{i}", "kind": f"k{i}"} for i in range(COUNT)}     # {x slot: values}
        self.there = {i: dict(v) for i, v in self.here.items()}                        # the copy: {slot: values}
        self.agreed = {i: dict(v) for i, v in self.here.items()}
        self.sent = set(range(COUNT))                     # slots the copy and the file share
        self.column_here = False                          # "remark" exists here
        self.column_there = False
        self.refused = None                               # {slot: value} of the column refused
        self.waiting = {}                                 # {(slot, column): value that waits}
        self.maybe, self.at_plan = set(), set(range(COUNT))
        self.column_waits = None                          # {slot: value} of the column that waits
        self.just_renamed = False                         # until a return has seen the new name
        self.next = COUNT
        self.born = set()                                 # pasted in the copy, not yet brought
        self.ident = {}                                   # {pasted slot: the slot whose id it carries}
        self.deleted_there = set()
        self.log = []
        self.n = 0

    def value(self):
        self.n += 1
        return f"v{self.n}"

    # -- what people do --------------------------------------------------------------------------------------------
    def in_file(self, path, slot, fn):
        def go(lyr):
            for f in list(lyr):
                if round(f.GetGeometryRef().GetX()) == x_of(slot):
                    fn(lyr, f)
        edit_copy(path, go)

    def set_field(self, path, slot, name, value):
        def go(lyr):            # GeoJSON keeps no column without a value: made and filled at once
            if lyr.GetLayerDefn().GetFieldIndex(name) < 0:
                lyr.CreateField(ogr.FieldDefn(name, ogr.OFTString))
            for f in list(lyr):
                if round(f.GetGeometryRef().GetX()) == x_of(slot):
                    f.SetField(name, value)
                    lyr.SetFeature(f)
        edit_copy(path, go)

    def add_column(self, path):
        def go(lyr):
            if lyr.GetLayerDefn().GetFieldIndex("remark") < 0:
                lyr.CreateField(ogr.FieldDefn("remark", ogr.OFTString))
        edit_copy(path, go)

    def colleague(self):
        r = self.rnd
        for _ in range(r.randint(1, 4)):
            act = r.choice(("set", "set", "set", "remark", "remark", "paste", "delete"))
            alive = sorted(self.there)
            slot = r.choice(alive)
            if act == "set":
                name = r.choice(("owner", "kind"))
                v = r.choice((self.value(), self.value(), self.here.get(slot, {}).get(name) or self.value()))
                self.set_field(self.copy, slot, name, v)
                self.there[slot][name] = v
            elif act == "remark":
                self.column_there = True
                v = self.value()
                self.set_field(self.copy, slot, "remark", v)
                self.there[slot]["remark"] = v
            elif act == "paste" and self.ext == ".gpkg":
                new, self.next = self.next, self.next + 1

                def go(lyr, f, new=new):
                    g = ogr.Feature(lyr.GetLayerDefn())
                    g.SetFrom(f)
                    g.SetFID(-1)
                    g.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({x_of(new)} 2700000)"))
                    lyr.CreateFeature(g)
                self.in_file(self.copy, slot, go)
                self.there[new] = dict(self.there[slot])
                self.born.add(new)
                self.ident[new] = self.ident.get(slot, slot)
            elif act == "delete" and len(self.deleted_there) < 2 and slot in self.sent \
                    and self.there[slot] == self.agreed.get(slot) and (slot, "*") not in self.waiting \
                    and slot not in self.ident and slot not in self.ident.values():     # pasted or copied from: asked
                # only a row the colleague never changed: its deletion is then judged by what happened here
                self.in_file(self.copy, slot, lambda lyr, f: lyr.DeleteFeature(f.GetFID()))
                del self.there[slot]
                self.deleted_there.add(slot)
            self.log.append(("there", act, slot))

    def office(self):
        r = self.rnd
        for _ in range(r.randint(0, 3)):
            act = r.choice(("set", "set", "set", "set", "column", "remark", "rename", "delete"))
            alive = sorted(self.here)
            if not alive:
                return
            slot = r.choice(alive)
            if act == "set":
                name = r.choice(("owner", "kind"))
                if self.just_renamed:           # the new name is recognised by the values it still holds
                    name = "kind"
                v = self.value()
                self.set_field(self.path, slot, self.owner if name == "owner" else name, v)
                self.here[slot][name] = v
            elif act == "column" and not self.column_here:
                self.add_column(self.path)
                self.column_here = True
            elif act == "remark" and self.column_here:
                v = self.value()
                self.set_field(self.path, slot, "remark", v)
                self.here[slot]["remark"] = v
            elif act == "rename" and self.owner == "owner":
                sent = [i for i in self.here if i in self.sent]
                same = sum(self.here[i]["owner"] == self.agreed[i]["owner"] for i in sent)
                if not sent or same < 0.85 * len(sent) or any(c == "owner" for _s, c in self.waiting):
                    continue
                edit_copy(self.path, lambda lyr: lyr.AlterFieldDefn(
                    lyr.GetLayerDefn().GetFieldIndex("owner"), ogr.FieldDefn("holder", ogr.OFTString),
                    ogr.ALTER_NAME_FLAG))
                self.owner = "holder"
                self.just_renamed = True
            elif act == "delete" and len(self.here) > COUNT - 2 and slot in self.sent:
                self.in_file(self.path, slot, lambda lyr, f: lyr.DeleteFeature(f.GetFID()))
                del self.here[slot]
            self.log.append(("here", act, slot))

    # -- what the file holds -----------------------------------------------------------------------------------------
    def read(self):
        ds = ogr.Open(self.path)
        lyr = ds.GetLayerByName("t")
        out, columns = {}, [lyr.GetLayerDefn().GetFieldDefn(i).GetName() for i in range(lyr.GetLayerDefn().GetFieldCount())]
        for f in lyr:
            slot = (round(f.GetGeometryRef().GetX()) - 500000) // 10
            row = {"owner" if c == self.owner else c: (f.GetField(c) if f.IsFieldSetAndNotNull(c) else None)
                   for c in columns if c != "n"}
            assert slot not in out, f"two features at place {slot}"
            out[slot] = row
        ds = None
        return out, columns

    def compare(self, where):
        got, columns = self.read()
        check_(self, ("remark" in columns) == self.column_here, f"{where}: remark column here: {columns}")
        want = {s: dict(v, **({"remark": v.get("remark")} if self.column_here else {})) for s, v in self.here.items()}
        check_(self, got == want, f"{where}: the file differs: "
               + str({s: (got.get(s), want.get(s)) for s in set(got) | set(want) if got.get(s) != want.get(s)}))

    # -- a return ----------------------------------------------------------------------------------------------------
    def expect_return(self):
        """What the oracle expects: (the set of questions, what happens by itself)."""
        asked = set()
        self.maybe = set()      # deleted in the copy; here an empty cell stands against a value refused earlier
        self.at_plan = set(self.here) | self.born
        for s in sorted(self.there):
            if s in self.born:
                continue
            if s not in self.sent:
                continue
            c, a = self.there[s], self.agreed[s]
            if s not in self.here:
                if any(c.get(k) != a.get(k) for k in self.followed()):
                    asked.add((s, "*"))
                continue
            for k in ("owner", "kind", "remark"):
                if k == "remark" and not self.column_here:
                    continue
                if c.get(k) == a.get(k):
                    continue
                o = self.here[s].get(k)
                if o == c.get(k):
                    a[k] = c.get(k)
                elif o == a.get(k):
                    self.here[s][k] = c.get(k)
                    a[k] = c.get(k)
                else:
                    asked.add((s, k))
        for s in sorted(self.deleted_there):
            if s not in self.sent:
                continue
            if s not in self.here:
                self.sent.discard(s)
            elif "remark" in self.followed() and self.here[s].get("remark") is None and self.agreed[s].get("remark") \
                    and all(self.here[s].get(k) == self.agreed[s].get(k) for k in ("owner", "kind")):
                self.maybe.add((s, "*"))     # asking and deleting are both right
            elif all(self.here[s].get(k) == self.agreed[s].get(k) for k in self.followed()
                     if k != "remark" or self.here[s].get(k) is not None):      # an empty new cell is no change
                del self.here[s]
                self.sent.discard(s)
            else:
                asked.add((s, "*"))
        offered = False
        if self.column_there and not self.column_here:
            values = {s: v["remark"] for s, v in self.there.items()      # a feature deleted here has no cell
                      if v.get("remark") and not (s in self.sent and s not in self.here)}
            offered = any(self.refused is None or self.refused.get(s) != v for s, v in values.items())
            if offered:
                asked.add(("column", "remark"))
        return asked

    def followed(self):
        """A column that is not here (yet) has no say about a deleted or a kept feature."""
        # a column only this side has (the copy never had it) is nothing the copy can speak about
        # (GeoJSON keeps no column without a value: once the last one is gone the copy says nothing about it)
        return ("owner", "kind", "remark") if self.column_here and self.column_there and self.copy_has("remark") \
            else ("owner", "kind")

    def copy_has(self, name):
        ds = ogr.Open(self.copy)
        found = ds.GetLayer(0).GetLayerDefn().GetFieldIndex(name) >= 0
        ds = None
        return found

    def settle(self, key, choice):
        """One question answered (``choice`` None: left)."""
        s, k = key
        if s == "column":
            if choice == THEIRS:
                self.column_here = True
                for slot, v in self.there.items():
                    if slot in self.here:
                        self.here[slot]["remark"] = v.get("remark")
                        self.agreed.setdefault(slot, {})["remark"] = v.get("remark")
            elif choice == OURS:
                # (a feature that was not here to be shown keeps the refusal it had before)
                self.refused = {**(self.refused or {}),
                                **{slot: v["remark"] for slot, v in self.there.items()
                                   if v.get("remark") and (slot in self.at_plan or slot not in self.sent)}}
                for slot, v in self.there.items():
                    if v.get("remark") and slot in self.agreed and (slot in self.at_plan or slot not in self.sent):
                        self.agreed[slot]["remark"] = v["remark"]
            else:           # offered again and left: the latest word is "later", an earlier refusal is over
                self.refused = None
                for slot, v in self.agreed.items():
                    if slot in self.here:       # of a feature deleted here nothing new was shown
                        v.pop("remark", None)
            return
        value = self.waiting[key]
        if choice is None:
            return
        if k == "*":
            if value == GONE:                   # deleted in the copy
                if choice == THEIRS:
                    self.here.pop(s, None)
                self.sent.discard(s)
            else:                               # deleted here, changed in the copy
                if choice == THEIRS:
                    self.here[s] = {n: value.get(n) for n in ("owner", "kind")}
                    if self.column_here:
                        self.here[s]["remark"] = value.get("remark")
                self.agreed[s] = dict(value)
                if not self.column_here and choice == THEIRS:   # put back without a cell: nothing is agreed about it
                    # (kept deleted: the whole feature of the copy was turned down, this value with it)
                    self.agreed[s].pop("remark", None)
        else:
            if choice == THEIRS and s in self.here:
                self.here[s][k] = value
            self.agreed[s][k] = value
        del self.waiting[key]

    def bring(self):
        where = f"return {len(self.log)}"
        plan = road.plan_return(self.path, "t", self.copy, work)
        asked = self.expect_return()
        got, qids = {}, {}
        for g in plan.groups():
            for row in plan.rows(g.like, 0, g.count):
                if g.kind == "NEW_COLUMN":
                    got[("column", "remark")] = row
                    continue
                if g.kind == "NOT_IN_COPY" and row.choice == THEIRS:
                    continue                    # ticked for deletion: the oracle deletes it itself
                _b, ours, theirs = plan.shapes(row.key)
                wkb = ours or theirs or _b
                g2 = ogr.CreateGeometryFromWkb(wkb)
                slot = (round(g2.GetX()) - 500000) // 10
                name = "owner" if row.field == self.owner else row.field
                got[(slot, name or "*")] = row
        asked |= set(got) & self.maybe
        for s, _k in self.maybe - set(got):
            del self.here[s]
            self.sent.discard(s)
        if not check_(self, set(got) == asked, f"{where}: asked {sorted(map(str, got))}, expected {sorted(map(str, asked))}; "
                      + str([(k, r.kind, r.base if k[1] != "*" else "", r.ours if k[1] != "*" else "",
                              getattr(r.theirs, 'a', r.theirs), getattr(r.base, 'a', r.base), self.agreed.get(k[0])) for k, r in got.items()
                             if k not in asked])):
            plan.close()
            return False
        # a waiting question is what the newest copy says
        for key in [k for k in self.waiting if k not in asked]:
            del self.waiting[key]
        for key in asked:
            if key[0] == "column":
                continue
            s, k = key
            if k == "*":
                self.waiting[key] = GONE if s in self.deleted_there else dict(self.there[s])
            else:
                self.waiting[key] = self.there[s].get(k)
        for key in sorted(asked, key=str):
            choice = self.rnd.choice((THEIRS, OURS, None))
            row = got[key]
            if choice:
                plan.answer(choice, qids=[row.qid])
            qids[key] = choice
        applied = road.apply_return(self.path, "t", plan, "me")
        plan.close()
        check_(self, not applied.warnings, f"{where}: {applied.warnings}")
        # features pasted in the copy are new ones, with what the copy holds
        for s in sorted(self.born):
            self.here[s] = {n: self.there[s].get(n) for n in ("owner", "kind")}
            if self.column_here:
                self.here[s]["remark"] = self.there[s].get("remark")
            self.agreed[s] = dict(self.there[s])
            if not self.column_here:
                self.agreed[s].pop("remark", None)
            self.sent.add(s)
        self.born.clear()
        self.just_renamed = False
        column = qids.pop(("column", "remark"), "not asked")
        for key, choice in qids.items():
            self.settle(key, choice)
        if column != "not asked" or self.column_here:     # here now: each value is asked about by itself
            self.column_waits = {s: v["remark"] for s, v in self.there.items() if v.get("remark")} \
                if column is None else None
        if column != "not asked":
            self.settle(("column", "remark"), column)
        self.log.append(("bring", {str(k): v for k, v in qids.items()}, column))
        self.compare(where)
        return True

    def column_cells(self):
        """The values of a waiting column that still have somewhere to go."""
        cells = self.column_waits or {}
        for s, v in list(cells.items()):
            if self.column_here and s in self.here and self.here[s].get("remark") == v:
                self.agreed.setdefault(s, {})["remark"] = v
                del cells[s]
        return {s: v for s, v in cells.items() if s in self.here}

    def answer_later(self):
        """From "What came back"."""
        if not record.waiting_count(self.path):
            check_(self, not self.waiting and not self.column_cells(),
                   f"nothing waits in the record but the oracle has {self.waiting}, column {self.column_waits}")
            return
        where = f"answering {len(self.log)}"
        self.at_plan = set(self.here) | self.born       # what the waiting column can still be answered for
        plan = record.waiting_plan(self.path, "t", "diwan", work)
        got = {}
        for g in plan.groups():
            for row in plan.rows(g.like, 0, g.count):
                if g.kind == "NEW_COLUMN":
                    got[("column", "remark")] = row
                    continue
                _b, ours, theirs = plan.shapes(row.key)
                g2 = ogr.CreateGeometryFromWkb(ours or theirs or _b)
                slot = (round(g2.GetX()) - 500000) // 10
                name = "owner" if row.field == self.owner else row.field
                key = (slot, name or "*")
                got.setdefault(key, row)
        expected = set()
        for (s, k), value in list(self.waiting.items()):
            if k == "*":
                if value == GONE and s not in self.here:
                    del self.waiting[(s, k)]
                    self.sent.discard(s)
                    continue
                expected.add((s, k))
            elif s not in self.here:
                expected.add((s, "*"))
            elif self.here[s].get(k) == value:
                self.agreed[s][k] = value
                del self.waiting[(s, k)]
            else:
                expected.add((s, k))
        cells = self.column_cells()
        if cells and not self.column_here:
            expected.add(("column", "remark"))
        elif cells:
            expected |= {(s, "remark") for s in cells}
        gone_meanwhile = {s for s, k in expected if k == "*" and (s, "*") not in self.waiting}
        if not check_(self, set(got) == expected,
                      f"{where}: waiting {sorted(map(str, got))}, expected {sorted(map(str, expected))}"):
            plan.close()
            return
        picked = {}
        for key in sorted(got, key=str):
            choice = self.rnd.choice((THEIRS, OURS, None))
            if key[0] != "column" and key[0] in gone_meanwhile:
                choice = None                   # a value of a feature that was deleted since: left as it is
            if choice:
                plan.answer(choice, qids=[got[key].qid])
            picked[key] = choice
        applied = road.apply_return(self.path, "t", plan, "me")
        plan.close()
        check_(self, not applied.warnings, f"{where}: {applied.warnings}")
        column = picked.pop(("column", "remark"), None)
        for key, choice in picked.items():
            if key[1] == "remark" and key[0] in cells and self.column_here and key not in self.waiting:
                if choice is not None:
                    if choice == THEIRS:
                        self.here[key[0]]["remark"] = cells[key[0]]
                    self.agreed.setdefault(key[0], {})["remark"] = cells[key[0]]
                    del self.column_waits[key[0]]
                continue
            if choice is not None and key in self.waiting:
                self.settle(key, choice)
        if column is not None:
            self.column_waits = None
            self.settle(("column", "remark"), column)
        self.log.append(("answer", {str(k): v for k, v in picked.items()}, column))
        self.compare(where)


class Failed(Exception):
    pass


def check_(world, cond, msg):
    if not cond:
        print("   " + msg, flush=True)
        for line in world.log:
            print("      ", line, flush=True)
        raise Failed(msg)
    return True


def one(seed):
    w = World(seed)
    for _round in range(w.rnd.randint(2, 4)):
        w.colleague()
        w.office()
        w.bring()
        if w.rnd.random() < 0.6:
            w.office()
            w.answer_later()
    w.bring()                   # the same copy again: only what still waits


def clean(seed):
    shutil.rmtree(os.path.join(work, ".sent"), ignore_errors=True)   # the tickets of the seeds before
    for name in os.listdir(work):
        if name.startswith((f"rand{seed}.", f"rand{seed}_", f"rand{seed}-")):
            try:
                os.remove(os.path.join(work, name))
            except OSError:
                pass


if __name__ == "__main__":
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
    start, seed, bad = time.time(), first, []
    while time.time() - start < seconds and len(bad) < 5:
        try:
            one(seed)
        except Failed:
            bad.append(seed)
        except Exception:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            bad.append(seed)
        clean(seed)
        seed += 1
    check(not bad, f"{seed - first} sequences from seed {first}; failing seeds: {bad}")
    done()
