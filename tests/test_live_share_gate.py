r"""Who may watch a shared map (live_share/gate.py): every way in and out, with a clock of its own.

Run:  engine\bin\python-qgis.bat tests\test_live_share_gate.py
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location(
    "gate", os.path.join(HERE, "..", "app", "plugins", "biruni", "live_share", "gate.py"))
G = importlib.util.module_from_spec(spec)
spec.loader.exec_module(G)
fails = 0


def check(ok, what):
    global fails
    fails += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + what, flush=True)


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


def gate(entry):
    c = Clock()
    hits = []
    return G.Gate(entry, c, lambda: hits.append(1)), c, hits


def wrong(g):
    return "000000" if g.code != "000000" else "111111"


# ---- approval -------------------------------------------------------------------------------------------------
g, c, hits = gate("approve")
r = g.join("a", did="D1", name="Sara\n‮evil", pv=2)
check(r["s"] == "ask" and len(r["tag"]) == 3 and "pass" not in r, f"a newcomer asks, with a number: {r}")
check(g.snapshot()[0]["name"] == "Sara evil", "a name is one clean line")
check(all(g.take("a", k) == 403 for k in G.RATES) and g.take("nobody", "render") == 403, "nothing before it is let in")
check(g.approve("a") and g.states()["a"]["s"] == "in" and g.take("a", "info") == 200, "let in: it may ask")
p = g.states()["a"]["pass"]
g.left("a")
check(g.join("a2", did="D1", pass_=p, pv=2)["s"] == "in", "a dropped line comes back with its pass, without asking")
check(g.join("x", did="D1", pass_="guess", pv=2)["s"] == "ask", "a wrong pass asks like everybody")
g.refuse("a2")
check(g.states()["a2"] == {"s": "no", "why": "removed"} and g.take("a2", "render") == 403, "removed: nothing more")
check(g.states()["x"]["s"] == "no", "and its other tabs with it")
check(g.join("a3", did="D1", pass_=p, pv=2)["s"] == "no", "the old pass does not bring it back")
check(g.join("a4", did="OTHER", pass_=p, pv=2)["s"] == "ask", "as another device it has to ask again")
check(hits, "the panel hears about every decision")
g, c, _ = gate("approve")
g.join("late", pv=2)
c.t += G.ASK_S + 1
check(g.snapshot() == [] and g.states()["late"] == {"s": "no", "why": "late"}, "a request nobody answers ends")
check(not g.approve("late"), "and cannot be accepted afterwards")
for i in range(G.MAX_WAITING):
    g.join(f"w{i}", pv=2)
check(g.join("w-more", pv=2)["s"] == "full", "the waiting room has an end")

# ---- open, full, rates ------------------------------------------------------------------------------------------
g, c, _ = gate("open")
check(all(g.join(f"v{i}", did=f"d{i}")["s"] == "in" for i in range(G.MAX_IN)), "open: whoever has the link watches")
check(g.join("v-more")["s"] == "full" and g.take("v-more", "render") == 403, "one more than the limit: full")
g.left("v0")
check(g.join("v-next")["s"] == "in", "a free place is used again")
got = [g.take("v1", "identify") for _ in range(6)]
check(got == [200] * 4 + [429] * 2, f"taps are limited: {got}")
check(g.take("v2", "identify") == 200, "each viewer on its own")
c.t += 1
check([g.take("v1", "identify") for _ in range(3)] == [200, 200, 429], "and the allowance comes back")
g.refuse("v1")
check(g.entry == "approve" and g.join("v1b", did="new device")["s"] != "in" and g.take("v2", "render") == 200,
      "removing one from an open share: newcomers ask from now on, the others stay")
for i in range(60):
    g.join(f"flood{i}")
check(len(g._viewers) <= G.MAX_IN + 2 * G.MAX_WAITING, "a flood of links has an end")

# ---- the code ---------------------------------------------------------------------------------------------------
g, c, _ = gate("code")
check(len(g.code) == 6 and g.join("c", pv=2) == {"s": "code", "left": 3}, "a code of six digits is asked for")
check(g.join("old", pv=0)["s"] == "ask", "an older page cannot type one: it asks")
r = g.try_code("c", wrong(g))
check(r == {"s": "code", "left": 2, "bad": True} and g.take("c", "info") == 403, f"a wrong code: {r}")
check(g.try_code("c", " " + "".join(chr(0x660 + int(d)) for d in g.code))["s"] == "in", "Arabic digits are read")
check(g.try_code("ghost", g.code)["s"] == "no", "a code without a link is nothing")
g, c, _ = gate("code")
g.join("c", pv=2)
for _ in range(3):
    r = g.try_code("c", wrong(g))
check(r == {"s": "no", "why": "code"}, "three wrong codes end the link")
for i in range(2):
    g.join(f"n{i}", pv=2)
    g.try_code(f"n{i}", wrong(g))
g.join("good", pv=2)
r = g.try_code("good", g.code)
check(r["s"] == "code" and r.get("wait", 0) > 0, f"five wrong codes of anybody: a pause, also for the right one: {r}")
c.t += G.PAUSE_S
check(g.try_code("good", g.code)["s"] == "in", "after the pause it opens")
n = 5
while g.entry == "code" and n < 60:
    c.t += G.PAUSE_S
    vid = f"g{n}"
    g.join(vid, pv=2)
    g.try_code(vid, wrong(g))
    g.left(vid)
    n += 1
check(n == G.RETIRE_AFTER and g.entry == "approve" and g.notice == "code",
      f"{G.RETIRE_AFTER} wrong codes: the code is dropped, the owner decides")
check(g.take("good", "render") == 200, "those who watch stay")
g, c, _ = gate("code")
g.join("c", did="D", pv=2)
old = g.code
g.try_code("c", old)
g.refuse("c")
check(g.code != old or g.code == old and False, "removing one that knew the code makes a new code")

# ---- the page's links and the owner's changes --------------------------------------------------------------------
g, c, _ = gate("approve")
g.join("one", pv=2)
t = c.t
c.t += 1
g.join("two", pv=2)
g.sync({"nobody"}, t + 0.5)
check(set(g.states()) == {"two"}, "links the page lost are forgotten, new ones are not")
g.set_entry("open")
check(g.states()["two"]["s"] == "in", "opened to everybody: those who wait come in")
g.reset_links()
check(g.states() == {}, "a reloaded host page starts with no links")
g.set_entry("nonsense")
check(g.entry == "open", "only known ways in")

print("ALL PASS" if not fails else f"FAILED: {fails}", flush=True)
sys.exit(1 if fails else 0)
