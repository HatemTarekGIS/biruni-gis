"""The ways of door "field" (lane C): the phone tools, as their own buttons press them."""
from ...i18n import tr
from .. import words
from ..model import ANYWHERE
from . import CodeBlock, answers, code_is_over, confirm, done, follow, heard, no, remember, run_command, run_way, window
from . import failures

WAYS = ("fp_keep", "fp_bridge", "fp_local", "fleet_start", "gps_bridge", "qfield", "phone_beside",
        "fp_own_address", "fp_org_server", "surveyor_codes",)


def _photos_dock(plugin):
    from ...field_photos.dock import open_dock

    return open_dock(plugin)


def _code_of(dock):
    """The receipt's block: the code on the panel, with the panel's own three buttons."""
    block = CodeBlock(dock.qr.pixmap(), ((tr("Copy image"), dock, "_qr_copy"),
                                         (tr("Share on WhatsApp"), dock, "_qr_whatsapp"),
                                         (tr("Save image"), dock, "_qr_save")))
    url, who = dock._qr_url, getattr(dock, "_qr_who", "") or ""
    block.over = lambda: code_is_over(dock, url, who)
    return block


def _why_not_started(dock, mode):
    if dock._downloading is not None:
        return "preparing"
    reason = failures.reason_of(dock.state.text())
    if reason != "unknown":
        return reason
    return "own_setup" if mode == "own" else "connect"


def _receiving(dock, way):
    """What is true after the press: is there a code on the screen?"""
    mode = dock.mode.currentData()
    if dock.server is None:
        return no(way, _why_not_started(dock, mode))
    if dock._qr_url:
        return _followed(done(way, _code_of(dock)), dock)
    reason = failures.reason_of(dock.state.text())
    if reason == "unknown":
        reason = {"local": "no_network", "own": "preparing"}.get(mode, "connect")
    return no(way, reason)


def _followed(outcome, dock):
    """The same outcome, told later what the panel says goes wrong."""
    outcome.watch = follow(dock.state, lambda: dock.server is not None)
    return outcome


def _photos(plugin, parent, plan, who):
    from ...fleet.start import other_phones

    dock = _photos_dock(plugin)
    if dock._downloading is not None:
        return no(plan.way, "preparing")
    mode = dock.mode.currentData()
    want = {"fp_bridge": "bridge", "fp_local": "local"}.get(plan.way, "")
    if not want and mode not in ANYWHERE:          # the panel no longer holds what the plan was made from
        want = "bridge"
    if want and want != mode:
        if want == "bridge" and mode == "own":
            return no(plan.way, "own_kept")        # never from the office's own address to ours
        running = dock.server is not None
        held = running or other_phones(dock) > 0
        if held and not plan.ask:
            ask = words.ask_switch_to_nearby() if want == "local" else words.ask_switch_to_anywhere()
            if not confirm(window(plugin, parent), ask):
                return no(plan.way, "cancelled")
        if running:
            dock.toggle()                          # the panel's own Stop
        dock.mode.setCurrentIndex(dock.mode.findData(want))
    if dock.server is None:
        dock.toggle()                              # the panel's own Start: it also goes on with the project
    return _receiving(dock, plan.way)


def _fleet(plugin, parent, plan, who):
    from ...fleet.dock import open_dock
    from ...fleet.start import other_phones

    dock = open_dock(plugin)
    fp = dock._open_fp()
    if fp is None:
        return no(plan.way, "unavailable")
    # the panel's own start asks only while it receives on the Wi-Fi; stopped with linked phones it would not
    if fp.server is None and fp.mode.currentData() == "local" and other_phones(fp) and not plan.ask:
        if not confirm(window(plugin, parent), words.ask_switch_to_anywhere()):
            return no(plan.way, "cancelled")
    said = []
    with answers(dock, "_ask", said):
        ok = dock.start_tracking()
    if ok:
        return _followed(done(plan.way, _code_of(fp) if fp._qr_url else None), fp)
    if False in said:
        return no(plan.way, "cancelled")
    return no(plan.way, _why_not_started(fp, fp.mode.currentData()))


def _gps(plugin, parent, plan, who):
    from ...phone_hub.features import PhoneGps

    gps = PhoneGps()
    if not gps.available(plugin):
        return no(plan.way, "unavailable")
    dock = plugin.tracking
    if dock.source.is_active() and getattr(dock.source, "bridge", None) is None:
        gps.show(plugin)
        return no(plan.way, "gps_other")
    gps.start(plugin)
    gps.show(plugin)
    if not dock.source.is_active() or not dock.qr_url.toolTip().startswith("https://"):
        return no(plan.way, "connect")
    block = CodeBlock(dock.qr.pixmap())
    url = dock.qr_url.toolTip()
    block.over = lambda: "" if dock.source.is_active() and dock.qr_url.toolTip() == url \
        else tr("Stopped. This code does not work now.")
    return done(plan.way, block)


def _qfield(plugin, parent, plan, who):
    with heard(plugin) as got:
        run_command(plugin, "qfield_send")
    sent = [(t, p) for a, t, p in got if a == "field_sent" and p]
    if not sent:
        return no(plan.way, "cancelled")
    title, path = sent[-1]
    return done(plan.way, ledger_id=remember("qfield", path, who, title))


def _beside(plugin, parent, plan, who):
    run_command(plugin, "phone_hub")
    return no(plan.way, "opened")


def _own_address(plugin, parent, plan, who):
    _photos_dock(plugin).show_tab("photos")
    return no(plan.way, "opened")


def _org_server(plugin, parent, plan, who):
    _photos_dock(plugin)._open_org_relay()
    return no(plan.way, "opened")


def _codes(plugin, parent, plan, who):
    dock = _photos_dock(plugin)
    before = dock._qr_url
    dock._surveyor_qr_dialog()
    if not dock._qr_who or dock._qr_url == before:
        return no(plan.way, "cancelled")
    return done(plan.way, _code_of(dock))


_TABLE = {"fp_keep": _photos, "fp_bridge": _photos, "fp_local": _photos, "fleet_start": _fleet, "gps_bridge": _gps,
          "qfield": _qfield, "phone_beside": _beside, "fp_own_address": _own_address,
          "fp_org_server": _org_server, "surveyor_codes": _codes}


def run(plugin, parent, plan, who=""):
    """Open or press the old tool of plan.way -> model.Outcome."""
    return run_way(_TABLE, plugin, parent, plan, who)
