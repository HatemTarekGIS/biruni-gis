"""The check itself: Facts in, Findings out. No widget, no layer, no file.

A fact that is not known (-1, None, a value given as an expression) makes its rule say nothing. A rule that raises is
logged and left out. The numbers in the comments are those of the plan's table."""
import os

from qgis.core import (Qgis, QgsCoordinateTransform, QgsCoordinateTransformContext, QgsUnitTypes)

from ..i18n import tr
from ..ui_kit import fmt
from . import facts as F
from . import tables
from .findings import (CONTEXT, CRS_QUESTION, INFO, LAYER, OK, OPEN, SET, SIDE_RUN, STOP, WARN, Finding, Fix)

_ORDER = {STOP: 0, WARN: 1, OK: 2, INFO: 3}
LARGE, PAIRS, CELLS = 500_000, 2_000_000_000, 400_000_000
DEGREES_FROM = 0.01          # a smaller number on a layer in degrees is meant as degrees
ITERATE_WARN = 50


def _name(text):
    """A name of the user's (any language) kept in one piece inside a right-to-left sentence."""
    return f"\u2068{text}\u2069"


def _code(text):
    return fmt.isolate(text)


def _num(v, decimals=None):
    return fmt.isolate(fmt.number(v, decimals))


def _count(n):
    return fmt.isolate(fmt.count(n))


def _crs(crs):
    return _code(crs.authid() or crs.description())


