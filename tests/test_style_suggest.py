r"""Style: the pure rules. Suggestions for 12 field profiles, class breaks from a summary, the colour sets.

Run:  engine\bin\python-qgis.bat tests\test_style_suggest.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import style_testlib as T  # noqa: E402

app = T.boot("en")
from biruni.map_studio import palettes, themes  # noqa: E402
from biruni.style_ui import classes, sets, suggest  # noqa: E402
from biruni.ui_kit import testing  # noqa: E402

check, done = testing.checker()


def prof(distinct, unique=False, nulls=0, capped=False):
    return {"distinct": distinct, "unique": unique, "numeric": False, "nulls": nulls, "capped": capped}


def cards_of(found):
    return [(s.card, s.field) for s in found]


# ---- twelve cases ---------------------------------------------------------------------------------------------
# 1. polygons: a use field with 7 types and a rate field
f = [("id", "int", "id"), ("use", "text", "use"), ("density", "float", "density")]
p = {"id": prof(500, True), "use": prof(7), "density": prof(480)}
got = cards_of(suggest.suggest("polygon", p, f, 500))
check(("type", "use") in got and ("color", "density") in got, f"1: type by use and colour by density -> {got}")
check(all(x[1] != "id" for x in got), "1: the id field is never suggested")

# 2. an id-like field by name, even when not unique in the sample
f = [("FID", "int", "FID"), ("OBJECTID", "int", "OBJECTID"), ("parcel_id", "text", "parcel_id")]
p = {"FID": prof(40), "OBJECTID": prof(40), "parcel_id": prof(40)}
check(suggest.suggest("polygon", p, f, 400) == [], "2: id names (FID, OBJECTID, parcel_id) give nothing")

# 3. two types: yes. one type: no. thirteen types: no
f = [("a", "text", "a"), ("b", "text", "b"), ("c", "text", "c")]
p = {"a": prof(2), "b": prof(1), "c": prof(13)}
got = cards_of(suggest.suggest("polygon", p, f, 500))
check(got == [("type", "a")], f"3: 2 types yes, 1 and 13 no -> {got}")

# 4. 12 types is the edge that is still in
got = cards_of(suggest.suggest("polygon", {"a": prof(12)}, [("a", "text", "a")], 500))
check(got == [("type", "a")], "4: 12 types are suggested")

# 5. a whole-number class field with 5 values is a type, not a number
got = cards_of(suggest.suggest("polygon", {"cls": prof(5)}, [("cls", "int", "cls")], 500))
check(got == [("type", "cls")], "5: small integers give by type")

# 6. a count on points gives size
got = cards_of(suggest.suggest("point", {"pop": prof(300)}, [("pop", "int", "pop")], 300))
check(got and got[0] == ("size", "pop"), f"6: a count on points gives size first -> {got}")

# 7. a count on polygons gives colour (never size)
got = cards_of(suggest.suggest("polygon", {"pop": prof(300)}, [("pop", "int", "pop")], 300))
check(got == [("color", "pop")], f"7: a count on polygons gives colour only -> {got}")

# 8. a rate on lines gives colour
got = cards_of(suggest.suggest("line", {"traffic_rate": prof(300)}, [("traffic_rate", "float", "traffic_rate")], 300))
check(got == [("color", "traffic_rate")], f"8: a rate on lines gives colour -> {got}")

# 9. big point layers get heat and cluster first
got = cards_of(suggest.suggest("point", {"kind": prof(4)}, [("kind", "text", "kind")], 20000))
check(got[:2] == [("heat", ""), ("cluster", "")], f"9: more than 5,000 points give heat and clusters first -> {got}")
got = cards_of(suggest.suggest("point", {"kind": prof(4)}, [("kind", "text", "kind")], 4000))
check(("heat", "") not in got, "9: 4,000 points do not")

# 10. all null or a date or a field that is only null: nothing
f = [("d", "date", "d"), ("e", "text", "e"), ("o", "other", "o")]
p = {"d": prof(300), "e": prof(5, nulls=500), "o": prof(5)}
check(suggest.suggest("polygon", p, f, 500) == [], "10: dates, all-null and other kinds give nothing")

# 11. never more than four chips
f = [(f"t{i}", "text", f"t{i}") for i in range(6)] + [(f"r{i}_rate", "float", f"r{i}_rate") for i in range(6)]
p = {n: prof(6) if n.startswith("t") else prof(400) for n, _k, _a in f}
check(len(suggest.suggest("point", p, f, 30000)) == 4, "11: at most four suggestions")

# 12. a name field with every value different is an id, a type word raises the score
f = [("name", "text", "name"), ("zone", "text", "zone"), ("misc", "text", "misc")]
p = {"name": prof(400, True), "zone": prof(6), "misc": prof(6)}
got = cards_of(suggest.suggest("polygon", p, f, 400))
check(got[0] == ("type", "zone") and ("type", "name") not in got, f"12: zone beats misc, name is an id -> {got}")

check(suggest.fields_for("type", [("a", "text", ""), ("b", "float", ""), ("c", "int", "")]) == ["a", "c"],
      "fields_for: types take text and whole numbers")
check(suggest.fields_for("color", [("a", "text", ""), ("b", "float", ""), ("c", "int", "")]) == ["b", "c"],
      "fields_for: colour takes numbers")

# ---- class breaks from a summary --------------------------------------------------------------------------------
even = {"min": 0.0, "max": 100.0, "bins": [10] * 24}
b = classes.breaks(even, 5, "equal")
check([round(x) for x in b] == [0, 20, 40, 60, 80, 100], f"equal breaks -> {b}")
q = classes.breaks(even, 4, "quantile")
check([round(x) for x in q] == [0, 25, 50, 75, 100], f"quantile breaks on even data -> {q}")
skew = {"min": 0.0, "max": 240.0, "bins": [200, 100, 50, 30, 20, 10, 5, 3, 2, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1]}
check(classes.skew_from_bins(skew) > 1.5 and classes.choose(skew)[0] == "quantile", "a long right tail chooses quantile")
check(classes.choose(even)[0] == "equal", "even data chooses equal interval")
q = classes.breaks(skew, 5, "quantile")
check(q[1] < 30 and q == sorted(q), f"quantile on skewed data starts low and rises -> {[round(x, 1) for x in q]}")
two = {"min": 0.0, "max": 100.0, "bins": [100 if i < 6 else 100 if i > 17 else 0 for i in range(24)]}
j = classes.breaks(two, 2, "jenks")
check(len(j) == 3 and 20 < j[1] < 80, f"natural breaks fall in the gap of two groups -> {[round(x, 1) for x in j]}")
bounds, dec, m = classes.classify({"min": 3.2, "max": 987.0, "bins": [10] * 24}, 5, "equal")
check(bounds == sorted(bounds) and bounds[0] <= 3.2 and bounds[-1] >= 987.0 and len(set(bounds)) == len(bounds),
      f"rounded bounds cover the range and rise -> {bounds}")
check(classes.classify({"min": 5.0, "max": 5.0, "bins": [3] + [0] * 23}, 5)[0][0] < classes.classify(
    {"min": 5.0, "max": 5.0, "bins": [3] + [0] * 23}, 5)[0][-1], "a single value still gives one class")
check(" - " in classes.label(1000, 2500.5, 1) and "–" not in classes.label(1, 2, 0), "labels use a plain hyphen")

# ---- the colour sets --------------------------------------------------------------------------------------------
check(set(sets.KEYS) == {"safe", "print", "vivid"}, "three sets")
safe = sets.stops_for("type", sets.SAFE)
tuned = palettes.make_accessible(["#1b9e77", "#d95f02", "#7570b3", "#e7298a", "#66a61e", "#e6ab02", "#a6761d", "#666666"])
check([c.lower() for c in safe] == [c.lower() for c in tuned], "the safe set is ColorBrewer Dark2 after make_accessible")
pairs = [(a, b) for i, a in enumerate(safe) for b in safe[i + 1:]]
check(min(themes.delta_e(a, b) for a, b in pairs) >= 18, "safe set: colours differ enough")
check(min(themes.delta_e(themes.simulate(a, d), themes.simulate(b, d)) for a, b in pairs
          for d in themes.DEFICIENCIES) >= 10, "safe set: they still differ for colour blind readers")
for key in sets.KEYS:
    got = sets.type_colours(key, 20)
    check(len(got) == 20 and len(set(got)) == 20, f"{key}: 20 types get 20 different colours")
    n = sets.number_colours(key, 5)
    lum = [themes.relative_luminance(c) for c in n]
    check(all(a > b for a, b in zip(lum, lum[1:])), f"{key}: number colours fall in lightness, so grey print keeps the order")
check(sets.ramp("number", sets.SAFE).color(0.0).name().lower() == "#ffffcc", "the ramp starts at the first colour")
check(sets.ramp("heat", sets.VIVID, True).color(0.0).alpha() == 0, "the heat ramp starts transparent")
raise SystemExit(done())
