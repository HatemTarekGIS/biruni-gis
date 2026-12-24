"""An imported ModelBuilder model must do what the ArcGIS model does, or say which step it did not convert.

Small toolboxes are made here and their models run on real geometry; the expected numbers are worked out by hand
(a 5 km buffer around a point has an area of about pi x 5000^2 square meters, and so on).

Run:  engine\\bin\\python-qgis.bat tests\\test_modelbuilder_fidelity.py
"""
import json
import math
import os
import sys
import tempfile
import zipfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp(prefix="biruni_mbf_profile_")
app = QgsApplication([], False)
app.initQgis()
sys.path.append(QgsApplication.prefixPath() + "/python/plugins")
import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402

Processing.initialize()
from qgis.core import (QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature,  # noqa: E402
                       QgsGeometry, QgsVectorLayer)

from biruni.migrate import modelbuilder as mb  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


tmp = tempfile.mkdtemp(prefix="biruni_mbf_")


def layer(kind, rows, name="l"):
    lyr = QgsVectorLayer(f"{kind}?crs=EPSG:32637&field=name:string&field=a:integer", name, "memory")
    feats = []
    for wkt, text, a in rows:
        f = QgsFeature(lyr.fields())
        f.setAttributes([text, a])
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        feats.append(f)
    lyr.dataProvider().addFeatures(feats)
    return lyr


def square(x, y, s=10):
    return f"POLYGON(({x} {y},{x + s} {y},{x + s} {y + s},{x} {y + s},{x} {y}))"


parcels = layer("Polygon", [(square(500000 + 100 * i, 2400000), "AB"[i % 2], i) for i in range(20)])
road = layer("LineString", [("LINESTRING(500000 2399990, 500300 2399990)", "r", 1)])


def var(vid, kind, value="", param=None):
    v = {"id": vid, "title": f"v{vid}", "datatype": {"type": kind}, "value": value}
    if param:
        v.update(connection_type="Parameter", param_name=param)
    return v


def el(eid, direction=None):
    d = {"element_id": eid}
    if direction:
        d["direction"] = direction
    return d


def val(v):
    return {"value": v}


def convert(name, variables, processes):
    path = os.path.join(tmp, name + ".atbx")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("toolbox.content", json.dumps({"displayname": name, "toolsets": {}}))
        z.writestr("M.tool/tool.content", json.dumps({"type": "ModelTool", "displayname": "M"}))
        z.writestr("M.tool/tool.model", json.dumps({"variables": variables, "processes": processes}))
    return mb.convert_model(mb.read_toolbox(path).tools[0], path)


def run(conv, **inputs):
    """Run the model on the given inputs -> its first result."""
    alg = conv.algorithm
    # as the model's window fills it in: every input at its default, every result in a temporary layer
    params = {d.name(): "TEMPORARY_OUTPUT" if d.isDestination() else d.defaultValue()
              for d in alg.parameterDefinitions() if d.isDestination() or d.defaultValue() is not None}
    params.update(inputs)
    res = processing.run(alg, params)
    return next(v for k, v in res.items() if isinstance(v, QgsVectorLayer))


FEATURES = var("1", "GPFeatureLayer", param="Input")
OUT = var("9", "DEFeatureClass", param="Result")


def step(tool, **params):
    return {"id": "30", "title": tool, "system_tool": tool, "params": params}


def notes(conv):
    return conv.warnings + [n for s in conv.steps for n in s.notes]


# ---- distances given in kilometers or feet -----------------------------------
for text, metres in (("5 Kilometers", 5000.0), ("100 FeetInt", 30.48), ("50 Meters", 50.0)):
    for kind in ("GPLinearUnit", "GPString"):
        conv = convert("dist", [FEATURES, var("3", kind, text, "Distance"), OUT], [step(
            "analysis.Buffer", in_features=el("1"), buffer_distance_or_field=el("3"),
            out_feature_class=el("9", "out"))])
        default = conv.algorithm.parameterDefinition("distance").defaultValue()
        check(default is not None and abs(float(default) - metres) < 1e-6,
              f"{kind} {text}: the input's default is {default} m")
        if metres == 5000.0:
            out = run(conv, input=road)
            area = sum(f.geometry().area() for f in out.getFeatures())
            want = 2 * 5000 * 300 + math.pi * 5000 ** 2  # a 300 m line: two sides and two half circles
            check(abs(area - want) / want < 0.01, f"the model really buffers 5 km ({area:,.0f} / {want:,.0f} m2)")
            check(any("meters" in n for n in notes(conv)) and "meters" in conv.inputs[1][1],
                  "the conversion and the input say the number is in meters")

