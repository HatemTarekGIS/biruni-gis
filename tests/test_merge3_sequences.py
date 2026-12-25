r"""Random sequences over a copy that is out: both sides edit, it comes back, the user saves or discards, brings it
again, undoes, and the project is closed and opened. On a QField package of a GeoPackage, of a Shapefile and of a
GeoJSON file (whose rows are renumbered when one is deleted) and on a Diwan copy.

The oracle knows nothing of the engine. Every feature has a number ``n`` of its own that neither side changes, so the
whole main layer is {n: values}, read before and after each step:

* no feature is ever there twice; a return writes only features the copy has touched; the same copy brought again at
  once changes nothing; what only the copy changed arrives;
* a feature born in the copy is taken in once: again only after an undo removed it or its save was discarded, never
  after the office deleted it;
* an undo writes only features its run changed, puts back every one nobody touched since, leaves what somebody else
  changed, and the run is "undone" only when all of it is back.

Run:  engine\bin\python-qgis.bat tests\test_merge3_sequences.py [seconds] [first seed] [kinds]
"""
import os
import random
import shutil
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import check, done, edit_copy, work  # noqa: E402
from test_merge3_qfield_road import add, field_gpkg, package  # noqa: E402

from osgeo import gdal, ogr  # noqa: E402
from qgis.core import (QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer)  # noqa: E402

from biruni.diwan.store import Diwan  # noqa: E402
from biruni.merge3 import Refused, apply, record  # noqa: E402
from biruni.merge3.roads import diwan_road, qfield_road as road  # noqa: E402

FIELDS = "name:string(20)&field=n:integer&field=st:string(10)&field=r:double(10,3)"
NAMES = ("name", "st", "r")
START = 6


def fresh(n, x=None):
    return {"name": f"P{n}", "st": "todo", "r": 1.5, "x": 500000 + 10 * n if x is None else x}


# -- the templates: made once, copied for every sequence ------------------------------------------------------------
def template_qfield(ext):
    folder = os.path.join(work, "t_" + ext)
    os.makedirs(folder)
    mem = QgsVectorLayer(f"Point?crs=EPSG:32637&field={FIELDS}", "m", "memory")
    for n in range(1, START + 1):
        f = QgsFeature(mem.fields())
        v = fresh(n)
        f.setGeometry(QgsGeometry.fromWkt(f"POINT({v['x']} 2700000)"))
        f.setAttributes([v["name"], n, v["st"], v["r"]])
        mem.dataProvider().addFeatures([f])
    path = os.path.join(folder, f"q.{ext}")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = {"gpkg": "GPKG", "geojson": "GeoJSON"}.get(ext, "ESRI Shapefile")
    opts.layerName = "q"
    QgsVectorFileWriter.writeAsVectorFormatV3(mem, path, QgsProject.instance().transformContext(), opts)
    prj = QgsProject()
    prj.addMapLayer(QgsVectorLayer(f"{path}|layername=q" if ext == "gpkg" else path, "q", "ogr"))
    prj.write(os.path.join(folder, "q.qgz"))
    out = package(prj, folder)
    prj.clear()
    return folder, os.path.relpath(out, folder)


def template_diwan():
    folder = os.path.join(work, "t_diwan")
    os.makedirs(folder)
    path = os.path.join(folder, "d.gpkg")
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(path)
    from merge3_roads import srs

    lyr = ds.CreateLayer("t", srs(), ogr.wkbPoint)
    for name, kind in (("name", ogr.OFTString), ("n", ogr.OFTInteger), ("st", ogr.OFTString), ("r", ogr.OFTReal)):
        lyr.CreateField(ogr.FieldDefn(name, kind))
    for n in range(1, START + 1):
        _ogr_add(lyr, n, fresh(n))
    lyr = ds = None
    with Diwan(path) as d:
        d.enable()
    diwan_road.export(path, "t", os.path.join(folder, "copy.gpkg"))
    return folder


