"""What the doors keep running in the window: the status bar's "Shared: n" and the one-time note about the doors.

The count is the rows that are open or online now. The sources are read one per turn of the event loop, on a slow
timer and when something says it changed; they only read (no network, no owner module imported)."""
import logging

from qgis.core import Qgis, QgsProject, QgsSettings
from qgis.PyQt.QtCore import QObject, QTimer
from qgis.PyQt.QtWidgets import QPushButton

from ..i18n import tr
from ..statusbar import feed
from . import enabled, ribbon_mode, set_ribbon_mode

_log = logging.getLogger("biruni.sharing")

KEY = "shared"
FIRST_MS = 4000                # after the start: nothing of this is in the start itself
EVERY_MS = 15000
COUNTED = ("open", "online")
SOURCES = ("phones", "live", "dashboards", "pubmaps", "rooms")      # files and copies are never "open"
SEEN = "biruni/sharing/notice-seen"
USED = "biruni/ribbon/uses"    # ribbon.USES_KEY: somebody has used the buttons before


def publish(items):
    """Tell the status bar how many of these are open or online; nothing is shown at zero."""
    n = sum(1 for i in items if i.reach in COUNTED)
    if not n:
        feed.clear(KEY)
    elif feed.current.get(KEY, {}).get("count") != n:
        feed.publish(KEY, {"count": n})


class Counter(QObject):
    def __init__(self, plugin):
        super().__init__(plugin.mw)
        self.plugin = plugin
        self.queue, self.found, self.sources = [], [], None
        self.note = None
        self.every = QTimer(self)
        self.every.setInterval(EVERY_MS)
        self.every.timeout.connect(self.count)
        self.soon = QTimer(self)
        self.soon.setSingleShot(True)
        self.soon.setInterval(400)
        self.soon.timeout.connect(self.count)
        self.step = QTimer(self)
        self.step.setSingleShot(True)
        self.step.timeout.connect(self.next_source)
        self.first = QTimer(self)
        self.first.setSingleShot(True)
        self.first.timeout.connect(self.start)
        self.first.start(FIRST_MS)

    def start(self):
        try:
            project = QgsProject.instance()
            for signal in (project.readProject, project.cleared):
                signal.connect(self.changed)
            feed.bus.changed.connect(self.changed)
            self.every.start()
            self.offer_old_buttons()
            self.count()
        except Exception:  # noqa: BLE001 - a slot: the program goes on without the count
            _log.exception("sharing: the count of what is shared could not start")

    def changed(self, *args):
        if args and args[0] == KEY:          # our own line in the feed
            return
        self.soon.start()

    def count(self):
        if self.queue or not enabled():
            return
        try:
            if self.sources is None:
                from . import registry

                self.sources = [s for s in registry.sources() if s.name in SOURCES]
            self.queue, self.found = list(self.sources), []
            self.step.start(0)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the count could not be made")

    def next_source(self):
        if not self.queue:
            publish(self.found)
            return
        source = self.queue.pop(0)
        try:
            from .ledger import Ledger

            self.found += source.items(self.plugin, Ledger())
        except Exception:  # noqa: BLE001 - one part less in the count
            _log.exception("sharing: the part %s could not be counted", source.name)
        self.step.start(0)

    # ---- once, after the update -------------------------------------------------------------------------------------
    def offer_old_buttons(self):
        """Say once that the sharing buttons became three doors, with the way back. Not on a fresh profile."""
        s = QgsSettings()
        if s.value(SEEN, False, type=bool) or ribbon_mode() != "doors" or str(s.value(USED, "") or "") in ("", "{}"):
            return
        s.setValue(SEEN, True)
        bar = self.plugin.iface.messageBar()
        widget = bar.createMessage(tr("Share"), tr("The sharing buttons are now three doors. The old buttons are in the "
                                                   "arrow beside each door."))
        button = QPushButton(tr("Show the old buttons again"))
        button.clicked.connect(self.back_to_old)
        widget.layout().addWidget(button)
        self.note = bar.pushWidget(widget, Qgis.MessageLevel.Info, 0)

    def back_to_old(self, _checked=False):
        try:
            set_ribbon_mode("classic")
            self.plugin.rebuild_sharing_ribbon()
            if self.note is not None:
                self.plugin.iface.messageBar().popWidget(self.note)
                self.note = None
        except Exception:  # noqa: BLE001 - a slot
            _log.exception("sharing: the old buttons could not be brought back")

    def close(self):
        for timer in (self.first, self.every, self.soon, self.step):
            timer.stop()
        self.queue = []
        try:
            feed.bus.changed.disconnect(self.changed)
            project = QgsProject.instance()
            project.readProject.disconnect(self.changed)
            project.cleared.disconnect(self.changed)
        except (TypeError, RuntimeError):
            pass                              # it never started
        feed.clear(KEY)
        self.deleteLater()