# ---- NOT within a distance ---------------------------------------------------
NEAR = var("2", "GPFeatureLayer", param="Roads")


def select(overlap, distance, invert, kind="management.SelectLayerByLocation"):
    return convert("sel", [FEATURES, NEAR, OUT], [step(
        kind, in_layer=el("1"), overlap_type=val(overlap), select_features=el("2"), search_distance=val(distance),
        selection_type=val("NEW_SELECTION"), invert_spatial_relationship=val(invert),
        out_layer_or_view=el("9", "out"))])


ids = lambda lyr: sorted(f["a"] for f in lyr.getFeatures())  # noqa: E731
inside = ids(run(select("WITHIN_A_DISTANCE", "100 Meters", "NOT_INVERT"), input=parcels, roads=road))
outside = ids(run(select("WITHIN_A_DISTANCE", "100 Meters", "INVERT"), input=parcels, roads=road))
# parcel i starts at 100 i; the road ends at x = 300 and lies 10 m below: parcels 0 to 3 are within 100 m
check(inside == [0, 1, 2, 3], f"within 100 m: {inside}")
check(outside == list(range(4, 20)), f"NOT within 100 m is the other parcels: {outside}")
outside = ids(run(select("INTERSECT", "0.1 Kilometers", "true"), input=parcels, roads=road))
check(outside == list(range(4, 20)), f"intersect with a search distance, inverted: {outside}")
conv = select("CONTAINS", "", "INVERT")
check(conv.unmapped == ["management.SelectLayerByLocation"], "NOT contains is kept as a step to do by hand")

# ---- NOT (where clause) typed into a model input -----------------------------
conv = convert("attr", [FEATURES, var("4", "GPSQLExpression", "a > 3", "Where"), OUT], [step(
    "management.SelectLayerByAttribute", in_layer_or_view=el("1"), where_clause=el("4"),
    invert_where_clause=val("INVERT"), selection_type=val("NEW_SELECTION"), out_layer_or_view=el("9", "out"))])
check(conv.unmapped == ["management.SelectLayerByAttribute"], "an inverted filter from a model input is not dropped")
conv = convert("copy", [FEATURES, var("4", "GPSQLExpression", "a > 3", "Where"), OUT], [step(
    "conversion.ExportFeatures", in_features=el("1"), where_clause=el("4"), out_features=el("9", "out"))])
got = ids(run(conv, input=parcels, where="a > 17"))
check(got == [18, 19], f"Export Features keeps the filter given by a model input: {got}")

# ---- dissolve fields given by a model input ----------------------------------
conv = convert("diss", [FEATURES, var("5", "Field", "name", "DissolveBy"), OUT], [step(
    "management.Dissolve", in_features=el("1"), dissolve_field=el("5"), out_feature_class=el("9", "out"))])
out = run(conv, input=parcels)
check(out.featureCount() == 2, f"dissolved by the field of the model input: {out.featureCount()} features")

# ---- an option from a model input that no step can take -----------------------
conv = convert("opt", [FEATURES, var("3", "GPString", "FLAT", "EndType"), OUT], [step(
    "analysis.Buffer", in_features=el("1"), buffer_distance_or_field=val("10 Meters"), line_end_type=el("3"),
    out_feature_class=el("9", "out"))])
check(any("line_end_type" in n for n in notes(conv)), f"an input that changes nothing is named: {notes(conv)}")

# ---- field calculations ------------------------------------------------------
target = layer("Polygon", [(square(0, 0), "x", 3)])
context = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(target))
context.setFeature(next(target.getFeatures()))