def _ogr_add(lyr, n, v):
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({v['x']} 2700000)"))
    f.SetField("n", n)
    for k in NAMES:
        f.SetField(k, v[k])
    lyr.CreateFeature(f)


def _ogr_find(lyr, n):
    lyr.ResetReading()
    return next(f for f in lyr if f.GetField("n") == n)


# -- the two kinds of main file -------------------------------------------------------------------------------------
class Qfield:
    saves = True

    def __init__(self, ext, template, folder):
        self.ext = ext
        base, out = template
        shutil.copytree(base, folder)
        self.folder, self.out = folder, os.path.join(folder, out)
        # (the project object only, not a read of the file: ten times faster, and the engine needs no more)
        self.project = QgsProject()
        self.project.setFileName(os.path.join(folder, "q.qgz"))
        self.path = os.path.join(folder, "q.gpkg|layername=q" if ext == "gpkg" else f"q.{ext}")
        self.project.addMapLayer(QgsVectorLayer(self.path, "q", "ogr"))
        self.spool = os.path.join(folder, "spool")

    @property
    def layer(self):
        return next(iter(self.project.mapLayers().values()))

    def target(self):
        return self.project.fileName()

    def close(self):
        QgsProject.instance().removeAllMapLayers()
        self.project.removeAllMapLayers()

    def reopen(self):
        """The file is closed and opened; the layer keeps its id, as in a project read again."""
        self.layer.setDataSource(self.path, "q", "ogr")
        assert self.layer.isValid()

    def state(self):
        out = []
        for f in self.layer.getFeatures():
            out.append((f["n"], {"name": f["name"], "st": f["st"], "r": round(f["r"], 3),
                                 "x": round(f.geometry().asPoint().x(), 3)}))
        return out

    def copy_edit(self, fn):
        lyr = QgsVectorLayer(f"{field_gpkg(self.out)}|layername=q", "f", "ogr")
        lyr.startEditing()
        fn(_QgsCopy(lyr))
        assert lyr.commitChanges(), lyr.commitErrors()

    def office(self, kind, n, value):
        lyr = self.layer
        lyr.startEditing()
        if kind == "add":
            add(f"POINT({value['x']} 2700000)", n=n, **{k: value[k] for k in NAMES})(lyr)
        else:
            fid = next(f.id() for f in lyr.getFeatures() if f["n"] == n)
            if kind == "delete":
                lyr.deleteFeature(fid)
            elif kind == "x":
                lyr.changeGeometry(fid, QgsGeometry.fromWkt(f"POINT({value} 2700000)"))
            else:
                lyr.changeAttributeValue(fid, lyr.fields().indexOf(kind), value)
        assert lyr.commitChanges(), lyr.commitErrors()

    def bring(self):
        plans = road.plan_return(self.project, self.out, self.spool)
        try:
            road.apply_return(self.project, plans, who="me")
        finally:
            plans.close()

    def undo(self, run_id):
        lyr = self.layer
        QgsProject.instance().addMapLayer(lyr, False)
        try:
            plan = record.undo_plan(self.target(), run_id, self.spool)
            try:
                road.apply_return(self.project, [(lyr.id(), plan)], who="me")
            finally:
                plan.close()
        finally:
            QgsProject.instance().takeMapLayer(lyr)

    def save(self):
        lyr = self.layer
        if lyr.isEditable():
            assert lyr.commitChanges(), lyr.commitErrors()

    def discard(self):
        if self.layer.isEditable():
            self.layer.rollBack()


class _QgsCopy:
    def __init__(self, lyr):
        self.lyr = lyr

    def _fid(self, n):
        return next(f.id() for f in self.lyr.getFeatures() if f["n"] == n)

    def set(self, n, column, value):
        if column == "x":
            self.lyr.changeGeometry(self._fid(n), QgsGeometry.fromWkt(f"POINT({value} 2700000)"))
        else:
            self.lyr.changeAttributeValue(self._fid(n), self.lyr.fields().indexOf(column), value)

    def delete(self, n):
        self.lyr.deleteFeature(self._fid(n))

    def add(self, n, value):
        add(f"POINT({value['x']} 2700000)", n=n, **{k: value[k] for k in NAMES})(self.lyr)


