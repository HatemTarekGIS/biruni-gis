"""Layers for the dashboard designer's tests: one with every column a template looks for, one with none, and a big one."""
import random

from qgis.core import QgsFeature, QgsField, QgsGeometry, QgsPointXY, QgsVectorLayer
from qgis.PyQt.QtCore import QDate, QMetaType

STATUS = ["Done", "Done", "Done", "In progress", "Pending", "Rejected"]
STATUS_AR = ["مكتمل", "مكتمل", "قيد التنفيذ", "معلق"]
DISTRICTS = ["North", "South", "East", "West", "Center", "Harbour", "Airport"]
USES = ["residential", "commercial", "industrial", "park", "school"]
SALES = ["Available", "Sold", "Sold", "Reserved"]
CONDITION = ["Good", "Good", "Fair", "Poor", "Critical"]
MATERIAL = ["PVC", "Steel", "Concrete", "HDPE"]
ORDERS = ["First order", "Second order", "Third order"]
SURVEYORS = ["Team A", "Team B", "Team C"]
PEOPLE = ["Ahmed Hassan", "Mona Said", "Omar Khaled", "Sara Adel", "Youssef Nabil", "Layla Fathy"]

FULL_FIELDS = [("id", "int"), ("name", "text"), ("owner", "text"), ("phone", "text"), ("status", "text"),
               ("district", "text"), ("land_use", "text"), ("area", "double"), ("price", "double"), ("severity", "text"),
               ("photo", "text"), ("surveyor", "text"), ("survey_date", "date"), ("condition", "text"),
               ("material", "text"), ("length", "double"), ("accuracy", "double"), ("elevation", "double"),
               ("class", "text"), ("reading", "double"), ("sale_status", "text"), ("notes", "text")]
TYPES = {"int": QMetaType.Type.Int, "text": QMetaType.Type.QString, "double": QMetaType.Type.Double,
         "date": QMetaType.Type.QDate}


def _geom(kind, rnd, i):
    x, y = 30 + rnd.random(), 29 + rnd.random()
    if kind == "point":
        return QgsGeometry.fromPointXY(QgsPointXY(x, y))
    if kind == "line":
        return QgsGeometry.fromPolylineXY([QgsPointXY(x, y), QgsPointXY(x + 0.002, y + 0.001), QgsPointXY(x + 0.004, y + 0.003)])
    s = 0.0015 * (1 + rnd.random())
    return QgsGeometry.fromPolygonXY([[QgsPointXY(x, y), QgsPointXY(x + s, y), QgsPointXY(x + s, y + s), QgsPointXY(x, y + s),
                                       QgsPointXY(x, y)]])


def make(kind, n, name, fields=FULL_FIELDS, seed=3, crs="EPSG:4326"):
    """A memory layer of n features with the given [(name, type)] columns, deterministic."""
    shape = {"point": "Point", "line": "LineString", "polygon": "Polygon"}[kind]
    lyr = QgsVectorLayer(f"{shape}?crs={crs}", name, "memory")
    pr = lyr.dataProvider()
    pr.addAttributes([QgsField(nm, TYPES[t]) for nm, t in fields])
    lyr.updateFields()
    rnd = random.Random(seed)
    names = [nm for nm, _t in fields]
    feats = []
    for i in range(n):
        row = {"id": i + 1, "name": f"P-{i + 1:05d}", "owner": PEOPLE[i % len(PEOPLE)] + f" {i % 97}", "phone": f"05{rnd.randrange(10**8, 10**9)}",
               "status": STATUS[i % len(STATUS)] if i % 5 else STATUS[0], "district": DISTRICTS[i % len(DISTRICTS)],
               "land_use": USES[i % len(USES)], "area": round(100 + rnd.random() * 900, 2),
               "price": round(50000 + rnd.random() * 400000, 0), "severity": ["Low", "Medium", "High"][i % 3],
               "photo": f"img/photo_{i % 40}.jpg" if i % 3 else "", "surveyor": SURVEYORS[i % 3],
               "survey_date": QDate(2026, 1 + i % 11, 1 + i % 27), "condition": CONDITION[i % 5],
               "material": MATERIAL[i % 4], "length": round(5 + rnd.random() * 120, 1),
               "accuracy": round(0.005 + rnd.random() * 0.05, 4), "elevation": round(20 + rnd.random() * 90, 2),
               "class": ORDERS[i % 3], "reading": round(5 + rnd.random() * 20, 2), "sale_status": SALES[i % 4],
               "notes": f"free text {i} " + "x" * (i % 7), "memo": f"note {i}"}
        f = QgsFeature(lyr.fields())
        f.setGeometry(_geom(kind, rnd, i))
        f.setAttributes([row.get(nm) for nm in names])
        feats.append(f)
        if len(feats) == 20000:
            pr.addFeatures(feats)
            feats = []
    if feats:
        pr.addFeatures(feats)
    lyr.updateExtents()
    return lyr


def make_sales(n, name="plots"):
    """A polygon layer shaped for the Sales template (status = Available/Sold/Reserved)."""
    fields = [("id", "int"), ("plot", "text"), ("status", "text"), ("price", "double"), ("area", "double"),
              ("block", "text"), ("buyer", "text"), ("mobile", "text")]
    lyr = QgsVectorLayer("Polygon?crs=EPSG:4326", name, "memory")
    pr = lyr.dataProvider()
    pr.addAttributes([QgsField(nm, TYPES[t]) for nm, t in fields])
    lyr.updateFields()
    rnd = random.Random(5)
    feats = []
    for i in range(n):
        f = QgsFeature(lyr.fields())
        f.setGeometry(_geom("polygon", rnd, i))
        f.setAttributes([i + 1, f"A-{i + 1}", SALES[i % 4], round(100000 + rnd.random() * 300000), round(200 + rnd.random() * 500, 1),
                         "B" + str(i % 5), PEOPLE[i % 6] + str(i % 30), f"01{rnd.randrange(10**8, 10**9)}"])
        feats.append(f)
    pr.addFeatures(feats)
    lyr.updateExtents()
    return lyr


def make_bare(kind, n, name="bare"):
    """Only an id and a free-text column: every template has to fall back."""
    return make(kind, n, name, fields=[("id", "int"), ("memo", "text")])
