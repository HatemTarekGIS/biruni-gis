"""Which way a purpose takes: pure functions of the facts."""
from . import registry, words
from .model import Plan

BLOCKING = ("unsaved", "no_layers", "error", "cancelled")   # failure reasons after which no other way is offered
_NEED_LAYERS = ("qfield", "room_drive", "room_direct", "copy_ticket", "copy_plain", "review_page", "pub_drive",
                "pub_file", "web_file", "live_view", "sales_page")
_NEED_SAVED = ("room_drive", "room_direct", "package_zip")


def _holds(way, facts):
    return all(getattr(facts, n) for n in way.needs)


def breaks(way_id, facts):
    """True when taking this way now changes the code that phones already hold."""
    held = facts.fp_paired or facts.fp_running
    if way_id == "fp_bridge":
        return held and facts.fp_mode in ("", "local")
    if way_id == "fp_local":
        return held and facts.fp_away
    return False


def blocked(way_id, facts):
    if way_id in _NEED_SAVED and not facts.saved:
        return "unsaved"
    if way_id in _NEED_LAYERS and facts.layers <= 0:
        return "no_layers"
    return ""


def _make(purpose, way_id, facts, ask=""):
    others = []
    for wid in purpose.ways:
        if wid == way_id:
            continue
        missing = [n for n in registry.way(wid).needs if not getattr(facts, n)]
        others.append((wid, words.why_not(missing[0]) if missing else ""))
    if breaks(way_id, facts):
        ask = words.ask_switch_to_nearby() if way_id == "fp_local" else words.ask_switch_to_anywhere()
    return Plan(purpose.id, way_id, ask, tuple(others), blocked(way_id, facts))


def plan(purpose_id, facts, prefer=""):
    """The way for this purpose: ``prefer`` when it is one of its ways and what it needs holds, else the first that
    holds. A purpose that only leads elsewhere gives the plan of where it leads."""
    purpose = registry.purpose(purpose_id)
    if purpose.forward:
        return plan(purpose.forward, facts, prefer)
    usable = [w for w in purpose.ways if _holds(registry.way(w), facts)]
    if prefer in usable:
        return _make(purpose, prefer, facts)
    return _make(purpose, usable[0], facts)     # every list ends in a way that needs nothing (tested)


def after_failure(plan_, failed_way, reason, facts):
    """The plan to offer after ``failed_way`` did not work, or None. Only ways after the failed one, so a chain of
    failures ends. The result is offered to the user, never run by itself."""
    if reason in BLOCKING:
        return None
    if failed_way == "live_view":
        return plan("c_link", facts) if reason == "p2pfail" else None
    purpose = registry.purpose(plan_.purpose)
    if failed_way not in purpose.ways:
        return None
    if failed_way in ("fp_keep", "fp_bridge") and reason in ("no_relay", "offline", "door"):
        # the other way through the internet would fail the same way: only the same Wi-Fi is left
        return _make(purpose, "fp_local", facts) if "fp_local" in purpose.ways else None
    for wid in purpose.ways[purpose.ways.index(failed_way) + 1:]:
        if _holds(registry.way(wid), facts):
            return _make(purpose, wid, facts, words.ask_unlocked_file() if wid == "web_file" else "")
    return None