class _OgrCopy:
    def __init__(self, lyr):
        self.lyr = lyr

    def set(self, n, column, value):
        f = _ogr_find(self.lyr, n)
        if column == "x":
            f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({value} 2700000)"))
        else:
            f.SetField(column, value)
        self.lyr.SetFeature(f)

    def delete(self, n):
        self.lyr.DeleteFeature(_ogr_find(self.lyr, n).GetFID())

    def add(self, n, value):
        _ogr_add(self.lyr, n, value)


class DiwanMain:
    saves = False
    ext = "diwan"

    def __init__(self, _ext, template, folder):
        shutil.copytree(template, folder)
        self.path, self.copy = os.path.join(folder, "d.gpkg"), os.path.join(folder, "copy.gpkg")
        self.spool = os.path.join(folder, "spool")

    def target(self):
        return self.path

    def close(self):
        pass

    def reopen(self):
        pass

    def state(self):
        ds = gdal.OpenEx(self.path, gdal.OF_VECTOR | gdal.OF_READONLY)
        return [(f.GetField("n"), {"name": f.GetField("name"), "st": f.GetField("st"), "r": round(f.GetField("r"), 3),
                                   "x": round(f.GetGeometryRef().GetX(), 3)}) for f in ds.GetLayerByName("t")]

    def copy_edit(self, fn):
        edit_copy(self.copy, lambda lyr: fn(_OgrCopy(lyr)), "t")

    def office(self, kind, n, value):
        def fn(lyr):
            if kind == "add":
                _ogr_add(lyr, n, value)
            else:
                copy = _OgrCopy(lyr)
                copy.delete(n) if kind == "delete" else copy.set(n, kind, value)
        edit_copy(self.path, fn, "t")

    def bring(self):
        plan = diwan_road.plan_return(self.path, "t", self.copy, self.spool)
        try:
            diwan_road.apply_return(self.path, "t", plan, "me")
        finally:
            plan.close()

    def undo(self, run_id):
        plan = record.undo_plan(self.path, run_id, self.spool)
        try:
            diwan_road.apply_return(self.path, "t", plan, "me")
        finally:
            plan.close()


# -- one sequence ----------------------------------------------------------------------------------------------------
class Wrong(Exception):
    pass


def need(cond, text):
    if not cond:
        raise Wrong(text)


