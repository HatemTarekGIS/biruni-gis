"""See my map panel: share the live map with a link and a QR code, see how many watch, stop."""
import os
import time

from qgis.core import Qgis, QgsApplication, QgsProject, QgsSettings
from qgis.PyQt.QtCore import Qt, QTimer, QUrl
from qgis.PyQt.QtGui import QDesktopServices, QPixmap
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget, QFrame, QGridLayout, QHBoxLayout,
                                 QLabel, QMessageBox, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from ..i18n import is_rtl, lang, tr
from ..ui_kit.dialogs import run_dialog
from .gate import APPROVE, CODE, ENTRIES, OPEN

KEY = "biruni/live-share/"
DAY = 86400
TIMES = (3600, DAY, 0)   # how long a link works, in seconds; 0: until sharing is stopped


def device_name(ua):
    """Two plain words for the browser's long description of itself."""
    for word, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"),
                       ("Macintosh", "Mac"), ("Linux", "Linux")):
        if word in ua:
            return name
    return tr("Unknown device")


class LiveShareDock(QDockWidget):
    def __init__(self, plugin):
        super().__init__(tr("See My Map"), plugin.iface.mainWindow())
        self.plugin = plugin
        self.iface = plugin.iface
        self.setObjectName("BiruniLiveShare")
        self.share = None
        self.link = ""
        self._since = 0.0
        self._seen = None
        self._bar = self._item = None
        self._told = 0
        self._poll = QTimer(self)
        self._poll.setInterval(400)
        self._poll.timeout.connect(self._read_events)
        self._build()

    def _build(self):
        body = QWidget()
        body.setObjectName("BiruniGps")
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 8)
        v.setSpacing(8)

        card = QFrame()
        card.setObjectName("GpsCard")
        cv = QVBoxLayout(card)
        intro = QLabel(tr("The people you allow in below see your map as it is on the screen - the same layers and styling - "
                          "and it updates while you work. They can move around, tap a feature to see its details "
                          "and see where they are. Nothing is uploaded: the map goes directly from this computer "
                          "to them, encrypted."))
        intro.setObjectName("GpsHint")
        intro.setWordWrap(True)
        cv.addWidget(intro)
        self.attrs = QCheckBox(tr("Include feature details when tapped"))
        self.attrs.setChecked(QgsSettings().value(KEY + "attributes", True, type=bool))
        self.attrs.toggled.connect(self._attrs_toggled)
        cv.addWidget(self.attrs)
        s = QgsSettings()
        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        self.entry = QComboBox()
        self.entry.addItem(tr("Only the people I let in"), APPROVE)
        self.entry.addItem(tr("Anyone with the link and the code"), CODE)
        self.entry.addItem(tr("Anyone with the link"), OPEN)
        kept = s.value(KEY + "entry", APPROVE)
        self.entry.setCurrentIndex(ENTRIES.index(kept) if kept in ENTRIES else 0)
        self.entry.currentIndexChanged.connect(self._entry_changed)
        self.time = QComboBox()
        self.time.addItem(tr("1 hour"), TIMES[0])
        self.time.addItem(tr("1 day"), TIMES[1])
        self.time.addItem(tr("Until I stop sharing"), TIMES[2])
        try:
            self.time.setCurrentIndex(TIMES.index(int(s.value(KEY + "seconds", DAY))))
        except (TypeError, ValueError):
            self.time.setCurrentIndex(1)
        self.time.currentIndexChanged.connect(self._time_changed)
        for i, (text, box) in enumerate(((tr("Who can open the map:"), self.entry), (tr("The link works for:"), self.time))):
            grid.addWidget(QLabel(text), i, 0)
            grid.addWidget(box, i, 1)
        cv.addLayout(grid)
        self.what = QPushButton(tr("Choose what they see…"))
        self.what.setToolTip(tr("The layers, their columns, and the part of the map."))
        self.what.clicked.connect(self.choose)
        cv.addWidget(self.what)
        self.what_hint = QLabel()
        self.what_hint.setObjectName("GpsHint")
        self.what_hint.setWordWrap(True)
        cv.addWidget(self.what_hint)
        self.start_btn = QPushButton(tr("Share map live"))
        self.start_btn.setObjectName("GpsPrimary")
        self.start_btn.clicked.connect(self.toggle)
        cv.addWidget(self.start_btn)
        self.state = QLabel(tr("Not shared"))
        self.state.setObjectName("GpsHint")
        self.state.setWordWrap(True)
        cv.addWidget(self.state)
        v.addWidget(card)

        self.qr_card = QFrame()
        self.qr_card.setObjectName("GpsCard")
        qv = QVBoxLayout(self.qr_card)
        self.qr = QLabel()
        self.qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.url = QLabel()
        self.url.setObjectName("GpsHint")
        self.url.setWordWrap(True)
        self.url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.url.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.url.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        row = QHBoxLayout()
        self.copy_btn = QPushButton(tr("Copy link"))
        self.copy_btn.clicked.connect(self._copy)
        preview = QPushButton(tr("Open"))
        preview.setToolTip(tr("Opens the link in this computer's browser, to see what the others see."))
        preview.clicked.connect(lambda: self.link and QDesktopServices.openUrl(QUrl(self.link)))
        row.addWidget(self.copy_btn, 1)
        row.addWidget(preview)
        self.code_row = QWidget()
        cr = QHBoxLayout(self.code_row)
        cr.setContentsMargins(0, 0, 0, 0)
        self.code = QLabel()
        self.code.setObjectName("GpsAddress")
        self.code.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.copy_code = QPushButton(tr("Copy code"))
        self.copy_code.clicked.connect(lambda: QApplication.clipboard().setText(self.share.gate.code if self.share else ""))
        again = QPushButton(tr("Change the code"))
        again.clicked.connect(lambda: self.share and (self.share.gate.new_code(), self._refresh_people()))
        cr.addWidget(QLabel(tr("The code:")))
        cr.addWidget(self.code, 1)
        cr.addWidget(self.copy_code)
        cr.addWidget(again)
        self.code_hint = QLabel(tr("Send the code separately from the link, by phone for example."))
        self.code_hint.setObjectName("GpsHint")
        self.code_hint.setWordWrap(True)
        self.until = QLabel()
        self.until.setObjectName("GpsHint")
        hint = QLabel(tr("Only layers that are on the map are shared, and only those you chose if you made a "
                         "choice. Stopping, or closing the project, ends the link for everyone. A few networks "
                         "block direct links; send a viewer on one of them a map link instead."))
        hint.setObjectName("GpsHint")
        hint.setWordWrap(True)
        qv.addWidget(self.qr)
        qv.addWidget(self.url)
        qv.addLayout(row)
        qv.addWidget(self.code_row)
        qv.addWidget(self.code_hint)
        qv.addWidget(self.until)
        qv.addWidget(hint)
        self.qr_card.setVisible(False)
        v.addWidget(self.qr_card)

        self.people = QFrame()
        self.people.setObjectName("GpsCard")
        pv = QVBoxLayout(self.people)
        self.asking = QLabel(tr("Asking to see the map"))
        self.asking.setObjectName("GpsValue")
        self.ask_box = QVBoxLayout()
        self.viewers = QLabel(tr("Watching now: {n}").format(n=0))
        self.viewers.setObjectName("GpsValue")
        self.in_box = QVBoxLayout()
        self.renew = QPushButton(tr("Make a new link"))
        self.renew.setToolTip(tr("Ends this link for everyone and makes another one."))
        self.renew.clicked.connect(self._new_link)
        keep_out = QLabel(tr("Someone you removed still has the link and can ask again from another browser. A new "
                             "link keeps them out for good."))
        keep_out.setObjectName("GpsHint")
        keep_out.setWordWrap(True)
        for w in (self.asking, self.ask_box, self.viewers, self.in_box, self.renew, keep_out):
            pv.addLayout(w) if isinstance(w, QVBoxLayout) else pv.addWidget(w)
        self.people.setVisible(False)
        v.insertWidget(1, self.people)   # who asks comes before the link: it is what waits for an answer
        v.addStretch(1)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(body)
        self.setWidget(area)
        self.setMinimumWidth(300)
        self._show_scope()
        for sig in (QgsProject.instance().readProject, QgsProject.instance().cleared):
            sig.connect(self._show_scope)

    def refresh_theme(self):
        from ..widgets import rtl_labels

        rtl_labels(self)
        from ..tracking import panel_qss

        self.widget().setStyleSheet(panel_qss(self.plugin.theme.tokens()))
        self._paint_sign()

    def _attrs_toggled(self, on):
        QgsSettings().setValue(KEY + "attributes", bool(on))
        if self.share is not None:
            self.share.set_attributes(on)

    def _entry_changed(self, _i):
        QgsSettings().setValue(KEY + "entry", self.entry.currentData())
        if self.share is not None:
            self.share.gate.set_entry(self.entry.currentData())
            self._refresh_people()

    def _time_changed(self, _i):
        QgsSettings().setValue(KEY + "seconds", self.time.currentData())
        if self.share is not None:
            self.share.set_lifetime(self.time.currentData() or None)
            self._show_until()

    def _show_until(self):
        ends = self.share.server.ends if self.share is not None and self.share.server is not None else None
        self.until.setVisible(ends is not None)
        if ends is not None:
            self.until.setText(tr("The link ends at {t}").format(t=time.strftime("%H:%M  %d/%m/%Y", time.localtime(ends[1]))))

    # ---- what they see ----------------------------------------------------------
    def choose(self):
        from .scope import ScopeDialog
        from .share import MapService

        canvas = self.iface.mapCanvas()
        probe = MapService(canvas, None)
        probe.scope.area = None       # the view itself, not the part chosen before
        if run_dialog(ScopeDialog(canvas, probe.extent(), self)):
            self._show_scope()
            if self.share is not None:
                self.share.rescope()

    def _show_scope(self, *_a):
        from .scope import Scope

        s = Scope.load()
        parts = []
        if s.layers is not None:
            parts.append(tr("{n} layers chosen").format(n=len(s.layers)))
        if s.area is not None:
            parts.append(tr("one part of the map"))
        self.what_hint.setText(tr("They see: {what}").format(what=", ".join(parts)) if parts
                               else tr("They see every layer that is on the map."))

    def _new_link(self):
        if QMessageBox.question(self, tr("Share map live"), tr(
                "Make a new link? The link in use stops at once, for everyone who has it.")) != \
                QMessageBox.StandardButton.Yes:
            return
        self.stop()
        self.start()

    # ---- who asks and who watches ----------------------------------------------
    def _person(self, v):
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        who = v["name"] or device_name(v["ua"])
        if v["name"]:
            who += " - " + device_name(v["ua"])
        lab = QLabel(who)
        lab.setTextFormat(Qt.TextFormat.PlainText)   # a viewer's own words: never markup
        lab.setWordWrap(True)
        h.addWidget(lab, 1)
        gate, vid = self.share.gate, v["vid"]

        def button(text, act):
            b = QPushButton(text)
            # the click rebuilds these rows, so not from inside the button's own signal
            b.clicked.connect(lambda *_a: (act(), self._refresh_people()), Qt.ConnectionType.QueuedConnection)
            h.addWidget(b)
            return b

        if v["state"] == "in":
            button(tr("Remove"), lambda: gate.refuse(vid))
        else:
            num = QLabel(v["tag"])
            num.setObjectName("GpsAddress")
            num.setToolTip(tr("The same number is on their screen."))
            h.insertWidget(0, num)
            button(tr("Let in"), lambda: gate.approve(vid)).setObjectName("GpsPrimary")
            button(tr("Refuse"), lambda: gate.refuse(vid))
        return row

    def _refresh_people(self):
        if self.share is None:
            self._sign(False)
            return
        gate = self.share.gate
        people = gate.snapshot()
        asking = [p for p in people if p["state"] == "ask"]
        watching = [p for p in people if p["state"] == "in"]
        for box, rows in ((self.ask_box, asking), (self.in_box, watching)):
            while box.count():
                w = box.takeAt(0).widget()
                w.hide()
                w.deleteLater()
            for p in rows:
                box.addWidget(self._person(p))
        self.asking.setVisible(bool(asking))
        self.viewers.setText(tr("Watching now: {n}").format(n=len(watching)))
        i = ENTRIES.index(gate.entry)
        if self.entry.currentIndex() != i:   # the gate closed itself: after a removal, or too many wrong codes
            self.entry.blockSignals(True)
            self.entry.setCurrentIndex(i)
            self.entry.blockSignals(False)
            self.state.setText(tr("Too many wrong codes were tried, so each person has to be let in by you now.")
                               if gate.notice == "code" else tr("From now on, each new person has to be let in by you."))
        code = gate.entry == CODE
        self.code_row.setVisible(code)
        self.code_hint.setVisible(code)
        self.code.setText(gate.code)
        self.code.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        from ..widgets import rtl_labels

        if is_rtl():
            rtl_labels(self.people)
        self._sign(True, len(watching), len(asking))
        self._seen = gate.version

    # ---- the sign in the status bar: the map is being shared, also when this panel is closed ---------------
    def _sign(self, on, watching=0, asking=0):
        if not on:
            if self._bar is not None:
                self.iface.mainWindow().statusBar().removeWidget(self._bar)
                self._bar.deleteLater()
                self._bar = None
            self._notify(0)
            return
        if self._bar is None:
            self._bar = QFrame()
            self._bar.setObjectName("BiruniShareSign")
            h = QHBoxLayout(self._bar)
            h.setContentsMargins(8, 1, 4, 1)
            self._bar_text = QToolButton()
            self._bar_text.setAutoRaise(True)
            self._bar_text.setToolTip(tr("Opens the See My Map panel."))
            self._bar_text.clicked.connect(lambda: open_dock(self.plugin))
            stop = QPushButton(tr("Stop sharing"))
            stop.clicked.connect(lambda: self.stop(), Qt.ConnectionType.QueuedConnection)
            h.addWidget(self._bar_text)
            h.addWidget(stop)
            self.iface.mainWindow().statusBar().addPermanentWidget(self._bar)
            self._bar.show()
            self._paint_sign()
        self._bar_text.setText(tr("{n} asking to see your map").format(n=asking) if asking else
                               tr("Your map is shared - watching: {n}").format(n=watching))
        self._notify(asking)

    def _paint_sign(self):
        if self._bar is not None:
            t = self.plugin.theme.tokens()
            self._bar.setStyleSheet(f"#BiruniShareSign {{ border-left: 3px solid {t['accent']}; border-right: 3px solid "
                                    f"{t['accent']}; }} #BiruniShareSign QToolButton {{ color: {t['text']}; border: none; }}")

    def _notify(self, asking):
        """Somebody waits and the panel is not on the screen: say so over the map."""
        bar = getattr(self.iface, "messageBar", lambda: None)()
        if bar is None:
            return
        if self._item is not None and (not asking or self.isVisible()):
            item, self._item = self._item, None
            bar.popWidget(item)
        elif self._item is None and asking > self._told and not self.isVisible():
            item = bar.createMessage(tr("See My Map"), tr("Someone asks to see your map."))
            b = QPushButton(tr("Show"))
            b.clicked.connect(lambda: open_dock(self.plugin), Qt.ConnectionType.QueuedConnection)
            item.layout().addWidget(b)
            item.destroyed.connect(lambda *_a, i=item: setattr(self, "_item", None) if self._item is i else None)
            self._item = item
            bar.pushWidget(item, Qgis.MessageLevel.Info, 0)
        self._told = asking

    def _copy(self):
        if self.link:
            QApplication.clipboard().setText(self.link)
            self.copy_btn.setText(tr("Copied"))
            QTimer.singleShot(1500, lambda: self.copy_btn.setText(tr("Copy link")))

    # ---- start / stop --------------------------------------------------------
    def toggle(self):
        if self.share is not None:
            self.stop()
        else:
            self.start()

    def start(self):
        from ..gps.browser import qr_png
        from ..vendor import ensure_vendor
        from .server import SHARE_PORT
        from .share import LiveShare

        ensure_vendor()  # certificate and QR code libraries
        cert_folder = os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni", "live-share")
        share = LiveShare(self.iface.mapCanvas(), cert_folder, self.attrs.isChecked(), SHARE_PORT,
                          self.entry.currentData(), self.time.currentData() or None)
        try:
            share.start()
        except OSError as e:
            self.state.setText(tr("Sharing could not start: {e}").format(e=e))
            return
        link = share.url(lang())
        from ..secure.door import door_ok

        if not door_ok(self, link):
            share.stop()
            self.state.setText(tr("The phone page could not be trusted: no link was shown."))
            return
        self.share = share
        self.link = link
        pm = QPixmap()
        pm.loadFromData(qr_png(self.link, 5))
        self.qr.setPixmap(pm)
        self.url.setText(self.link)
        self.url.setToolTip(self.link)
        self.qr_card.setVisible(True)
        self.people.setVisible(True)
        self._show_until()
        self._refresh_people()
        self.start_btn.setText(tr("Stop sharing"))
        self.state.setText(tr("Getting the link ready…"))
        self._since = time.monotonic()
        self._poll.start()
        try:
            self.plugin.activity.log("live_share", "started", "bridge", "bridge", 1)
        except Exception:  # noqa: BLE001 - the activity log is only a record
            pass

    def stop(self, message=None):
        self._poll.stop()
        if self.share is not None:
            self.share.stop()
            self.share = None
        self.link = ""
        self.qr.clear()
        self.url.clear()
        self.qr_card.setVisible(False)
        self.people.setVisible(False)
        self._refresh_people()
        self.start_btn.setText(tr("Share map live"))
        self.state.setText(message or tr("Stopped. The link no longer works."))

    def shutdown(self):
        if self.share is not None:
            self.stop()

    # ---- events ----------------------------------------------------------------
    def _read_events(self):
        if self.share is None:
            return
        if self.share.project_closed:
            self.stop(tr("Sharing stopped because the project was closed. Share again to send a new link."))
            return
        if self.share.expired():
            self.stop(tr("The time of the link is over. Share again to send a new one."))
            return
        if self.share.gate.version != self._seen:
            self._refresh_people()
        for kind, ev in self.share.poll():
            if kind == "ended":
                self.stop(tr("Sharing stopped unexpectedly ({e}). Press Share map live again.").format(e=ev))
                return
            t = ev.get("type")
            if t == "relays":
                if ev.get("up"):
                    self.state.setText(tr("Ready. Send the link, or let someone scan the code."))
                else:
                    self.state.setText(tr("Getting the link ready…"))
            elif t == "viewer":
                self.state.setText(tr("Someone opened the map."))
            elif t == "p2pfail":
                self.state.setText(tr("A viewer's network did not allow a direct link. Send a map link instead; "
                                      "it opens on every network."))
            elif t == "full":
                self.state.setText(tr("Too many viewers at once - a new one was turned away."))
        if self.share.relays_up == 0 and time.monotonic() - self._since > 30:
            self.state.setText(tr("This computer is not connected to the internet now. Viewers cannot reach the "
                                  "map until it is."))


_DOCK = {}


def open_dock(plugin):
    d = _DOCK.get(id(plugin))
    if d is None:
        d = LiveShareDock(plugin)
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
        d.refresh_theme()
        _DOCK[id(plugin)] = d
        QgsApplication.instance().aboutToQuit.connect(d.shutdown)
    if d.isFloating():
        from ..commands import tab_beside

        tab_beside(plugin.iface.mainWindow(), d, getattr(plugin, "toolbox", None))
    d.show()
    d.raise_()
    return d


def close_dock(plugin):
    d = _DOCK.pop(id(plugin), None)
    if d is not None:
        d.shutdown()
        plugin.iface.mainWindow().removeDockWidget(d)
        d.deleteLater()