class _Check:
    def __init__(self, facts, deep):
        self.f = facts
        self.x = facts.extra
        self.d = {}
        for part in ("counts", "shapes", "pairs", "outputs"):
            self.d[part] = dict(self.x.get("cache", {}).get(part, {}))
            self.d[part].update((deep or {}).get(part, {}))
        self.out = []

    def add(self, fid, severity, text, param="", fixes=(), hard=False):
        self.out.append(Finding(fid, severity, text, param, tuple(fixes), hard))

    def count(self, layer):
        n = layer.count if layer.count >= 0 else self.d["counts"].get(layer.lid, -1)
        limit = self.x.get("limit", {}).get(layer.lid)
        return min(n, limit) if n >= 0 and limit is not None else n

    def processed(self, layer):
        if layer.param in self.x.get("condition", ()):
            return -1           # the form's own condition on the input: how many pass it is not known
        return layer.selected if layer.selected_only else self.count(layer)

    def is_main(self, layer):
        return layer.param == self.x.get("main")

    def main(self):
        return next((f for f in self.f.inputs if self.is_main(f)), None)

    def layers(self):
        return [f for f in self.f.inputs if f.lid]

    def vectors(self):
        return [f for f in self.layers() if f.kind in ("vector", "table")]

    # ---- inputs (1 to 10) -----------------------------------------------------------------------------------
    def inputs(self):
        for f in self.vectors():
            n = self.count(f)
            known = f.param not in self.x.get("condition", ())      # without a condition written in the form
            stop = self.is_main(f) and self.f.alg_id not in tables.EMPTY_OK
            if n == 0 and not f.has_filter and stop:                                                    # 1
                self.add("empty", STOP, tr("\u201c{layer}\u201d has no features: the tool has nothing to work on.")
                         .format(layer=_name(f.name)), f.param)
            elif n == 0 and f.has_filter and self.f.alg_id not in tables.EMPTY_OK:                       # 2
                self.add("filter-hides-all", STOP if stop else WARN,
                         tr("The filter of \u201c{layer}\u201d hides all its features.").format(layer=_name(f.name)),
                         f.param, [Fix("unfilter", tr("Remove the layer's filter"), LAYER,
                                       {"lid": f.lid, "op": "unfilter"})])
            elif n > 0 and f.has_filter and known:                                                         # 3
                self.add("filtered", INFO, tr("\u201c{layer}\u201d has a filter: the tool works on the visible "
                                              "features only ({n}).").format(layer=_name(f.name), n=_count(n)),
                         f.param)
            if f.selected_only and f.selected == 0 and (n != 0):                                        # 4
                self.add("selected-none", STOP, tr("\u201cSelected features only\u201d is ticked and nothing is "
                                                   "selected in \u201c{layer}\u201d.").format(layer=_name(f.name)),
                         f.param, [Fix("use-all", tr("Use all features"), SET,
                                       {"param": f.param, "selected": False})])
            elif f.selected_only and f.selected > 0 and n >= 0 and known:                                  # 5
                self.add("selected-only", INFO, tr("The tool works on the selected features only: {n} of {m} in "
                                                   "\u201c{layer}\u201d.").format(
                    n=_count(f.selected), m=_count(max(n, f.selected)), layer=_name(f.name)), f.param)
            elif known and not f.selected_only and f.selected > 0 and n > f.selected and self.is_main(f) \
                    and f.param in self.x.get("boxed", ()):                                             # 6
                self.add("selection-ignored", INFO, tr("Features selected in \u201c{layer}\u201d: {n}. The tool will "
                                                       "work on all of them ({m}).").format(
                    layer=_name(f.name), n=_count(f.selected), m=_count(n)), f.param,
                    [Fix("only-selected", tr("Selected only"), SET, {"param": f.param, "selected": True})])
            if f.modified and self.f.provider in tables.FILE_PROVIDERS and f.provider != "memory":      # 7
                self.add("unsaved", WARN, tr("\u201c{layer}\u201d has unsaved edits, and this tool reads the file from "
                                             "the disk, so it does not see them.").format(layer=_name(f.name)),
                         f.param, [Fix("save", tr("Save the edits of \u201c{layer}\u201d").format(layer=_name(f.name)),
                                       LAYER, {"lid": f.lid, "op": "commit"})])

    def shapes(self):                                                                                   # 8
        if self.f.alg_id not in tables.STOPS_ON_INVALID:
            return
        for f in self.vectors():
            found = self.d["shapes"].get(f.lid)
            if not found or not found[0]:
                continue
            bad, checked, whole = found
            override = f.lid in self.x.get("check", {})
            check = self.x["check"][f.lid] if override else self.x.get("invalid_check")
            if check == Qgis.InvalidGeometryCheck.SkipInvalid:
                continue
            if self.x.get("skips_invalid") and not override:
                self.add("invalid-skipped", INFO, tr("The invalid shapes in \u201c{layer}\u201d will be left out of the "
                                                     "next run.").format(layer=_name(f.name)), f.param)
                continue
            values = {"k": _count(bad), "n": _count(checked), "layer": _name(f.name)}
            if whole:
                text = tr("Invalid shapes in \u201c{layer}\u201d: {k} of {n}. The tool may stop at them.")
            else:
                text = tr("Invalid shapes in \u201c{layer}\u201d: {k} of the first {n} (a sample). The tool may stop "
                          "at them.")
            fixes = [Fix("fix-shapes", tr("Repair the shapes in a temporary copy"), SIDE_RUN,
                         {"param": f.param, "alg": "native:fixgeometries",
                          "name": tr("{layer} - repaired").format(layer=f.name)})]
            if not override:
                fixes.append(Fix("skip-invalid", tr("Skip the invalid ones in this run"), CONTEXT, {"skip": True}))
            self.add("invalid-shapes", WARN, text.format(**values), f.param, fixes)

    def iterate(self):                                                                                  # 9
        for f in self.vectors():
            if not f.iterate:
                continue
            n = self.processed(f)
            if n < 0:
                self.add("iterate", INFO, tr("One output will be made for each feature."), f.param)
            else:
                self.add("iterate", WARN if n > ITERATE_WARN else INFO,
                         tr("One output will be made for each feature; outputs: {n}.").format(n=_count(n)), f.param)

    def changes_input(self):                                                                            # 10
        name = tables.CHANGES_INPUT.get(self.f.alg_id)
        main = self.main()
        if name and main is not None and F.truth(self.f.values.get(name)):
            self.add("changes-input", WARN, tr("This tool changes \u201c{layer}\u201d itself. You can undo before the "
                                               "edits are saved.").format(layer=_name(main.name)), name)

    # ---- systems and units (11 to 21) -------------------------------------------------------------------------
    def no_crs(self):                                                                                   # 11
        if self.f.alg_id in tables.NO_CRS_OK or self.f.provider == "pdal":
            return
        for f in self.layers():
            if f.kind in ("vector", "raster") and f.crs is not None and not f.crs.isValid():
                self.add("no-crs", STOP, tr("\u201c{layer}\u201d has no coordinate system: neither its unit nor its "
                                            "place is known.").format(layer=_name(f.name)), f.param,
                         [Fix("define-crs", tr("Define the system"), OPEN, {"define": f.lid})])

    def _metre_fix(self, layer, value):
        """The fix of 12 and 13: the input converted to a metre system in a temporary layer."""
        if layer.kind != "vector" or layer.extent is None or sum(f.param == layer.param for f in self.f.inputs) != 1:
            return []
        from .. import metres

        target = metres.work_crs(layer.crs, layer.extent, "length")
        if not target.isValid() or target.isGeographic() or target == layer.crs:
            return []
        zone = target.description() or target.authid()
        return [Fix("to-metres", tr("Compute {v} m (temporary conversion to {zone})").format(
            v=_num(value), zone=_code(zone)), SIDE_RUN,
            {"param": layer.param, "alg": "native:reprojectlayer", "params": {"TARGET_CRS": target},
             "name": f"{layer.name} - {zone}"})]

    def distances(self):                                                                                # 12 to 15
        seen = set()
        for d in self.x.get("distances", []):
            value = d["value"]
            layer = next((f for f in self.f.inputs if f.param == d["parent"] and f.lid), None)
            if layer is None or layer.crs is None or not layer.crs.isValid() or value == 0:
                continue
            fid = None
            if layer.geographic:
                if abs(value) >= DEGREES_FROM:                                                          # 12
                    km = abs(value) * 111.32
                    fixes = self._metre_fix(layer, value) if "degrees" not in seen else []
                    self.add("degrees", STOP, tr("This distance is in degrees, not metres: {v} degrees is about {km} "
                                                 "km.").format(v=_num(value), km=_num(km, 0 if km >= 100 else 1)),
                             d["param"], fixes)
                    seen.add("degrees")
                continue
            scale = self.x.get("scale", {}).get(layer.lid)
            if layer.unit_m == 1.0 and scale and abs(scale - 1.0) > 0.005:                              # 13
                fid = "not-true-metre"
                ground = value / scale
                fixes = self._metre_fix(layer, value) if fid not in seen else []
                self.add(fid, WARN, tr("In {crs} a metre of the map is not a metre of ground here: {v} m becomes about "
                                       "{g} m.").format(crs=_crs(layer.crs), v=_num(value), g=_num(ground, 1)),
                         d["param"], fixes)
                seen.add(fid)
            elif layer.unit_m is not None and abs(layer.unit_m - 1.0) > 1e-9:                           # 14
                unit = _code(QgsUnitTypes.toAbbreviatedString(layer.crs.mapUnits()))
                self.add("other-unit", INFO, tr("The unit of this system is {unit}: {v} {unit} is {m} m.").format(
                    unit=unit, v=_num(value), m=_num(value * layer.unit_m, 2)), d["param"])
            self._against_extent(d, layer, fid)

    def _against_extent(self, d, layer, already):                                                       # 15
        if already or layer.extent is None or layer.geographic:
            return
        diagonal = (layer.extent.width() ** 2 + layer.extent.height() ** 2) ** 0.5
        value = abs(d["value"])
        if diagonal <= 0:
            return
        big = value > 2 * diagonal
        small = value < diagonal * 1e-7 and d["value"] != d["default"]
        if not (big or small):
            return
        unit = _code(QgsUnitTypes.toAbbreviatedString(layer.crs.mapUnits()))
        values = {"v": _num(d["value"]), "unit": unit, "layer": _name(layer.name),
                  "d": f"{_num(diagonal, 1)} {unit}"}
        if big:
            text = tr("The distance {v} {unit} is larger than the whole extent of \u201c{layer}\u201d ({d}). Check the "
                      "unit.")
        else:
            text = tr("The distance {v} {unit} is very small against the extent of \u201c{layer}\u201d ({d}). Check "
                      "the unit.")
        self.add("distance-extent", WARN, text.format(**values), d["param"])

    def datums(self):                                                                                   # 16 and 17
        from ..crs import operations

        names = self.x.get("datums", {})
        systems = [(f.name, f.crs, names.get(f.lid, ""), f.param) for f in self.layers()
                   if f.crs is not None and f.crs.isValid()]
        systems += [(crs.authid(), crs, F._datum_name(crs), p) for p, crs in self.x.get("targets", [])]
        seen = set()
        for i, (a, crs_a, da, _pa) in enumerate(systems):
            for b, crs_b, db, pb in systems[i + 1:]:
                first, second = operations.datum_id(crs_a), operations.datum_id(crs_b)
                if first == second or frozenset((first, second)) in seen:
                    continue
                seen.add(frozenset((first, second)))
                known = next((v for k, v in self.d["pairs"].items()
                              if k[:2] == (operations.crs_id(crs_a), operations.crs_id(crs_b))), None)
                values = {"a": _name(a), "b": _name(b), "da": _code(da or first), "db": _code(db or second)}
                text = tr("The inputs are on different datums: \u201c{a}\u201d on {da} and \u201c{b}\u201d on {db}.") \
                    .format(**values)
                truth = {"truth": (crs_a, crs_b)}
                if known and known["grid"]:                                                             # 17
                    acc = known["accuracy"]
                    values.update(grid=_code(known["grid"]),
                                  acc=_code(f"±{acc:g} m") if acc is not None else tr("accuracy unknown"))
                    self.add("grid-missing", WARN, tr("The correction grid {grid} is missing: the conversion between "
                                                      "{da} and {db} is approximate ({acc}).").format(**values), pb,
                             [Fix("get-grid", tr("Download the grid"), OPEN, truth)])
                    continue
                if known:
                    acc = known["accuracy"]
                    text += " " + (tr("The accuracy of the conversion used is {acc}.").format(
                        acc=_code(f"±{acc:g} m")) if acc is not None else
                        tr("The accuracy of the conversion used is unknown."))
                self.add("datum", WARN, text, pb, [Fix("truth", tr("Transformation truth"), OPEN, truth)])

    def different_systems(self):                                                                        # 18 and 19
        main = self.main()
        if main is None or main.crs is None or not main.crs.isValid():
            return
        converts = not (self.x.get("match") or (self.f.provider in tables.FILE_PROVIDERS
                                                and self.f.alg_id not in tables.REPROJECTS_ANYWAY))
        for f in self.layers():
            if f is main or f.crs is None or not f.crs.isValid() or f.crs == main.crs:
                continue
            values = {"a": _name(main.name), "b": _name(f.name), "ca": _crs(main.crs), "cb": _crs(f.crs)}
            if converts:
                self.add("crs-reprojected", INFO, tr("\u201c{b}\u201d will be converted to {ca} during the run.")
                         .format(**values), f.param)
                continue
            fixes = []
            if f.kind in ("vector", "raster") and sum(o.param == f.param for o in self.f.inputs) == 1:
                raster = f.kind == "raster"
                fixes.append(Fix("convert-second", tr("Convert \u201c{b}\u201d to {ca} in a temporary copy")
                                 .format(**values), SIDE_RUN,
                                 {"param": f.param, "raster": raster,
                                  "alg": "gdal:warpreproject" if raster else "native:reprojectlayer",
                                  "params": {"TARGET_CRS": main.crs},
                                  "name": f"{f.name} - {main.crs.authid() or main.crs.description()}"}))
            self.add(CRS_QUESTION, WARN, tr("This tool does not convert between systems: \u201c{a}\u201d is in {ca} and "
                                            "\u201c{b}\u201d in {cb}. The result may be empty or out of place.")
                     .format(**values), f.param, fixes)

    def apart(self):                                                                                    # 20
        main = self.main()
        inside = self.x.get("in_project", set())
        if main is None or main.extent is None or main.lid not in inside or self.f.alg_id in tables.APART_IS_NORMAL:
            return
        certain = self.f.alg_id in tables.EMPTY_IF_APART
        if self.f.alg_id == "native:extractbylocation":
            predicates = F.static(self.f.values.get("PREDICATE"))
            if predicates is F.UNKNOWN or 2 in [int(p) for p in (predicates if isinstance(predicates, (list, tuple))
                                                                 else [predicates or 0])]:
                return              # "disjoint" keeps exactly what does not meet
        if self.f.alg_id == "native:joinattributesbylocation" and not F.truth(self.f.values.get("DISCARD_NONMATCHING")):
            certain = False
        grow = max([abs(d["value"]) for d in self.x.get("distances", []) if d["parent"] == main.param] or [0])
        context = self.x.get("transform") or QgsCoordinateTransformContext()
        for f in self.layers():
            if f is main or f.extent is None or f.lid not in inside or f.crs is None or not f.crs.isValid() \
                    or not main.crs.isValid():
                continue
            other = f.extent
            if f.crs != main.crs:
                other = QgsCoordinateTransform(f.crs, main.crs, context).transformBoundingBox(other)
            grown = main.extent.buffered(grow) if grow else main.extent
            # touching boxes count as meeting; a box of no width (one point) still has a place
            if not (other.xMinimum() > grown.xMaximum() or other.xMaximum() < grown.xMinimum()
                    or other.yMinimum() > grown.yMaximum() or other.yMaximum() < grown.yMinimum()):
                continue
            values = {"a": _name(main.name), "b": _name(f.name)}
            if certain:
                self.add("apart", WARN, tr("\u201c{a}\u201d and \u201c{b}\u201d do not meet: the result will be empty.")
                         .format(**values), f.param)
            else:
                self.add("apart", INFO, tr("\u201c{a}\u201d and \u201c{b}\u201d do not meet.").format(**values), f.param)

    def raster_cells(self):                                                                             # 21
        rasters = [f for f in self.layers() if f.kind == "raster" and f.cell and f.crs is not None]
        if len(rasters) < 2:
            return
        a = rasters[0]
        for b in rasters[1:]:
            same_crs = a.crs == b.crs
            if same_crs and abs(a.cell - b.cell) <= 1e-6 * max(a.cell, b.cell):
                continue
            fixes = []
            from qgis.core import QgsApplication

            if QgsApplication.processingRegistry().algorithmById("native:alignrasters") is not None:
                fixes.append(Fix("align", tr("Open raster alignment"), OPEN, {"alg": "native:alignrasters"}))
            values = {"a": _name(a.name), "b": _name(b.name), "x": _num(a.cell, 8 if a.geographic else 2),
                      "y": _num(b.cell, 8 if b.geographic else 2)}
            if same_crs:
                text = tr("The cell sizes differ: \u201c{a}\u201d {x} and \u201c{b}\u201d {y}. One of them will be "
                          "resampled.")
            else:
                text = tr("\u201c{a}\u201d and \u201c{b}\u201d are in different systems. One of them will be "
                          "resampled.")
            self.add("raster-cells", WARN, text.format(**values), b.param, fixes)
            return

    # ---- fields (22 to 24) ----------------------------------------------------------------------------------
    def _layer_of(self, param):
        found = [f for f in self.f.inputs if f.param == param]
        return found[0] if len(found) == 1 and found[0].lid and found[0].kind in ("vector", "table") else None

    def join_kinds(self):                                                                               # 22
        for left, f1, right, f2 in tables.FIELD_PAIRS.get(self.f.alg_id, ()):
            a, b = self._layer_of(left), self._layer_of(right)
            n1, n2 = F.static(self.f.values.get(f1)), F.static(self.f.values.get(f2))
            if a is None or b is None or not isinstance(n1, str) or not isinstance(n2, str):
                continue
            k1 = next((k for n, k in a.fields if n.lower() == n1.lower()), None)
            k2 = next((k for n, k in b.fields if n.lower() == n2.lower()), None)
            if {k1, k2} != {"text", "number"}:
                continue
            text_field, number_field = (n1, n2) if k1 == "text" else (n2, n1)
            self.add("join-kinds", WARN, tr("The join field \u201c{f1}\u201d is text and \u201c{f2}\u201d is a number: "
                                            "nothing will match.").format(f1=_name(text_field),
                                                                          f2=_name(number_field)), f2)

    def missing_fields(self):                                                                           # 23
        for param, parent, names in self.x.get("fields", []):
            layer = self._layer_of(parent)
            if layer is None or not layer.fields:
                continue
            have = {n.lower() for n, _k in layer.fields}
            for name in names:
                if name.lower() not in have:
                    self.add("field-missing", STOP, tr("There is no field named \u201c{f}\u201d in \u201c{layer}\u201d.")
                             .format(f=_name(name), layer=_name(layer.name)), param)
                    break

    def shapefile_names(self):                                                                          # 24
        main = self.main()
        if main is None:
            return
        for o in self.f.outputs:
            if o.kind != "layer" or not o.path.lower().endswith(".shp"):
                continue
            long = [n for n, _k in main.fields if len(n) > 10]
            if long:
                gpkg = os.path.splitext(o.path)[0] + ".gpkg"
                self.add("shp-names", INFO, tr("The output is a Shapefile: field names longer than 10 characters will "
                                               "be cut; there are {n}.").format(n=_count(len(long))), o.param,
                         [Fix("to-gpkg", tr("Save it as GeoPackage"), SET, {"param": o.param, "new_name": gpkg})])

    # ---- outputs (25 to 32) ---------------------------------------------------------------------------------
    def _to_project(self, o):
        folder = self.x.get("outputs_folder", "")
        if not folder or not o.path:
            return []
        file = os.path.basename(o.path)
        if F.too_long(os.path.join(folder, file)) or os.path.normcase(folder) == os.path.normcase(
                os.path.dirname(o.path)):
            return []
        return [Fix("to-project", tr("Save in the project outputs"), SET,
                    {"param": o.param, "project_folder": folder, "file": file})]

    def outputs(self):
        for o in self.f.outputs:
            if not o.path:
                continue
            file = _name(os.path.basename(o.path))
            new_name = [Fix("new-name", tr("Use a new name"), SET, {"param": o.param, "new_name": o.path})]
            known = self.d["outputs"].get(o.param, {})
            if o.param in self.x.get("same", []):                                                       # 25
                self.add("out-is-input", STOP, tr("The output {file} is also an input. Nothing was changed.")
                         .format(file=file), o.param, new_name, True)
                continue
            if o.loaded:                                                                                # 26
                self.add("out-loaded", STOP, tr("{file} is open in this map ({layers}).").format(
                    file=file, layers=", ".join(_name(n) for n in o.loaded[:5])), o.param, new_name,
                    o.path.lower().endswith(".shp"))
            elif known.get("held"):                                                                     # 28
                self.add("out-held", STOP, tr("{file} is open in {program}. Close it or choose another name.").format(
                    file=file, program=_name(known["held"])), o.param, new_name)
            elif o.exists and not self.x["outputs"].get(o.param, {}).get("table"):                       # 27
                tables_in = known.get("tables", 0)
                if tables_in > 1:
                    text = tr("{file} exists. The whole file will be replaced, with all its tables: {n}.").format(
                        file=file, n=_count(tables_in))
                else:
                    text = tr("{file} exists and will be replaced.").format(file=file)
                self.add("out-exists", WARN, text, o.param, new_name)
            folder = _name(os.path.dirname(o.path))
            if known.get("writable") is False or o.drive == "cd":                                       # 29
                self.add("out-unwritable", STOP, tr("Nothing can be written in {folder}.").format(folder=folder),
                         o.param, self._to_project(o))
            elif o.drive in ("network", "removable", "synced"):                                         # 30
                severity = WARN if o.path.lower().endswith(".gpkg") else INFO
                self.add("out-network", severity, tr("{folder} is a network or synced folder: writing there is slow, "
                                                     "and a GeoPackage file may be damaged while it is synced.")
                         .format(folder=folder), o.param, self._to_project(o))
            if F.too_long(o.path):                                                                      # 31
                self.add("path-long", WARN, tr("The path is longer than 248 characters: some tools refuse it."),
                         o.param, self._to_project(o))

    def expected(self):                                                                                 # 32
        made = self.x.get("expected")
        if not made or not made["name"]:
            return
        kind = {"layer": tr("a layer"), "raster": tr("a raster"), "file": tr("a file")}.get(made["kind"])
        if kind is None:
            return
        main = self.main()
        n = self.processed(main) if main is not None else -1
        name = _name(made["name"])
        if made["one_to_one"] and n > 0 and not main.iterate:
            text = tr("Expected output: \u201c{name}\u201d, features: {n}.").format(name=name, n=_count(n))
        else:
            text = tr("Expected output: {kind} named \u201c{name}\u201d.").format(kind=kind, name=name)
        self.add("expected", INFO, text)

    # ---- the engine and the size (33 to 36) --------------------------------------------------------------------
    def cannot_run(self):                                                                               # 33
        reason = self.x.get("cannot")
        if not reason:
            return
        from .. import explain

        text = tr("This tool does not work on this computer: {reason}").format(reason=_name(explain.clean(reason)))
        fixes = []
        found = explain.explain_text(reason)
        if found:
            text += " " + found["fix"]
            if found["action"]:
                label = explain.Explainer.action_label(None, found["action"])
                if label:
                    fixes.append(Fix("explain", label, OPEN, {"explain": found["id"], "path": found["path"]}))
        self.add("cannot-run", STOP, text, "", fixes, True)

    def engine_says(self):                                                                              # 34
        message = self.x.get("engine")
        if message and not self.x.get("same"):
            self.add("engine", STOP, message)

    def large(self):                                                                                    # 35
        main = self.main()
        if main is None:
            return
        cells = main.size[0] * main.size[1] if main.kind == "raster" and main.size else 0
        n = self.processed(main) if main.kind in ("vector", "table") else -1
        pairs = False
        if self.f.alg_id in tables.PAIRWISE and n > 0:
            other = next((f for f in self.layers() if f is not main and f.kind == "vector"), None)
            m = self.processed(other) if other is not None else -1
            pairs = m > 0 and n * m >= PAIRS
        if not (pairs or n >= LARGE or cells >= CELLS):
            return
        size = (tr("Cells: {n}") if cells >= CELLS else tr("Features: {n}")).format(
            n=_count(cells if cells >= CELLS else n))
        seconds = self.x.get("estimate")
        if seconds is not None:
            minutes = _num(max(1, round(seconds / 60)), 0)
            text = tr("A large job ({size}). Expected time in minutes: about {t}, judging by an earlier run on this "
                      "computer.").format(size=size, t=minutes)
        else:
            text = tr("A large job ({size}). It may take minutes.").format(size=size)
        fixes = []
        if main.selected and not main.selected_only and main.param in self.x.get("boxed", ()):
            fixes.append(Fix("try-selected", tr("Try on the selected features first"), SET,
                             {"param": main.param, "selected": True}))
        self.add("large", WARN if pairs else INFO, text, main.param, fixes)

    def disk(self):                                                                                     # 36
        if not self.x.get("disk"):
            return
        need, free = self.x["disk"]

        def size(b):
            return _code(f"{fmt.number(round(b / 1024 ** 3, 1), 1)} GB")

        self.add("disk", WARN, tr("The disk may not be enough: the output is about {x} and {y} is free.").format(
            x=size(need), y=size(free)))

    # ---- all is well --------------------------------------------------------------------------------------------
    def all_well(self):
        main = self.main()
        if main is None or main.kind != "vector" or any(f.severity in (STOP, WARN) for f in self.out):
            return
        n = self.processed(main)
        if n <= 0 or main.crs is None or not main.crs.isValid():
            return
        parts = [tr("Features: {n}").format(n=_count(n))]
        if main.unit_m == 1.0 and main.true_metre:
            parts.append(tr("the system is in metres"))
        if self.x.get("geometry", {}).get(main.lid) in ("line", "polygon"):
            found = self.d["shapes"].get(main.lid)
            if found and not found[0]:
                parts.append(tr("all shapes are valid") if found[2] else
                             tr("no invalid shape in the first {n}").format(n=_count(found[1])))
        text = parts[0]
        for part in parts[1:]:
            text = tr("{a}, {b}").format(a=text, b=part)
        self.add("ok", OK, text + ".")


_RULES = ("cannot_run", "inputs", "shapes", "iterate", "changes_input", "no_crs", "distances", "datums",
          "different_systems", "apart", "raster_cells", "join_kinds", "missing_fields", "outputs", "shapefile_names",
          "expected", "engine_says", "large", "disk", "all_well")


def check(facts, deep=None):
    """-> [Finding], stops first. ``deep``: the answer of ``facts.deep_job``, when it has arrived."""
    c = _Check(facts, deep)
    for name in _RULES:
        try:
            getattr(c, name)()
        except Exception as e:  # noqa: BLE001 - a rule that fails says nothing and blocks nothing
            F.log("rule " + name, e)
    return sorted(c.out, key=lambda f: _ORDER[f.severity])