class Run:
    def __init__(self, main, rng):
        self.main, self.rng = main, rng
        self.sent = {n: fresh(n) for n in range(1, START + 1)}
        self.copy = {n: dict(v) for n, v in self.sent.items()}
        self.born = {}                  # n -> "new" | "in" | "gone" | "dropped"
        self.touched = set()            # features the copy ever changed
        self.runs = []                  # [{"id", "did": {n: (before, after)}}] newest last
        self.serial = 0
        self.log = []

    def state(self):
        rows = self.main.state()
        out = dict(rows)
        need(len(out) == len(rows), f"a feature is there twice: {sorted(n for n, _v in rows)}")
        return out

    def value(self, column):
        self.serial += 1
        if column == "r":
            return round(2 + self.serial + self.rng.random(), 5)
        if column == "x":
            return 500500 + self.serial * 3
        return f"v{self.serial}"

    def new_value(self):
        return {"name": self.value("name"), "st": self.value("st"), "r": self.value("r"), "x": self.value("x")}

    def field_edit(self):
        rng = self.rng
        pick = rng.random()
        if pick < 0.25 and len(self.born) < 3:
            n = 5000 + len(self.born)
            v = self.new_value()
            self.main.copy_edit(lambda c: c.add(n, v))
            self.copy[n], self.born[n] = v, "new"
        elif pick < 0.33 and self.copy:
            n = rng.choice(sorted(self.copy))
            self.main.copy_edit(lambda c: c.delete(n))
            del self.copy[n]
            if n in self.born:
                self.born[n] = "dropped"
        elif self.copy:
            n, column = rng.choice(sorted(self.copy)), rng.choice(("name", "st", "r", "x"))
            v = self.value(column)
            self.main.copy_edit(lambda c: c.set(n, column, v))
            self.copy[n][column] = v
        else:
            return
        self.touched.add(n)
        self.log.append(f"field {n}")

    def office_edit(self):
        rng = self.rng
        now = self.state()
        pick = rng.random()
        if pick < 0.12:
            self.serial += 1
            n = 1000 + self.serial
            self.main.office("add", n, self.new_value())
        elif not now:
            return
        else:
            n = rng.choice(sorted(now))
            if pick < 0.3:
                self.main.office("delete", n, None)
                if n in self.born:
                    self.born[n] = "gone"
            else:
                column = rng.choice(("name", "st", "r", "x"))
                self.main.office(column, n, self.value(column))
        self.log.append(f"office {n} {'deleted' if n not in self.state() else 'edited'}")

    def _rounded(self, v):
        return dict(v, r=round(v["r"], 3))

    def written_runs(self):
        """The runs that wrote something (a return with only questions is recorded too)."""
        return [r for r in record.runs(self.main.target())
                if not r.is_undo and any(r.counts.get(k) for k in ("add", "change", "delete"))]

    def bring(self):
        before = self.state()
        have = self.written_runs()
        self.main.bring()
        save = True
        if self.main.saves:
            roll = self.rng.random()
            if roll < 0.12:                                 # asked again before the save
                try:
                    self.main.bring()
                except Refused:
                    pass
            elif roll < 0.3 and self.main.layer.isEditable() and self.main.layer.isModified():
                save = False
        if not save:
            self.main.discard()
            need(self.state() == before, "discard left something")
            need(len(self.written_runs()) == len(have), "a discarded return was recorded")
            self.log.append("return, discarded")
            return
        if self.main.saves:
            self.main.save()
        after = self.state()
        did = {n: (before.get(n), after.get(n)) for n in set(before) | set(after) if before.get(n) != after.get(n)}
        runs = self.written_runs()
        need(len(runs) <= len(have) + 1, "one return, more than one run")
        self.log.append(f"return {sorted(did)}")
        if len(runs) > len(have):
            self.runs.append({"id": runs[0].id, "did": did})
        else:
            need(not did, f"written without a run: {did}")
        need(set(did) <= self.touched, f"written to features the copy never touched: {sorted(set(did) - self.touched)}")
        for n, state in self.born.items():
            if state == "new" and n in self.copy:
                need(n in after, f"born {n} did not arrive")
                self.born[n] = "in"
            elif state == "gone":
                need(n not in after, f"born {n} came back after the office deleted it")
            elif state == "either" and n in self.copy:
                self.born[n] = "in" if n in after else "either"
        for n, v in self.copy.items():
            was = self.sent.get(n)
            if was is not None and v != was and before.get(n) == self._rounded(was):
                need(after.get(n) == self._rounded(v), f"{n}: the copy's change did not arrive ({after.get(n)} {v})")
        if self.rng.random() < 0.3:
            self.main.bring()
            if self.main.saves:
                self.main.save()
            need(self.state() == after, f"the same copy at once changed something: {self.state()} != {after}")
            self.log.append("return again")

    def undo(self):
        listed = {r.id: r for r in record.runs(self.main.target())}
        open_ = [r for r in self.runs if r["did"] and not listed[r["id"]].undone]
        if not open_:
            return
        run = self.rng.choice(open_[-2:])
        before = self.state()
        self.main.undo(run["id"])
        if self.main.saves:
            if self.rng.random() < 0.12:
                self.main.discard()
                need(self.state() == before, "a discarded undo left something")
                need(not {r.id: r for r in record.runs(self.main.target())}[run["id"]].undone,
                     "a discarded undo marked the run")
                self.log.append("undo, discarded")
                return
            self.main.save()
        after = self.state()
        self.log.append(f"undo {sorted(run['did'])}")
        changed = {n for n in set(before) | set(after) if before.get(n) != after.get(n)}
        need(changed <= set(run["did"]), f"undo wrote to features its run did not change: {changed - set(run['did'])}")
        all_back = True
        for n, (was, did) in run["did"].items():
            now, then = before.get(n), after.get(n)
            if now == did:
                need(then == was, f"{n}: untouched since, not put back ({then} != {was})")
            elif now is None or did is None:
                need(then in (now, was), f"{n}: undo made something else of it")
            else:
                for c in then or ():
                    if now[c] != did[c]:
                        need(then[c] == now[c], f"{n}.{c}: somebody's later value was overwritten")
                need(then is not None, f"{n}: a changed feature was removed")
            all_back = all_back and (then == was or (then is not None and was is not None and
                                                     all(then[c] == was[c] for c in then if was[c] != did[c])))
            if n in self.born and was is None and then is None:
                if self.born[n] == "in" and now is not None:
                    self.born[n] = "new"            # this undo removed it: it must come again
                elif self.born[n] == "gone":
                    # the office had removed it: where rows are known by number the undo settles it and it may come
                    # again; elsewhere "removed" cannot be told from "changed", and it stays taken
                    self.born[n] = "either"
        if {r.id: r for r in record.runs(self.main.target())}[run["id"]].undone:
            need(all_back, "marked undone and not all of it is back")
        # what is back is no longer this run's: a later return may write it again, and that is the later run's
        for n, (was, _did) in list(run["did"].items()):
            if after.get(n) == was:
                del run["did"][n]

    def play(self, steps):
        for _ in range(self.rng.randint(1, 3)):
            self.field_edit()
        for _ in range(steps):
            pick = self.rng.random()
            if pick < 0.2:
                self.field_edit()
            elif pick < 0.38:
                self.office_edit()
            elif pick < 0.7:
                self.bring()
            elif pick < 0.9:
                self.undo()
            else:
                self.main.reopen()
                self.log.append("reopen")


