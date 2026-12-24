"""Finding the host of a room, step by step - the cheapest and most private first.

  1. the local network (a UDP question, no third party, answered in a second) - every round;
  2. the room's signalling relays (link.find_hosts: "who holds this room?" - the host's page answers "here" with its
     signed announcement): used for a room that can be reached from outside, asked again after growing pauses
     (5 s, 10 s ... 2 minutes), since the page that asks is a whole browser page;
  3. ntfy: only the last step. It is a shared public service with a daily quota for the whole office, and a room's
     members that look for their host every few seconds used it up. It is read only after a full minute in which
     neither the network nor the relays answered, then after pauses of 30 s, 1 minute, 2 ... up to 15 minutes.
     Any answer from any step starts the minute again.

Older versions (0.4.1) read ntfy only; a host of this version still leaves its address there once when it opens its
room to the outside and once an hour (node.py), so they find it for ten minutes after each post (wire.MAX_AGE) -
see SPEC.md for who can meet whom.
"""
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

from . import wire

RELAY_WAIT_S = 8              # how long one "who" waits for a "here"
RELAY_GAP_FIRST_S = 5         # pause before the relays are asked again, doubled each time ...
RELAY_GAP_MAX_S = 120         # ... up to this
NTFY_AFTER_S = 60             # ntfy is read only after this long without any answer
NTFY_GAP_FIRST_S = 30         # pause between ntfy reads, doubled each time ...
NTFY_GAP_MAX_S = 900          # ... up to this
REACH_WAIT_S = 3              # how long a connection to a relay may take before this computer counts as cut off
ORDER = 2                     # announced as "v": such a computer lets the later stream win (best_hosts)


def host_key(info, by_epoch=True):
    """The larger holds the room. ``by_epoch``: the later stream first, then the one more members reach. Computers of
    0.6.2 and older count the members first: with one of them both sides use that order, so neither waits for the
    other for ever."""
    on, epoch = int(info.get("on", 0)), int(info.get("epoch", 0))
    first = (epoch, on) if by_epoch else (on, epoch)
    return first + (-int(info.get("rank", 99)), str(info.get("hid") or ""))


def new_order(infos):
    return all(int(i.get("v", 0) or 0) >= ORDER for i in infos)


def best_hosts(infos):
    """Several hosts answered for one room: the one to follow first."""
    by_epoch = new_order(infos)
    return sorted(infos, key=lambda i: host_key(i, by_epoch), reverse=True)


def _relay_places():
    """[(host, port)] of the signalling relays this computer would use."""
    from ..field_photos import bridge

    urls = [bridge.OWN, *bridge.RELAYS, *bridge.MQTT]
    try:
        from qgis.core import QgsSettings

        org = str(QgsSettings().value(bridge.ORG_KEY, "") or "")
        if org and bridge.ORG:
            urls.append(bridge.ORG.replace("{h}", org))
    except Exception:  # noqa: BLE001 - no settings
        pass
    places = []
    for url in urls:
        u = urlsplit(url or "")
        if not u.hostname:
            continue
        # tests and builds never touch the live relays
        if os.environ.get("BIRUNI_NO_LIVE") == "1" and u.hostname not in ("127.0.0.1", "localhost", "::1"):
            continue
        places.append((u.hostname, u.port or (80 if u.scheme in ("ws", "http") else 443)))
    return places


def _connects(place):
    try:
        socket.create_connection(place, timeout=REACH_WAIT_S).close()
        return True
    except (OSError, ValueError):
        return False


def relay_reachable():
    """True when this computer reaches at least one relay, False when it reaches none, None when there is no relay
    to ask. A computer that reaches nothing is the one that is cut off."""
    places = _relay_places()
    if not places:
        return None
    with ThreadPoolExecutor(max_workers=len(places)) as pool:
        return any(list(pool.map(_connects, places)))


class Finder:
    """One room's search for its host. Not thread safe: one search at a time (the node starts one at a time).

    lan, relays, ntfy: the three steps, each a function giving [info] - the defaults ask the network; a test gives
    its own. clock: seconds, steady (a test moves it)."""

    def __init__(self, keys=None, sealer=None, clock=time.monotonic, lan=None, relays=None, ntfy=None):
        self._clock = clock
        self.watch = False        # set by a host: its page asks the relays without joining anyone
        self._lan = lan or (lambda: wire.find_on_network(keys, sealer))
        self._relays = relays or (lambda: _relay_hosts(keys, self.watch))
        self._ntfy = ntfy or (lambda: wire.find_published(keys, sealer, since="1h"))
        self.reset()

    def reset(self):
        self._missing_since = None
        self._next_relays = 0.0
        self._relay_gap = RELAY_GAP_FIRST_S
        self._next_ntfy = 0.0
        self._ntfy_gap = NTFY_GAP_FIRST_S

    def find(self, outside=False, network_only=False, ntfy=True):
        """One round. outside: the room can be reached from outside (its relays and ntfy count).
        network_only: the local network only. ntfy=False: never ntfy (a host looking for another host: nobody
        answers on an ordinary day, and the day's quota is the members'). -> [info]"""
        infos = self._lan()
        if infos or network_only or not outside:
            if infos:
                self.reset()
            return infos
        now = self._clock()
        if self._missing_since is None:
            self._missing_since = now
        if now >= self._next_relays:
            infos = self._relays()
            self._next_relays = self._clock() + self._relay_gap
            self._relay_gap = min(self._relay_gap * 2, RELAY_GAP_MAX_S)
            if infos:
                self.reset()
                return infos
        now = self._clock()
        if ntfy and now - self._missing_since >= NTFY_AFTER_S and now >= self._next_ntfy:
            infos = self._ntfy()
            self._next_ntfy = self._clock() + self._ntfy_gap
            self._ntfy_gap = min(self._ntfy_gap * 2, NTFY_GAP_MAX_S)
            if infos:
                self.reset()
                return infos
        return []


def _relay_hosts(keys, watch=False):
    from . import link

    return link.find_hosts(keys.key, RELAY_WAIT_S, **({"watch": True} if watch else {}))
