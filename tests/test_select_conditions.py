r"""SELECT: conditions tree to expression text and back (text, number, date, null, lists, nested groups, odd names).

Run:  engine\bin\python-qgis.bat tests\test_select_conditions.py
"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))
sys.path.insert(0, os.path.join(HERE, "..", "app", "python"))

from biruni.ui_kit import testing  # noqa: E402

testing.boot("en")
check, done = testing.checker()
from qgis.core import QgsExpression, QgsFeature, QgsFeatureRequest, QgsVectorLayer  # noqa: E402
from qgis.PyQt.QtCore import QDate  # noqa: E402

from biruni.select_ui import conditions as cd  # noqa: E402
from biruni.select_ui.spec import Condition as C, Group as G, Spec  # noqa: E402

KINDS = {"name": "text", "n": "int", "x": "float", "d": "date", 'odd "field"': "text", "b": "bool"}
kind_of = KINDS.get

lyr = QgsVectorLayer('Point?crs=EPSG:4326&field=name:string&field=n:integer&field=x:double&field=d:date'
                     '&field=odd "field":string&field=b:boolean', "t", "memory")
ROWS = [("alpha", 1, 1.5, QDate(2024, 1, 10), "it's", True), ("Beta", 2, 2.5, QDate(2024, 2, 20), "50%", False),
        ("al_pha", 3, None, QDate(2025, 3, 5), "", True), (None, 4, 4.5, None, None, None),
        ("", 5, 5.5, QDate(2024, 2, 20), "a\\b", False), ("gamma", None, 0.5, QDate(2023, 12, 31), "x", None)]
feats = []
for i, r in enumerate(ROWS):
    f = QgsFeature(lyr.fields())
    f.setAttributes(list(r))
    feats.append(f)
lyr.dataProvider().addFeatures(feats)


def ids(expr):
    """Feature ids (1-based row numbers) the expression selects, evaluated by the engine."""
    req = QgsFeatureRequest().setFilterExpression(expr)
    return sorted(f.id() for f in lyr.getFeatures(req))


def cond(field, op, *values):
    return C(field, op, list(values))


def one(field, op, *values):
    return cd.to_expression(G("all", [cond(field, op, *values)]), kind_of)


# ---- text -------------------------------------------------------------------------------------------------------
check(ids(one("name", "is", "alpha")) == [1], f"text is: {one('name', 'is', 'alpha')}")
check(ids(one("name", "is_not", "alpha")) == [2, 3, 4, 5, 6], "text is not keeps the empty ones")
check(ids(one("name", "one_of", "alpha", "gamma")) == [1, 6], "text is one of")
check(ids(one("name", "contains", "ALP")) == [1], "contains ignores case")
check(ids(one("name", "contains", "_")) == [3], "contains: an underscore is only an underscore")
check(ids(one("odd \"field\"", "contains", "%")) == [2], "contains: a percent sign is only a percent sign")
check(ids(one("name", "starts_with", "al")) == [1, 3], "starts with")
check(ids(one("name", "empty")) == [4, 5], "text empty is NULL or empty text")
check(ids(one("name", "not_empty")) == [1, 2, 3, 6], "text not empty")
check(ids(one('odd "field"', "is", "it's")) == [1], "a quote in a value and a quote in a field name")
check(ids(one('odd "field"', "is", "a\\b")) == [5], "a backslash in a value")
check(cd.col('odd "field"') == '"odd ""field"""', f"quoted column name: {cd.col('odd \"field\"')}")
# ---- numbers ----------------------------------------------------------------------------------------------------
check(ids(one("n", "is", 2)) == [2] and ids(one("n", "is", "2")) == [2], "number is (number or text)")
check(ids(one("n", "gt", 3)) == [4, 5] and ids(one("n", "lt", 3)) == [1, 2], "greater / less")
check(ids(one("x", "between", 2, 5)) == [2, 4], "between")
check(ids(one("x", "between", 5, 2)) == [2, 4], "between with the limits the wrong way round")
check(ids(one("x", "empty")) == [3] and ids(one("n", "not_empty")) == [1, 2, 3, 4, 5], "number empty / not empty")
check(one("n", "gt", "abc") == "" and one("n", "gt") == "", "a value that is not a number gives no expression")
check(one("x", "is", 1.5) == '"x" = 1.5', f"decimal: {one('x', 'is', 1.5)}")
# ---- dates ------------------------------------------------------------------------------------------------------
check(ids(one("d", "before", "2024-02-01")) == [1, 6], "date before")
check(ids(one("d", "after", "2024-02-20")) == [3], "date after")
check(ids(one("d", "is", "2024-02-20")) == [2, 5], "date is")
check(ids(one("d", "between", "2024-01-10", "2024-02-20")) == [1, 2, 5], "date between, the last day included")
check(ids(one("d", "empty")) == [4], "date empty")
check(ids(one("d", "last_days", 100000)) == [1, 2, 3, 5, 6], "in the last N days")
check(ids(one("d", "last_days", 0)) == [], "in the last 0 days")
# ---- bool -------------------------------------------------------------------------------------------------------
check(ids(one("b", "is", "true")) == [1, 3] and ids(one("b", "is", "false")) == [2, 5], "bool is")
# ---- groups -----------------------------------------------------------------------------------------------------
g_all = G("all", [cond("n", "gt", 1), cond("name", "contains", "a")])
g_any = G("any", [cond("n", "is", 1), cond("n", "is", 5)])
check(ids(cd.to_expression(g_all, kind_of)) == [2, 3], "all of two")
check(ids(cd.to_expression(g_all, kind_of)) == sorted(ids(cd.to_expression(g_all, kind_of))), "ids sorted")
check(ids(cd.to_expression(g_any, kind_of)) == [1, 5], "any of two")
nested = G("all", [cond("x", "gt", 1), G("any", [cond("n", "is", 1), cond("n", "is", 5), cond("name", "is", "Beta")])])
check(ids(cd.to_expression(nested, kind_of)) == [1, 2, 5], f"a group inside a group: {cd.to_expression(nested, kind_of)}")
incomplete = G("all", [cond("n", "gt"), cond("name", "is", "alpha"), cond("", "is", "x")])
check(cd.to_expression(incomplete, kind_of) == "\"name\" = 'alpha'", "incomplete conditions are left out")
check(cd.to_expression(G(), kind_of) == "", "no condition, no expression")
check(not QgsExpression(cd.to_expression(nested, kind_of)).hasParserError(), "the text parses")