def one(kind, templates, seed):
    folder = os.path.join(work, f"s_{kind}_{seed}")
    rng = random.Random(seed)
    main = (DiwanMain if kind == "diwan" else Qfield)(kind, templates[kind], folder)
    run = Run(main, rng)
    try:
        run.play(rng.randint(3, 10))
        return ""
    except Exception as e:  # noqa: BLE001
        where = "" if isinstance(e, Wrong) else traceback.format_exc()[-900:]
        return f"{kind} seed {seed}: {type(e).__name__}: {e}\n   " + " | ".join(run.log) + "\n" + where
    finally:
        main.close()
        shutil.rmtree(folder, ignore_errors=True)


def main_():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 55.0
    first = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    kinds = sys.argv[3].split(",") if len(sys.argv) > 3 else ["gpkg", "shp", "geojson", "diwan"]
    apply.tell = lambda _text: None
    templates = {k: template_diwan() if k == "diwan" else template_qfield(k) for k in kinds}
    bad, ran = [], 0
    began = time.time()
    while time.time() - began < seconds and len(bad) < 8:
        kind = kinds[(first + ran) % len(kinds)]
        problem = one(kind, templates, first + ran)
        ran += 1
        if problem:
            bad.append(problem)
            print(problem, flush=True)
    print(f"sequences: {ran} (seeds {first} to {first + ran - 1}, {', '.join(kinds)})")
    check(not bad, f"random sequences hold ({len(bad)} failed)")
    done()


if __name__ == "__main__":
    main_()