def value(text):
    e = QgsExpression(text)
    return "parser error" if e.hasParserError() else e.evaluate(context)


for src, want, exact in (("!shape.area!", 100.0, True), ("!Shape.length!/10", 4.0, True),
                         ("!shape.area@SQUAREMETERS!", 100.0, True), ("!shape.area@HECTARES!", 0.01, False),
                         ("!shape.length@KILOMETERS! * 1000", 40.0, False), ("!a! ** 2", 9, True),
                         ("!a! ** 2 ** 2", 81, True), ("!a! != 3", 0, True), ("!name! != None", 1, True)):
    text, ok = mb.python_to_expression(src)
    got = value(text)
    # a unit is right only on a layer in meters, so it is always shown to be checked
    exact = exact and "@" not in src
    check(got == want and ok == exact, f"{src} -> {text} = {got} (exact={ok})")
for src in ("!shape.centroid.x!", "-!a! ** 2", "!a! % 2", "math.pi * !a!", "myFunction(!a!)", "!a! if !a! else 0",
            "!a! <> "):
    check(not mb.python_to_expression(src)[1], f"not reported exact: {src}")
for src, want in (('$feature.name + " m"', "x m"), ('$feature.a == 3 && $feature.name != "y"', 1)):
    text, ok = mb.arcade_to_expression(src)
    check(ok and value(text) == want, f"Arcade {src} -> {text} = {value(text)}")
for src in ("Area($feature, 'square-meters')", "var x = 1; return x", "$feature.a * PI"):
    check(not mb.arcade_to_expression(src)[1], f"not reported exact: {src}")
conv = convert("calc", [FEATURES, OUT], [step(
    "management.CalculateField", in_table=el("1"), field=val("m2"), expression=val("!shape.area!"),
    expression_type=val("PYTHON3"), field_type=val("DOUBLE"), out_table=el("9", "out"))])
got = [f["m2"] for f in run(conv, input=target).getFeatures()]
check(got == [100.0] and not any("check" in n for n in notes(conv)), f"the area column holds the area: {got}")
conv = convert("sql", [FEATURES, OUT], [step(
    "analysis.Select", in_features=el("1"), where_clause=val("d > date '2020-01-01' AND CHAR_LENGTH(name) > 1"),
    out_feature_class=el("9", "out"))])
check(any("check the converted expression" in n for n in notes(conv)), "SQL that does not parse is flagged")

# ---- the readiness scan judges a toolbox by what its import will do ----------
from biruni.migrate import scanner  # noqa: E402

select("CONTAINS", "", "INVERT")  # every tool is a known one, but this step cannot be converted
item = scanner.analyse_toolbox(os.path.join(tmp, "sel.atbx"))
check(item.status == "needs" and item.counts["converted_steps"] == 0, f"not 100%: {item.status} {item.note}")
select("WITHIN_A_DISTANCE", "100 Meters", "")
item = scanner.analyse_toolbox(os.path.join(tmp, "sel.atbx"))
check(item.status == "changes" and item.counts["converted_steps"] == 1,
      f"converted with notes is 'works with changes', not 100%: {item.status}")

# ---- a label class filter written for ArcGIS ---------------------------------
from biruni.arcgis.cim import Converter  # noqa: E402

classes = [{"expression": "$feature.name", "expressionEngine": "Arcade", "whereClause": "[a] > 1"}]
conv_ = Converter()
labels = conv_.labeling(classes, parcels.geometryType())  # kept: the rules live inside it
rule = labels.rootRule().children()[0]
check(rule.filterExpression() == '"a" > 1' and not conv_.warnings, f"[field] filter translated: {rule.filterExpression()}")
classes[0]["whereClause"] = "d > date '2020-01-01'"
conv_.labeling(classes, parcels.geometryType())
check(any("filter" in w for w in conv_.warnings), "a filter that cannot be read is named")

print("FAILED: %d" % len(failures) if failures else "ALL PASS")
sys.exit(1 if failures else 0)
