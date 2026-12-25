r"""sharing_ui.choose: every combination of the facts that matter, for every purpose (R5 proof P1).

Run:  engine\bin\python-qgis.bat tests\test_sharing_choose.py
"""
import hashlib
import itertools

from sharing_testlib import check, finish

from biruni.sharing_ui import choose, registry, words
from biruni.sharing_ui.model import DOORS, Facts

AXES = {"saved": (False, True), "layers": (0, 2), "fp_mode": ("", "local", "bridge", "own"), "fp_running": (False, True),
        "fp_paired": (False, True), "drive_desktop": (False, True), "lan": (False, True), "pub_online": (False, True),
        "has_dashboard": (False, True), "room": (False, True), "r4": (False, True)}
ALL = [Facts(**dict(zip(AXES, v))) for v in itertools.product(*AXES.values())]
PURPOSES = [p for d in DOORS for p in registry.purposes(d)]
check(len(ALL) == 4096 and len(PURPOSES) == 20 + 0, f"{len(ALL)} sets of facts, {len(PURPOSES)} purposes")

ways = {w: registry.way(w) for w in registry.way_ids()}
digest = hashlib.sha256()
wrong = {"needs": [], "ask": [], "web": [], "own": [], "local": [], "fail": [], "others": []}
n = 0
for facts in ALL:
    for p in PURPOSES:
        plan = choose.plan(p.id, facts)
        way = ways[plan.way]
        n += 1
        target = registry.purpose(plan.purpose)
        digest.update(f"{p.id}{plan.way}{bool(plan.ask)}{plan.blocked}".encode())
        if plan.way not in target.ways or not all(getattr(facts, x) for x in way.needs):
            wrong["needs"].append((p.id, plan.way))
        if choose.breaks(plan.way, facts) != bool(plan.ask) or (plan.ask and not way.breaks_links):
            wrong["ask"].append((p.id, plan.way, facts))
        if plan.way == "web_file":
            wrong["web"].append(facts)
        if facts.fp_mode == "own" and plan.way == "fp_bridge":
            wrong["own"].append(facts)
        if (p.id == "f_receive" and facts.fp_mode == "local" and facts.fp_paired) != \
                (p.id == "f_receive" and facts.fp_mode == "local" and bool(plan.ask) and facts.fp_paired):
            wrong["local"].append(facts)
        if len(plan.others) != len(target.ways) - 1 or any(w == plan.way for w, _why in plan.others):
            wrong["others"].append((p.id, plan.way))
        if facts.layers and facts.saved:           # the chain of failures, on a part of the combinations
            seen, cur, steps = [], plan, 0
            while cur is not None:
                seen.append(cur.way)
                nxt = choose.after_failure(cur, cur.way, "p2pfail" if cur.way == "live_view" else "offline", facts)
                if nxt is not None and (nxt.way in seen or not all(getattr(facts, x) for x in ways[nxt.way].needs)):
                    wrong["fail"].append((p.id, seen, nxt.way))
                    break
                if nxt is not None and nxt.way == "web_file" and not nxt.ask:
                    wrong["fail"].append((p.id, "web_file offered without a word"))
                cur, steps = nxt, steps + 1
                if steps > len(ways):
                    wrong["fail"].append((p.id, "no end", seen))
                    break
for key, found in wrong.items():
    check(not found, f"{key}: {len(found)} wrong {found[:2]}")
print(f"{n} plans, digest {digest.hexdigest()[:16]}", flush=True)     # the same on both engines
again = hashlib.sha256()
for facts in ALL:
    for p in PURPOSES:
        plan = choose.plan(p.id, facts)
        again.update(f"{p.id}{plan.way}{bool(plan.ask)}{plan.blocked}".encode())
check(again.hexdigest() == digest.hexdigest(), "the same facts give the same plan")

paired = Facts(saved=True, layers=1, fp_mode="local", fp_paired=True)
check(choose.plan("f_receive", paired).ask == words.ask_switch_to_anywhere(), "nearby with paired phones asks first")
check(choose.plan("f_receive", Facts(fp_mode="local")).ask == "", "nearby with no phone switches without a question")
own = Facts(fp_mode="own", fp_paired=True)
check(choose.plan("f_receive", own).way == "fp_keep", "one's own address is kept")
check(choose.plan("f_receive", own, "fp_bridge").way == "fp_keep", "and cannot be preferred away")
near = choose.plan("f_receive", own, "fp_local")
check(near.way == "fp_local" and near.ask, "going back to nearby asks too")
failed = choose.after_failure(choose.plan("f_receive", own), "fp_keep", "offline", own)
check(failed.way == "fp_local" and failed.ask, "after a failure of one's own address: nearby, with a question")
online = Facts(saved=True, layers=1, pub_online=True)
p = choose.plan("c_link", online)
p2 = choose.after_failure(p, p.way, "full", online)
p3 = choose.after_failure(p2, p2.way, "error_file", online)
check((p.way, p2.way, p3.way) == ("pub_drive", "pub_file", "web_file") and p3.ask == words.ask_unlocked_file(),
      "a sealed way never falls to an unsealed one without a question")
for reason in choose.BLOCKING:
    check(choose.after_failure(p, p.way, reason, online) is None, f"after {reason} nothing else is offered")
live = choose.plan("c_live", online)
check(choose.after_failure(live, "live_view", "p2pfail", online).way == "pub_drive", "no direct link: a map link")
check(choose.after_failure(live, "live_view", "offline", online) is None, "other live failures offer nothing")
check(choose.plan("f_show", online).purpose == "c_link", "show on a phone leads to the link")
check(choose.plan("c_link", Facts()).blocked == "no_layers", "no layer: add one first")
check(choose.plan("t_together", Facts(layers=1, drive_desktop=True)).blocked == "unsaved", "a room needs a saved project")
check(choose.plan("t_together", Facts(room=True)).way == "room_show", "already in a room: that room")
check(choose.plan("c_link", online, "nonsense").way == "pub_drive", "an unknown preference is ignored")
finish()
