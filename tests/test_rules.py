r"""Tests for attribute rules.

Run:  engine\bin\python-qgis.bat tests\test_rules.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import (QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer,  # noqa: E402
                       QgsVectorLayerUtils)

app = QgsApplication([], True)
app.initQgis()

from biruni import rules  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        failures.append(msg)


lyr = QgsVectorLayer("Polygon?crs=EPSG:32636&field=code:integer&field=use:string&field=floors:integer"
                     "&field=area:double&field=owner:string&field=created:datetime", "parcels", "memory")
QgsProject.instance().addMapLayer(lyr)
rules.apply_rules(lyr, {
    "code": rules.FieldRule(required=True, unique=True, auto="number"),
    "use": rules.FieldRule(required=True, values=["سكني", "تجاري", "Mixed"]),
    "floors": rules.FieldRule(minimum=1, maximum=30),
    "area": rules.FieldRule(auto="area"),
    "created": rules.FieldRule(auto="created"),
})
back = rules.read_rules(lyr)
check(back["code"].required and back["code"].unique and back["code"].auto == "number", "required + unique + numbering read back")
check(back["use"].values == ["سكني", "تجاري", "Mixed"], "allowed values read back (Arabic kept)")
check(back["floors"].minimum == 1 and back["floors"].maximum == 30, "range read back")
check(back["area"].auto == "area" and back["created"].auto == "created", "automatic values read back")
check(back["owner"].is_empty(), "untouched field has no rules")


def feature(code, use, floors):
    f = QgsVectorLayerUtils.createFeature(lyr, QgsGeometry.fromWkt(
        "POLYGON((0 0, 20 0, 20 30, 0 30, 0 0))"), {})
    if code is not None:
        f["code"] = code
    f["use"] = use
    f["floors"] = floors
    return f


def valid(f, name):
    return QgsVectorLayerUtils.validateAttribute(lyr, f, lyr.fields().indexFromName(name))[0]


lyr.startEditing()
f1 = feature(None, "سكني", 4)
check(f1["code"] == 1, "next number starts at 1")
check(abs(f1["area"] - 600) < 1e-6, "area filled automatically (600 m²)")
check(not f1["created"] is None, "creation date filled")
check(valid(f1, "use") and valid(f1, "floors"), "valid feature passes")
lyr.addFeature(f1)
lyr.commitChanges()
lyr.startEditing()
f2 = feature(None, "صناعي", 45)
check(f2["code"] == 2, "next number continues (2)")
check(not valid(f2, "use"), "value outside the list rejected")
check(not valid(f2, "floors"), "value above the range rejected")
f3 = feature(1, "تجاري", 2)
check(not valid(f3, "code"), "duplicate code rejected")
f4 = feature(5, None, None)
check(not valid(f4, "use") and valid(f4, "floors"), "required empty rejected, optional empty allowed")
lyr.rollBack()

# geometry change keeps the area current
lyr.startEditing()
fid = next(lyr.getFeatures()).id()
lyr.changeGeometry(fid, QgsGeometry.fromWkt("POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))"))
lyr.commitChanges()
check(abs(lyr.getFeature(fid)["area"] - 100) < 1e-6, "area updated after reshaping (100 m²)")

# removing rules
rules.apply_rules(lyr, {"floors": rules.FieldRule(), "use": rules.FieldRule()})
back = rules.read_rules(lyr)
check(back["floors"].is_empty() and back["use"].is_empty(), "rules removed cleanly")
check(lyr.constraintExpression(lyr.fields().indexFromName("use")) == "", "constraint expression cleared")

lyr.startEditing()
lyr.changeAttributeValue(fid, lyr.fields().indexFromName("floors"), 99)
lyr.commitChanges()
rules.apply_rules(lyr, {"floors": rules.FieldRule(maximum=30)})
check(len(rules.problems(lyr)) == 1, "existing features that break a new rule are found")

# ---- the form never changes a number nobody touched (qgis/QGIS #67586) -----------------------------------------
import tempfile  # noqa: E402

from qgis.core import QgsEditorWidgetSetup, QgsVectorFileWriter  # noqa: E402
from qgis.gui import QgsAttributeForm, QgsGui  # noqa: E402

QgsGui.editorWidgetRegistry().initEditors()
src = QgsVectorLayer("Point?field=n:double&field=t:string", "x", "memory")
src.dataProvider().addFeatures([QgsVectorLayerUtils.createFeature(src, QgsGeometry.fromWkt("POINT(1 1)"), {1: "a"})
                                for _ in range(3)])
STORED = [1234567.891234, 30.123456789012, None]


def numbers_layer(name):
    path = os.path.join(tempfile.mkdtemp(), name + ".gpkg")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    QgsVectorFileWriter.writeAsVectorFormatV3(src, path, QgsProject.instance().transformContext(), opts)
    out = QgsVectorLayer(path, name, "ogr")
    i = out.fields().indexOf("n")
    out.dataProvider().changeAttributeValues({f.id(): {i: v} for f, v in zip(list(out.getFeatures()), STORED)
                                              if v is not None})
    return QgsVectorLayer(path, name, "ogr")


def after_editing_another_field(layer):
    layer.startEditing()
    for ft in list(layer.getFeatures()):
        form = QgsAttributeForm(layer, ft)
        form.show()
        app.processEvents()
        form.changeAttribute("t", "b")
        form.save()
    layer.commitChanges()
    return [None if f.isUnsetValue(f.fieldNameIndex("n")) or not isinstance(f["n"], float) else f["n"]
            for f in layer.getFeatures()], {f["t"] for f in layer.getFeatures()}


num = numbers_layer("numbers")
rules.apply_rules(num, {"n": rules.FieldRule(minimum=0, maximum=2000000.5)})
check(rules.read_rules(num)["n"].maximum == 2000000.5, "a limit keeps all its digits")
got, texts = after_editing_another_field(num)
check(got == STORED, f"stored numbers are as they were after another field was edited ({got})")
low = numbers_layer("low")
rules.apply_rules(low, {"n": rules.FieldRule(minimum=0, maximum=40)})
got, _texts = after_editing_another_field(low)
check(got == STORED, f"a stored number outside the limits is never moved ({got})")

old = numbers_layer("old")      # a project of an earlier version: the Range box of this tool
i = old.fields().indexOf("n")
rules.apply_rules(old, {"n": rules.FieldRule(minimum=0, maximum=40)})
old.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Range", {"Min": 0.0, "Max": 40.0, "Style": "SpinBox"}))
check(rules.make_number_boxes_safe([old, None]) == 1 and old.editorWidgetSetup(i).type() == "TextEdit",
      "a box made by an earlier version becomes a plain box")
check(rules.read_rules(old)["n"].maximum == 40 and rules.read_rules(old)["n"].minimum == 0, "its limits stay")
mine = numbers_layer("mine")
mine.setEditorWidgetSetup(i, QgsEditorWidgetSetup("Range", {"Min": 0.0, "Max": 40.0}))
check(rules.make_number_boxes_safe([mine]) == 0, "a Range box chosen by the user is left alone")

print("\nALL PASSED" if not failures else f"\n{len(failures)} FAILED")
sys.exit(1 if failures else 0)
