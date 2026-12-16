r"""Finding the host: the local network first, then the room's relays (who / here), and ntfy only as the last step
(S3 item 3): not before a whole minute without any answer, then with growing pauses - never a request a second.

A clock of its own and the three steps replaced by counters: nothing here touches a network.

Run:  engine\bin\python-qgis.bat tests\test_team_s3_finder.py
"""
import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app", "plugins"))

from qgis.core import QgsApplication  # noqa: E402

os.environ["QGIS_CUSTOM_CONFIG_PATH"] = tempfile.mkdtemp()
app = QgsApplication([], False)
app.initQgis()
from biruni.team import finder  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Rig:
    """The three steps as counters, and a clock the test moves."""

    def __init__(self, lan=(), relays=(), ntfy=()):
        self.now = 1000.0
        self.answers = {"lan": list(lan), "relays": list(relays), "ntfy": list(ntfy)}
        self.calls = {"lan": [], "relays": [], "ntfy": []}
        self.finder = finder.Finder(clock=lambda: self.now, lan=self._step("lan"), relays=self._step("relays"),
                                    ntfy=self._step("ntfy"))

    def _step(self, name):
        def run(*a, **k):
            self.calls[name].append(self.now)
            return list(self.answers[name])
        return run

    def poll(self, seconds, every=3, outside=True, network_only=False):
        end = self.now + seconds
        found = []
        while self.now < end:
            found = self.finder.find(outside=outside, network_only=network_only)
            if found:
                return found
            self.now += every
        return found


# the local network answers: nothing else is asked
r = Rig(lan=[{"address": "http://10.0.0.5:47213"}], relays=[{"address": "link:"}], ntfy=[{"address": "link:"}])
check(bool(r.poll(30)) and not r.calls["relays"] and not r.calls["ntfy"], "the local network answers: no relay and no ntfy is asked")

# the relays answer: ntfy is never asked
r = Rig(relays=[{"address": "link:"}], ntfy=[{"address": "link:"}])
got = r.poll(30)
check(got and got[0]["address"] == "link:" and not r.calls["ntfy"], "a relay answers: ntfy is never asked")

# a room that is not reachable from outside asks neither
r = Rig(relays=[{"address": "link:"}], ntfy=[{"address": "x"}])
r.poll(600, outside=False)
check(not r.calls["relays"] and not r.calls["ntfy"], "a room only for the local network never asks the relays or ntfy")

# the host (look for another host): the local network only
r = Rig(relays=[{"address": "link:"}], ntfy=[{"address": "x"}])
r.poll(600, network_only=True)
check(not r.calls["relays"] and not r.calls["ntfy"] and r.calls["lan"], "a host looking for another host asks the local network only")

# nobody answers for an hour
r = Rig()
r.poll(3600)
first_ntfy = r.calls["ntfy"][0] - 1000.0 if r.calls["ntfy"] else None
check(first_ntfy is not None and first_ntfy >= finder.NTFY_AFTER_S, f"ntfy is not read before {finder.NTFY_AFTER_S} s ({first_ntfy})")
gaps = [b - a for a, b in zip(r.calls["ntfy"], r.calls["ntfy"][1:])]
check(len(r.calls["ntfy"]) <= 12 and all(b >= a for a, b in zip(gaps, gaps[1:])) and max(gaps) <= finder.NTFY_GAP_MAX_S + 3,
      f"... then with growing pauses: {len(r.calls['ntfy'])} reads in an hour, pauses {[int(g) for g in gaps]}")
check(len(r.calls["relays"]) <= 40, f"the relays are asked with growing pauses too ({len(r.calls['relays'])} times in an hour)")
check(len(r.calls["lan"]) >= 1000, "the local network is asked every round, as before")

# a host that answers resets everything: the next outage starts the minute again
r = Rig()
r.poll(200)
r.answers["lan"] = [{"address": "http://10.0.0.5:47213"}]
r.poll(10)
r.answers["lan"] = []
n_before = len(r.calls["ntfy"])
r.poll(40)
check(len(r.calls["ntfy"]) == n_before, "after a host was found ntfy waits its minute again")

print("FAILED: %d" % len(failures) if failures else "ALL PASSED", flush=True)
sys.exit(1 if failures else 0)