# ---- the way back -----------------------------------------------------------------------------------------------
back_ok = True
samples = [one("name", "is", "alpha"), one("name", "is_not", "alpha"), one("name", "one_of", "a", "b"),
           one("name", "contains", "a_b"), one("name", "starts_with", "x%"), one("name", "empty"), one("name", "not_empty"),
           one("n", "gt", 3), one("n", "is", 2), one("x", "between", 2, 5), one("x", "empty"), one("n", "not_empty"),
           one("d", "before", "2024-02-01"), one("d", "after", "2024-02-20"), one("d", "is", "2024-02-20"),
           one("d", "between", "2024-01-10", "2024-02-20"), one("b", "is", "true"),
           cd.to_expression(g_all, kind_of), cd.to_expression(g_any, kind_of), cd.to_expression(nested, kind_of)]
for s in samples:
    g = cd.parse(s, kind_of)
    again = cd.to_expression(g, kind_of) if g is not None else None
    if again is None or ids(again) != ids(s):
        back_ok = False
        print("   no way back:", s, "->", again)
check(back_ok, f"{len(samples)} expressions the tree wrote give the same ids when read back")
g = cd.parse("\"n\" > 3 AND \"name\" ILIKE '%a%'", kind_of)
check(g is not None and g.mode == "all" and [c.op for c in g.items] == ["gt", "contains"], "a hand-written AND reads back as two conditions")
g = cd.parse("\"n\" = 1 OR \"n\" = 5", kind_of)
check(g is not None and g.mode == "any" and len(g.items) == 2, "a hand-written OR reads back")
check(cd.parse("length(\"name\") > 3", kind_of) is None, "a function is not a simple condition (stays text)")
check(cd.parse("\"nope\" = 1", kind_of) is None, "an unknown field is refused")
check(cd.parse("\"n\" > ", kind_of) is None and cd.parse("", kind_of) is None, "broken or empty text is refused")
check(cd.parse('"name" <> \'a\'', kind_of) is None, "a bare <> is kept as text (it would change meaning)")

# ---- spec -------------------------------------------------------------------------------------------------------
sp = Spec("lid", nested, "", True, "near", "ref", True, False, 125.5, "add")
back = Spec.from_dict(__import__("json").loads(__import__("json").dumps(sp.to_dict())))
check(back == sp, "Spec survives JSON")
check(Spec.from_dict({"relation": "bogus", "behavior": "x", "distance": "abc"}).relation == "intersect", "Spec.from_dict repairs odd input")
check(nested.count() == 4 and G("all", [cond("n", "gt")]).count() == 0, "count() counts complete conditions only")
raise SystemExit(done())
