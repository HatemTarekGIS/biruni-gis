"""The QR or link, whether it arrived, and the stop (lane A).

The QR, link or code block is the runner's own widget (``Outcome.widget``); the card owns it from then on. Arrival is
read from the live phone panel, only if it is there; the rows below are the same as in "What is shared now"."""
import datetime
import logging

from qgis.PyQt.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ...i18n import tr
from ...ui_kit import fmt
from ...ui_kit.safe import alive
from .. import registry, words
from .door_page import Label, LineRow, Page, outside
from .shared_now import ItemList

_log = logging.getLogger("biruni.sharing")

_SOURCE_OF = {"fp_keep": "phones", "fp_bridge": "phones", "fp_local": "phones", "fp_own_address": "phones",
              "fp_org_server": "phones", "fleet_start": "phones", "gps_bridge": "phones", "phone_beside": "phones",
              "surveyor_codes": "phones", "room_show": "rooms", "room_drive": "rooms", "room_direct": "rooms",
              "room_files": "rooms", "room_join": "rooms", "live_view": "live", "pub_drive": "pubmaps",
              "dash_publish": "dashboards", "dash_live": "dashboards"}
_WAITS = ("fp_keep", "fp_bridge", "fp_local", "fp_own_address", "fp_org_server", "fleet_start")


def heard_since(plugin, started):
    """When the first phone was heard after ``started`` (epoch seconds), None while none was, False when it cannot
    be told (no phone panel)."""
    from .. import facts

    dock = facts._fp(plugin)
    if dock is None:
        return False
    try:
        times = [r.get("heard") for r in dock._get_presence().rows()]
    except Exception:  # noqa: BLE001 - an arrival line is never worth an error
        _log.exception("sharing: the phones could not be read")
        return False
    later = [t for t in times if isinstance(t, (int, float)) and t >= started]
    return min(later) if later else None


class ReceiptCard(Page):
    def __init__(self, dock, plan, outcome, started, parent=None):
        super().__init__(dock, parent)
        self.plan, self.outcome, self.started = plan, outcome, started
        self.way = registry.way(plan.way)
        self.arrived = None
        self.heading(self.way.title)
        self.widget = outcome.widget
        if isinstance(self.widget, QWidget) and alive(self.widget):
            self.add(self.widget)
        if outcome.message:
            self.add(Label(outside(outcome.message, 500)))
        self.arrival = self.add(Label("", "Good"))
        self.arrival.hide()
        source = _SOURCE_OF.get(plan.way)
        key = f"files:{outcome.ledger_id}" if outcome.ledger_id else ""
        self._source = source
        self.items = ItemList(dock.lister, self._mine, compact=True, notices=True)
        self.add(self.items)
        self.listed = LineRow("shared", tr("It is now in \"What is shared now\"."), flat=True)
        self.listed.picked.connect(self._shared)
        self.listed.setVisible(bool(key))
        self.add(self.listed)
        if self.way.who_can == "link":
            self.add(Label(tr("Biruni cannot see who opened it. Open it yourself to test."), "Hint"))
        if self.way.who_can == "file" and self.way.sends:
            self.add(Label(tr("A file that has left cannot be taken back."), "Hint"))
        self.footer = QWidget()
        col = QVBoxLayout(self.footer)
        col.setContentsMargins(0, 0, 0, 0)
        self.done = QPushButton(tr("Done"))
        self.done.setObjectName("Primary")
        self.done.setAutoDefault(True)
        self.done.clicked.connect(self._done)
        col.addWidget(self.done)
        self.items.act.connect(dock.item_act)
        self.items_changed()
        self.tick()

    def header(self):
        return tr("Share"), words.door(registry.purpose(self.plan.purpose).door)[0]

    def _mine(self, item):
        return item.here and item.source == self._source

    def _shared(self, _key):
        self.go.emit("shared", "")

    def _done(self, _checked=False):
        self.go.emit("home", "")

    def items_changed(self):
        self.items.refresh_rows()
        self.items.setVisible(self.items.count() > 0)
        self.listed.setVisible(bool(self.outcome.ledger_id) or self.items.count() > 0)

    def tick(self):
        """Look again for the first phone."""
        if self.plan.way not in _WAITS or self.arrived:
            return
        when = heard_since(self.plugin, self.started)
        if when is False:
            self.arrival.hide()
            return
        if when is None:
            self.arrival.set_text(tr("Waiting for the first phone\u2026"))
        else:
            self.arrived = when
            clock = datetime.datetime.fromtimestamp(when).strftime("%H:%M")
            self.arrival.set_text(tr("First phone connected at {time}.").format(time=fmt.isolate(clock)))
        self.arrival.show()
