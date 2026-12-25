r"""What comes after a first return: a question left for later, a column added or renamed, a pasted feature
(findings 2, 3, 7 and 10 of the review of 0.11.0).

Run:  engine\bin\python-qgis.bat tests\test_merge3_waiting.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from merge3_roads import app, check, done, section, work, diwan_file, edit_copy, main_rows, ogr  # noqa

from biruni.merge3 import model, record, ticket  # noqa: E402
from biruni.merge3.model import NEW, OURS, THEIRS  # noqa: E402
from biruni.merge3.roads import diwan_road as road  # noqa: E402

FIELDS = (("n", ogr.OFTInteger), ("owner", ogr.OFTString), ("secret", ogr.OFTString))


def file(name, count=5):
    return diwan_file(name, ogr.wkbPoint, [(f"POINT({500000 + i * 10} 2700000)",
                                            {"n": i, "owner": f"o{i}", "secret": f"s{i}"}) for i in range(count)],
                      FIELDS)


def export(p, ext=".gpkg", **kw):
    c = os.path.splitext(p)[0] + "_copy" + ext
    road.export(p, "t", c, **kw)
    return c


def put(n, column, value, create=False, kind=ogr.OFTString):
    def fn(lyr):
        if create and lyr.GetLayerDefn().GetFieldIndex(column) < 0:
            lyr.CreateField(ogr.FieldDefn(column, kind))
        for f in lyr:
            if f.GetField("n") == n:
                if value is None:
                    f.SetFieldNull(column)
                else:
                    f.SetField(column, value)
                lyr.SetFeature(f)
    return fn


def add_point(n, x, **attrs):
    def fn(lyr):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({x} 2700000)"))
        f.SetField("n", n)
        for k, v in attrs.items():
            f.SetField(k, v)
        lyr.CreateFeature(f)
    return fn


def paste(of, x, **attrs):
    """What copy and paste does: every value, the id too; a new row number."""
    def fn(lyr):
        src = next(f for f in lyr if f.GetField("n") == of)
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetFrom(src)
        f.SetFID(-1)
        f.SetGeometry(ogr.CreateGeometryFromWkt(f"POINT({x} 2700000)"))
        for k, v in attrs.items():
            f.SetField(k, v)
        lyr.CreateFeature(f)
    return fn


def features(p):
    """[(row number, n, owner, secret)] of the main table."""
    ds = ogr.Open(p)
    out = sorted((f.GetFID(), f.GetField("n"), f.GetField("owner"),
                  f.GetField("secret") if f.IsFieldSetAndNotNull("secret") else None) for f in ds.GetLayerByName("t"))
    ds = None
    return out


def remove(n):
    def fn(lyr):
        for fid in [f.GetFID() for f in lyr if f.GetField("n") == n]:
            lyr.DeleteFeature(fid)
    return fn


def ids(p):
    from biruni.diwan.store import Diwan
    with Diwan(p) as d:
        return d.ids("t")


def bring(p, c, answers=None, show=False):
    """-> (counts of questions by kind, applied). ``answers``: {kind: choice}."""
    plan = road.plan_return(p, "t", c, work)
    kinds = {}
    for g in plan.groups():
        kinds[g.kind] = kinds.get(g.kind, 0) + g.count
        if answers and g.kind in answers:
            plan.answer(answers[g.kind], like=g.like)
    applied = road.apply_return(p, "t", plan, "me")
    plan.close()
    check(not applied.warnings, f"nothing to warn of {applied.warnings}")
    return kinds, applied


def waiting(p):
    return record.waiting_count(p)


def later(p, answers, table="t"):
    """Answer the waiting questions from the record. -> [(kind, field, ours, theirs)] that were asked."""
    plan = record.waiting_plan(p, table, "diwan", work)
    asked = []
    for g in plan.groups():
        for r in plan.rows(g.like, 0, 50):
            asked.append((r.kind, r.field, r.ours, r.theirs))
        choice = answers.get(g.kind)
        if choice:
            plan.answer(choice, like=g.like)
    applied = road.apply_return(p, "t", plan, "me")
    plan.close()
    check(not applied.warnings, f"nothing to warn of {applied.warnings}")
    return asked


# ---- finding 3 ---------------------------------------------------------------------------------------------------------
def a_value_that_waits():
    p = file("w_value")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(p, put(1, "owner", "office"))
    bring(p, c)
    check(main_rows(p)[1]["owner"] == "office" and waiting(p) == 1, f"left for later: one waits ({waiting(p)})")
    kinds, _a = bring(p, c)
    check(kinds == {"FIELD": 1} and waiting(p) == 1, f"the copy again: asked again, counted once ({kinds})")
    edit_copy(p, put(1, "owner", "office, second"))
    asked = later(p, {})
    check(asked == [("FIELD", "owner", "office, second", "field")], f"asked with the value of now ({asked})")
    asked = later(p, {"FIELD": THEIRS})
    check(main_rows(p)[1]["owner"] == "field" and waiting(p) == 0, "answered from the record: written")
    check(not record.questions(p), "no question of it is open in the record")
    edit_copy(p, put(1, "owner", "office, third"))
    kinds, _a = bring(p, c)
    check(not kinds and main_rows(p)[1]["owner"] == "office, third", f"a decided one is not asked again ({kinds})")


def refused_is_remembered():
    p = file("w_refused")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(p, put(1, "owner", "office"))
    bring(p, c)
    later(p, {"FIELD": OURS})
    kinds, _a = bring(p, c)
    check(not kinds and waiting(p) == 0 and main_rows(p)[1]["owner"] == "office", f"refused stays refused ({kinds})")
    edit_copy(c, put(1, "owner", "field, again"))
    kinds, _a = bring(p, c)
    check(kinds == {"FIELD": 1}, f"a new value in the copy is asked ({kinds})")


def other_columns_of_a_waiting_feature():
    p = file("w_mixed")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(c, put(1, "secret", "from field"))
    edit_copy(p, put(1, "owner", "office"))
    bring(p, c)
    check(main_rows(p)[1]["secret"] == "from field", "what needs no decision is applied")
    edit_copy(p, put(1, "secret", "office after"))
    kinds, _a = bring(p, c)
    check(kinds == {"FIELD": 1} and main_rows(p)[1]["secret"] == "office after",
          f"the applied column is not asked about again ({kinds})")


def a_new_feature_that_waits():
    p = file("w_new")
    c = export(p, ".geojson")
    j = json.load(open(c, encoding="utf-8"))
    j["features"].append({"type": "Feature", "properties": {"n": 99, "owner": "born"},
                          "geometry": {"type": "Point", "coordinates": [500099.0, 2700000.0, 4.5]}})
    json.dump(j, open(c, "w", encoding="utf-8"))
    kinds, _a = bring(p, c)
    check(kinds == {"HEIGHTS": 1} and waiting(p) == 1 and 99 not in main_rows(p), f"held ({kinds})")
    kinds, _a = bring(p, c)
    check(kinds == {"HEIGHTS": 1} and waiting(p) == 1, f"the copy again: still offered ({kinds})")
    later(p, {"HEIGHTS": THEIRS})
    check(main_rows(p)[99]["owner"] == "born" and waiting(p) == 0, "added whole from the record")
    kinds, _a = bring(p, c)
    check(sorted(main_rows(p)) == [0, 1, 2, 3, 4, 99], f"not added twice ({sorted(main_rows(p))}, {kinds})")


def deletions_that_wait():
    p = file("w_del")
    c = export(p)
    edit_copy(c, remove(2))
    edit_copy(p, put(2, "owner", "changed here"))
    bring(p, c)
    check(2 in main_rows(p) and waiting(p) == 1, "deleted there, changed here: waits")
    kinds, _a = bring(p, c)
    check(kinds == {"GONE_THERE": 1}, f"asked again ({kinds})")
    later(p, {"GONE_THERE": THEIRS})
    check(2 not in main_rows(p) and waiting(p) == 0, "deleted from the record")
    p = file("w_gone")
    c = export(p)
    edit_copy(c, put(3, "owner", "field"))
    edit_copy(p, remove(3))
    bring(p, c)
    check(waiting(p) == 1, "deleted here, changed there: waits")
    later(p, {"GONE_HERE": THEIRS})
    check(main_rows(p).get(3, {}).get("owner") == "field" and main_rows(p)[3]["secret"] == "s3",
          f"brought back whole ({main_rows(p).get(3)})")
    kinds, _a = bring(p, c)
    check(not kinds and sorted(main_rows(p)) == [0, 1, 2, 3, 4], f"and not doubled ({kinds})")


def a_column_that_waits():
    p = file("w_col")
    c = export(p)
    edit_copy(c, put(1, "remark", "first", True))
    bring(p, c)
    check(waiting(p) == 1, f"a new column left open waits ({waiting(p)})")
    kinds, _a = bring(p, c)
    check(kinds == {"NEW_COLUMN": 1} and waiting(p) == 1, f"offered again ({kinds})")
    later(p, {"NEW_COLUMN": THEIRS})
    check(main_rows(p)[1].get("remark") == "first" and waiting(p) == 0, "added from the record with its values")
    edit_copy(c, put(1, "remark", "corrected"))
    kinds, _a = bring(p, c)
    check(not kinds and main_rows(p)[1]["remark"] == "corrected", f"and followed afterwards ({kinds})")


def a_waiting_ticket_is_not_pruned():
    p = file("w_prune")
    c = export(p)
    edit_copy(c, put(1, "owner", "field"))
    edit_copy(p, put(1, "owner", "office"))
    bring(p, c)
    import time

    report = ticket.prune(p, now=time.time() + 90 * 86400)
    check(not report.removed, "a ticket with a waiting question is kept")
    later(p, {"FIELD": OURS})
    report = ticket.prune(p, now=time.time() + 90 * 86400)
    check(len(report.removed) == 1, "and goes as before once it is answered")


# ---- finding 2 ---------------------------------------------------------------------------------------------------------
def a_column_added_in_the_copy():
    for ext in (".gpkg", ".geojson", ".shp"):
        p = file("c_add" + ext[1:])
        c = export(p, ext)
        edit_copy(c, put(1, "remark", "first", True))
        bring(p, c, {"NEW_COLUMN": THEIRS})
        edit_copy(c, put(1, "remark", "CORRECTED"))
        edit_copy(c, put(2, "remark", "second visit"))
        kinds, _a = bring(p, c)
        rows = main_rows(p)
        check(not kinds and rows[1]["remark"] == "CORRECTED" and rows[2]["remark"] == "second visit",
              f"{ext}: later edits arrive ({kinds}, {rows[1]['remark']}, {rows[2]['remark']})")
        edit_copy(p, put(2, "remark", "office"))
        edit_copy(c, put(1, "remark", "third"))
        kinds, _a = bring(p, c)
        rows = main_rows(p)
        check(not kinds and rows[2]["remark"] == "office" and rows[1]["remark"] == "third",
              f"{ext}: the office's later edit stays ({kinds}, {rows[2]['remark']})")
        edit_copy(c, put(2, "remark", "field too"))
        kinds, _a = bring(p, c)
        check(kinds == {"FIELD": 1}, f"{ext}: both changed it: asked ({kinds})")


def a_column_refused_first():
    p = file("c_ref")
    c = export(p)
    edit_copy(c, put(1, "remark", "first", True))
    bring(p, c, {"NEW_COLUMN": OURS})
    kinds, _a = bring(p, c)
    check(not kinds and "remark" not in main_rows(p)[1], f"refused: the same copy does not ask ({kinds})")
    edit_copy(c, put(2, "remark", "another"))
    kinds, _a = bring(p, c, {"NEW_COLUMN": THEIRS})
    rows = main_rows(p)
    check(kinds == {"NEW_COLUMN": 1} and rows[1]["remark"] == "first" and rows[2]["remark"] == "another",
          f"a new value offers it again, with every value ({kinds}, {rows[1].get('remark')})")
    edit_copy(c, put(1, "remark", "second"))
    bring(p, c)
    check(main_rows(p)[1]["remark"] == "second", "and it is followed")


def the_same_column_on_both_sides():
    for name, kind, value in (("s_same", ogr.OFTString, "7"), ("s_int", ogr.OFTInteger, "seven")):
        p = file(name)
        c = export(p)
        edit_copy(c, put(1, "remark", value, True))
        edit_copy(c, put(3, "remark", "8", True))
        edit_copy(p, put(3, "remark", 9 if kind == ogr.OFTInteger else "9", True, kind))
        kinds, _a = bring(p, c)
        rows = main_rows(p)
        check(rows[3]["remark"] in (9, "9") and kinds.get("FIELD") == 1, f"{name}: both have a value: asked ({kinds})")
        if kind == ogr.OFTString:
            check(rows[1]["remark"] == "7", f"{name}: the copy's value goes into an empty cell")
            edit_copy(c, put(1, "remark", "70"))
            bring(p, c)
            check(main_rows(p)[1]["remark"] == "70", f"{name}: followed afterwards")
        else:
            check(kinds.get("UNREADABLE") == 1 and rows[1]["remark"] is None,
                  f"{name}: a value of another type is said, not dropped ({kinds})")
            edit_copy(c, put(1, "remark", "71"))
            bring(p, c)
            check(main_rows(p)[1]["remark"] == 71, f"{name}: a number typed afterwards arrives")


def a_column_left_out_at_export():
    p = file("s_left")
    c = export(p, leave_out=["secret"])
    edit_copy(c, put(1, "secret", "typed there", True))
    kinds, _a = bring(p, c)
    check(kinds == {"NO_BASE": 1} and main_rows(p)[1]["secret"] == "s1",
          f"a column that was never sent is asked about, not skipped ({kinds})")
    later(p, {"NO_BASE": THEIRS})
    check(main_rows(p)[1]["secret"] == "typed there", "and written when taken")
    edit_copy(c, put(2, "secret", "other"))
    kinds, _a = bring(p, c)
    check(kinds == {"NO_BASE": 1} and main_rows(p)[2]["secret"] == "s2",
          f"a feature that was never seen is still only asked about ({kinds})")


# ---- finding 10 --------------------------------------------------------------------------------------------------------
def rename(old, new):
    def fn(lyr):
        i = lyr.GetLayerDefn().GetFieldIndex(old)
        lyr.AlterFieldDefn(i, ogr.FieldDefn(new, lyr.GetLayerDefn().GetFieldDefn(i).GetType()), ogr.ALTER_NAME_FLAG)
    return fn


def a_renamed_column():
    for ext in (".gpkg", ".geojson"):
        p = file("r_ok" + ext[1:])
        c = export(p, ext)
        edit_copy(c, put(1, "owner", "field edit"))
        edit_copy(p, rename("owner", "holder"))
        kinds, _a = bring(p, c)
        rows = main_rows(p)
        check(not kinds and rows[1]["holder"] == "field edit" and "owner" not in rows[1],
              f"{ext}: the edit goes into the renamed column ({kinds}, {rows[1]})")
        edit_copy(p, put(2, "holder", "office"))
        edit_copy(c, put(3, "owner", "second"))
        kinds, _a = bring(p, c)
        rows = main_rows(p)
        check(not kinds and rows[2]["holder"] == "office" and rows[3]["holder"] == "second"
              and rows[1]["holder"] == "field edit", f"{ext}: and every later time ({kinds}, {rows[2]}, {rows[3]})")


def renamed_while_a_question_waits():
    for choice in (THEIRS, OURS):
        p = file("rw_" + choice)
        c = export(p)
        edit_copy(c, put(1, "owner", "field"))
        edit_copy(c, put(2, "owner", "field2"))
        edit_copy(p, put(1, "owner", "office"))
        edit_copy(p, remove(2))
        bring(p, c)
        edit_copy(p, rename("owner", "holder"))          # no return in between: the ticket does not know yet
        later(p, {"FIELD": choice, "GONE_HERE": choice})
        rows = main_rows(p)
        check(rows[1]["holder"] == ("field" if choice == THEIRS else "office")
              and (rows.get(2, {}).get("holder") == "field2") == (choice == THEIRS) and waiting(p) == 0,
              f"{choice}: answered into the renamed column ({rows.get(1)}, {rows.get(2)}, {waiting(p)})")
        kinds, _a = bring(p, c)
        check(not kinds, f"{choice}: and not asked again ({kinds})")


def a_renamed_column_that_cannot_be_told():
    p = file("r_no")
    c = export(p)
    edit_copy(c, put(1, "owner", "field edit"))
    edit_copy(p, rename("owner", "holder"))
    for i in range(5):
        edit_copy(p, put(i, "holder", f"changed {i}"))
    plan = road.plan_return(p, "t", c, work)
    kinds = [g.kind for g in plan.groups()]
    check(kinds == ["NEW_COLUMN"] and any("not here any more" in t for t, _v in plan.notes),
          f"nothing to go by: offered as a column, and said ({kinds}, {plan.notes})")
    plan.close()
    p = file("r_unsure")
    c = export(p)
    edit_copy(c, put(1, "owner", "field edit"))
    edit_copy(p, rename("owner", "holder"))
    for i in (2, 3, 4):
        edit_copy(p, put(i, "holder", f"changed {i}"))
    kinds, _a = bring(p, c)
    check(kinds == {"NO_BASE": 1} and main_rows(p)[1]["holder"] == "o1",
          f"not certain: asked, never applied by itself ({kinds})")


# ---- finding 7 ---------------------------------------------------------------------------------------------------------
def pasted():
    wrong = 0
    for trial in range(8):
        p = file(f"p{trial}")
        c = export(p, leave_out=["secret"])
        edit_copy(c, paste(1, 600000 + trial, owner=f"pasted {trial}"))
        edit_copy(c, put(1, "owner", "corrected") if trial % 2 else lambda lyr: None)
        bring(p, c)
        mine = [r for r in features(p) if r[3] == "s1"]
        wrong += not (mine and mine[0][0] == 2 and mine[0][2] == ("corrected" if trial % 2 else "o1")
                      and len(features(p)) == 6)
    check(not wrong, f"the identity stays with the row that was sent ({wrong} of 8 wrong)")
    p = file("p_again")
    c = export(p, leave_out=["secret"])
    edit_copy(c, paste(1, 600000, n=50))
    bring(p, c)
    edit_copy(c, put(50, "owner", "later"))
    bring(p, c)
    rows = main_rows(p)
    check(sorted(rows) == [0, 1, 2, 3, 4, 50] and rows[50]["owner"] == "later" and rows[50]["secret"] is None,
          f"a pasted feature that was added is recognised afterwards, not doubled ({sorted(rows)})")


def pasted_and_the_original_deleted():
    for choice in (THEIRS, OURS, NEW):
        p = file("pd_" + choice)
        c = export(p)
        edit_copy(c, paste(1, 600000, owner="moved"))
        edit_copy(c, lambda lyr: lyr.DeleteFeature(2))
        plan = road.plan_return(p, "t", c, work)
        groups = plan.groups()
        check([g.kind for g in groups] == ["TWIN"] and not plan.patch().sets and not plan.patch().adds,
              f"{choice}: it cannot be known: asked ({[g.kind for g in groups]})")
        plan.answer(choice, like=groups[0].like)
        road.apply_return(p, "t", plan, "me")
        plan.close()
        got = [r[:3] for r in features(p)]
        if choice == THEIRS:
            check((2, 1, "moved") in got and len(got) == 5, f"the same feature: moved ({got})")
        elif choice == OURS:
            check((2, 1, "o1") in got and len(got) == 5, f"kept as it is ({got})")
        else:
            check((2, 1, "o1") in got and len(got) == 6, f"a feature of its own ({got})")
        kinds, _a = bring(p, c)
        ds = ogr.Open(p)
        check(ds.GetLayerByName("t").GetFeatureCount() == len(got), f"{choice}: the same copy adds nothing")
        ds = None
        if choice != OURS:
            check(not kinds, f"{choice}: and asks nothing ({kinds})")


def a_feature_taken_back_with_a_new_column():
    """A feature deleted here and restored by the same answer that takes the column: its cell is agreed too."""
    p = file("back_col")
    c = export(p)
    edit_copy(c, put(1, "remark", "from the field", create=True))
    edit_copy(c, put(2, "remark", "another"))
    edit_copy(c, put(1, "owner", "seen there"))
    edit_copy(p, remove(1))
    bring(p, c, {"GONE_HERE": THEIRS, "NEW_COLUMN": THEIRS})
    rows_ = main_rows(p)
    check(rows_.get(1, {}).get("remark") == "from the field", f"restored with its cell ({rows_.get(1)})")
    edit_copy(p, put(1, "remark", "office"))
    kinds, _a = bring(p, c)
    check(not kinds and main_rows(p)[1]["remark"] == "office", f"only the office changed it: no question ({kinds})")
    edit_copy(c, put(1, "remark", "field again"))
    kinds, _a = bring(p, c)
    check(kinds == {"FIELD": 1}, f"now both did: asked ({kinds})")


def a_feature_put_back_later_keeps_its_new_cell():
    """The column is added here while the question about a deleted feature still waits."""
    p = file("back_later")
    c = export(p)
    edit_copy(c, put(1, "remark", "from the field", create=True))
    edit_copy(c, put(1, "owner", "seen there"))
    edit_copy(p, remove(1))
    bring(p, c)
    edit_copy(p, put(2, "remark", "office", create=True))
    later(p, {"GONE_HERE": THEIRS})
    rows_ = main_rows(p)
    check(rows_.get(1, {}).get("remark") == "from the field", f"put back with its cell ({rows_.get(1)})")


def a_feature_taken_back_when_the_column_was_refused():
    p = file("back_refused")
    c = export(p)
    edit_copy(c, put(1, "remark", "from the field", create=True))
    edit_copy(p, remove(1))
    edit_copy(c, put(2, "remark", "another"))
    bring(p, c, {"NEW_COLUMN": OURS})
    edit_copy(c, put(1, "owner", "seen there"))
    bring(p, c, {"GONE_HERE": THEIRS})
    edit_copy(p, put(3, "remark", "office", create=True))
    bring(p, c)
    rows_ = main_rows(p)
    check(rows_.get(1, {}).get("remark") == "from the field",
          f"put back without the column; the office adds it later: the cell is filled ({rows_.get(1)})")


def a_feature_put_back_later_is_the_same_feature():
    p = file("back_same")
    old = ids(p)[2]                      # row 2 holds the feature n=1
    c = export(p)
    edit_copy(c, put(1, "owner", "seen there"))
    edit_copy(p, remove(1))
    bring(p, c)
    later(p, {"GONE_HERE": THEIRS})
    now = ids(p)
    fid = next(f[0] for f in features(p) if f[1] == 1)
    check(now.get(fid) == old and len(set(now.values())) == len(now), f"put back under the id it had ({now.get(fid)}, {old})")
    edit_copy(c, put(1, "owner", "again there"))
    kinds, _a = bring(p, c)
    check(not kinds and main_rows(p)[1]["owner"] == "again there" and len(features(p)) == 5,
          f"a later change in the copy arrives on it without a question ({kinds}, {main_rows(p).get(1)})")


def a_feature_put_back_without_the_refused_column_offers_its_value():
    p = file("back_offer")
    c = export(p)
    edit_copy(c, put(2, "remark", "another", create=True))
    edit_copy(c, put(1, "owner", "seen there"))
    edit_copy(p, remove(1))
    bring(p, c, {"NEW_COLUMN": OURS})
    edit_copy(c, put(1, "remark", "never shown"))
    bring(p, c)
    later(p, {"GONE_HERE": THEIRS})
    kinds, _a = bring(p, c)
    check(kinds == {"NEW_COLUMN": 1}, f"its value was neither taken nor refused: the column is offered ({kinds})")


def a_feature_kept_deleted_is_not_asked_about_again():
    for when in ("before the column is decided", "with the column"):
        p = file("kept_" + when[:4].strip())
        c = export(p)
        edit_copy(c, put(1, "remark", "from the field", create=True))
        edit_copy(c, put(2, "remark", "another"))
        edit_copy(c, put(1, "owner", "seen there"))
        edit_copy(p, remove(1))
        first = {"GONE_HERE": OURS}
        if when == "with the column":
            first["NEW_COLUMN"] = THEIRS
        bring(p, c, first)
        if when != "with the column":
            bring(p, c, {"NEW_COLUMN": THEIRS})
        kinds, _a = bring(p, c)
        check("GONE_HERE" not in kinds and 1 not in main_rows(p), f"{when}: not asked again ({kinds})")
        edit_copy(c, put(1, "remark", "changed since"))
        kinds, _a = bring(p, c)
        check(kinds.get("GONE_HERE") == 1, f"{when}: a later change to it is asked ({kinds})")


if __name__ == "__main__":
    for one in (a_value_that_waits, refused_is_remembered, other_columns_of_a_waiting_feature, a_new_feature_that_waits,
                deletions_that_wait, a_column_that_waits, a_waiting_ticket_is_not_pruned, a_column_added_in_the_copy,
                a_column_refused_first, the_same_column_on_both_sides, a_column_left_out_at_export, a_renamed_column,
                renamed_while_a_question_waits, a_renamed_column_that_cannot_be_told, pasted, pasted_and_the_original_deleted,
                a_feature_taken_back_with_a_new_column,
                a_feature_put_back_later_keeps_its_new_cell, a_feature_taken_back_when_the_column_was_refused,
                a_feature_put_back_later_is_the_same_feature,
                a_feature_put_back_without_the_refused_column_offers_its_value,
                a_feature_kept_deleted_is_not_asked_about_again):
        section(one)
    done()
