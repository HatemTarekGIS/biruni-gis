"""The "Replay" tab of the Vehicles panel: pick a day, load it, and watch where every vehicle was, with a time slider,
play / pause and four speeds. While a replay is on, the live "Vehicles" layer shows the replayed positions and the
panel's live refresh leaves the layer alone; "Back to live" gives the layer back to the live vehicles. Alerts keep
arriving and the table and the counts stay live.

The day is read from the track files in a background thread (background.run) and kept in a replay.ReplayDay; nothing
here touches the files from the screen's thread. The slider and the dates are drawn left to right in every language
(a time line has one direction), like the date edit of the Trips tab.

Part is the shape every package of the panel has: Part(dock), build(), retext(), refresh(views, now_ms), shutdown().
"""
import datetime as dt
import time

from qgis.PyQt.QtCore import QDate, QPointF, QSize, Qt, QTimer
from qgis.PyQt.QtGui import QColor, QIcon, QPainter, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import (QButtonGroup, QComboBox, QDateEdit, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout,
                                 QWidget)

from .. import background
from ..i18n import is_rtl, tr
from . import replay

TICK_MS = 200                   # how often the clock of the replay moves while it plays
DEFAULT_SPEED = 60
DEVS_MAX = 3000


def _ltr(text):
    """A number, a clock or a date that must read left to right inside right-to-left text."""
    return "⁦" + text + "⁩" if is_rtl() else text


def _icon(kind, color):
    pm = QPixmap(32, 32)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    if kind == "play":
        p.drawPolygon(QPolygonF([QPointF(9, 5), QPointF(9, 27), QPointF(27, 16)]))
    else:
        p.drawRoundedRect(7, 5, 6, 22, 1.5, 1.5)
        p.drawRoundedRect(19, 5, 6, 22, 1.5, 1.5)
    p.end()
    return QIcon(pm)


class Part:
    def __init__(self, dock):
        self.dock = dock
        self.rd = None                  # the loaded replay.ReplayDay
        self.day = ""
        self.on = False                 # the map shows the replay
        self.playing = False
        self.speed = DEFAULT_SPEED
        self.t = None                   # the replayed moment (ms)
        self.roads_state = {"used": False, "note": ""}      # [roads] what the roads part told about this day
        self.tab_index = -1
        self.types, self.colors = {}, {}
        self._load_id = 0
        self._closed = False
        self._setting = False
        self._store = None
        self._last = None
        self._timer = QTimer(dock)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)

    # ---- building
    def build(self):
        dock = self.dock
        self.page = QWidget()
        self.page.setObjectName("FleetReplayPage")
        v = QVBoxLayout(self.page)
        v.setContentsMargins(6, 6, 6, 6)
        v.setSpacing(8)
        top = QHBoxLayout()
        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.date.setDisplayFormat("yyyy-MM-dd")        # after the direction: Qt reads a date edit's sections by it
        self.date_lbl, self.dev_lbl = QLabel(), QLabel()
        self.dev = QComboBox()
        for w in (self.date_lbl, self.date, self.dev_lbl):
            top.addWidget(w)
        top.addWidget(self.dev, 1)
        v.addLayout(top)
        self.load_btn = QPushButton()
        self.load_btn.setObjectName("GpsPrimary")
        self.load_btn.setMinimumHeight(32)
        self.load_btn.clicked.connect(self.load)
        v.addWidget(self.load_btn)
        self.status = QLabel()
        self.status.setObjectName("GpsHint")
        self.status.setWordWrap(True)
        v.addWidget(self.status)

        self.card = QFrame()
        self.card.setObjectName("FleetReplayCard")
        self.card.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        cv = QVBoxLayout(self.card)
        cv.setContentsMargins(12, 10, 12, 10)
        cv.setSpacing(8)
        self.clock = QLabel("--:--:--")
        self.clock.setObjectName("FleetReplayClock")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cv.addWidget(self.clock)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.t_from, self.t_to = QLabel("--:--"), QLabel("--:--")
        for lab in (self.t_from, self.t_to):
            lab.setObjectName("GpsHint")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.slider.setRange(0, 0)
        self.slider.setSingleStep(1)
        self.slider.setPageStep(60)
        self.slider.valueChanged.connect(self._slider_moved)
        srow.addWidget(self.t_from)
        srow.addWidget(self.slider, 1)
        srow.addWidget(self.t_to)
        cv.addLayout(srow)
        brow = QHBoxLayout()
        brow.setSpacing(6)
        self.play_btn = QPushButton()
        self.play_btn.setObjectName("FleetReplayPlay")
        self.play_btn.setMinimumHeight(32)
        self.play_btn.setIconSize(QSize(14, 14))
        self.play_btn.clicked.connect(self.toggle)
        brow.addWidget(self.play_btn)
        brow.addSpacing(8)
        self.speed_lbl = QLabel()
        self.speed_lbl.setObjectName("GpsHint")
        brow.addWidget(self.speed_lbl)
        self.speed_group = QButtonGroup(self.page)
        self.speed_group.setExclusive(True)
        self.speed_btns = {}
        for sp in replay.SPEEDS:
            b = QPushButton(f"{sp}x")
            b.setObjectName("FleetReplaySpeed")
            b.setCheckable(True)
            b.setMinimumHeight(30)
            b.setChecked(sp == self.speed)
            b.clicked.connect(lambda _c=False, s=sp: self.set_speed(s))
            self.speed_group.addButton(b)
            self.speed_btns[sp] = b
            brow.addWidget(b)
        brow.addStretch(1)
        cv.addLayout(brow)
        v.addWidget(self.card)
        self.note = QLabel()
        self.note.setObjectName("GpsHint")
        self.note.setWordWrap(True)
        v.addWidget(self.note)
        v.addStretch(1)
        self.tab_index = dock.tabs.addTab(self.page, "")
        dock.tabs.currentChanged.connect(self._tab_changed)
        dock.on_map.toggled.connect(self._map_toggled)

        # the banner stays above the tabs, so it is seen whichever tab is open
        self.banner = QFrame()
        self.banner.setObjectName("FleetReplayBanner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(10, 6, 10, 6)
        bl.setSpacing(8)
        self.banner_lbl = QLabel()
        self.banner_lbl.setObjectName("FleetReplayBannerText")
        self.banner_lbl.setWordWrap(True)
        self.live_btn = QPushButton()
        self.live_btn.setObjectName("FleetReplayLive")
        self.live_btn.clicked.connect(self.back_to_live)
        bl.addWidget(self.banner_lbl, 1)
        bl.addWidget(self.live_btn)
        lay = dock.tabs.parentWidget().layout()
        lay.insertWidget(lay.indexOf(dock.tabs), self.banner)
        self.banner.hide()
        self._enable()

    def retext(self):
        self.dock.tabs.setTabText(self.tab_index, tr("Replay"))
        self.date_lbl.setText(tr("Date"))
        self.dev_lbl.setText(tr("Vehicle"))
        self.load_btn.setText(tr("Load the day"))
        self.speed_lbl.setText(tr("Speed"))
        for b in self.speed_btns.values():
            b.setToolTip(tr("How many seconds of the day pass in each second."))
        self.slider.setToolTip(tr("Time of the day shown on the map."))
        self.live_btn.setText(tr("Back to live"))
        self.note.setText(tr("While the replay is on, the Vehicles layer shows the replayed positions. "
                             "«Back to live» brings the live vehicles back."))
        self._fill_devs()
        self._set_play_text()
        self._show_banner()
        if self.rd is None:
            self.status.setText(tr("Choose a day and press «Load the day» to see where every vehicle was."))
        else:
            self._say_loaded()
        self.restyle()

    def restyle(self):
        t = self.dock.plugin.theme.tokens()
        self.page.setStyleSheet(f"""
#FleetReplayCard {{ background: {t['panel']}; border: 1px solid {t['border']}; border-radius: 8px; }}
#FleetReplayClock {{ font-size: 20pt; font-weight: 700; color: {t['text']}; background: transparent; }}
#FleetReplaySpeed {{ border: 1px solid {t.get('control_border', t['border'])}; border-radius: 5px; padding: 2px 8px;
    min-width: 34px; background: {t['base']}; color: {t['text']}; }}
#FleetReplaySpeed:hover {{ background: {t['hover']}; }}
#FleetReplaySpeed:checked {{ background: {t['accent']}; color: {t['accent_text']}; border: 1px solid {t['accent']}; font-weight: 700; }}
#FleetReplayPlay {{ border: 1px solid {t['accent']}; border-radius: 6px; padding: 4px 14px; background: {t['accent_soft']};
    color: {t['text']}; font-weight: 700; }}
#FleetReplayPlay:disabled {{ border: 1px solid {t['border']}; background: {t['panel']}; color: {t['text_dim']}; }}
QSlider::groove:horizontal {{ height: 6px; background: {t['border']}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 3px; }}
QSlider::handle:horizontal {{ background: {t['accent']}; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
    border: 2px solid {t['base']}; }}
QSlider::groove:horizontal:disabled {{ background: {t['border']}; }}
QSlider::sub-page:horizontal:disabled {{ background: {t['border']}; }}
QSlider::handle:horizontal:disabled {{ background: {t['text_dim']}; }}
""")
        self.banner.setStyleSheet(f"""
#FleetReplayBanner {{ background: {t['accent_soft']}; border: 1px solid {t['accent']}; border-radius: 6px; }}
#FleetReplayBannerText {{ color: {t['text']}; font-weight: 600; background: transparent; }}
#FleetReplayLive {{ background: {t['accent']}; color: {t['accent_text']}; border: none; border-radius: 5px; padding: 5px 12px;
    font-weight: 700; }}
#FleetReplayLive:hover {{ background: {t['accent_hover']}; }}
""")
        self._icons = {k: _icon(k, t["text"]) for k in ("play", "pause")}
        self._icons_off = {k: _icon(k, t["text_dim"]) for k in ("play", "pause")}
        self._set_play_text()

    # ---- what the panel tells
    def set_types(self, types, colors=None):
        """{dev: type} (and {dev: "#RRGGBB"}) for the replayed vehicles; wired by the panel from the vehicle settings."""
        self.types = dict(types or {})
        self.colors = dict(colors or {})
        if self.rd is not None:
            self.rd.set_types(self.types)
            self.rd.set_colors(self.colors)

    def on_air(self):
        """True while the layer shows the replay: the live refresh must not draw on it."""
        return self.on

    def refresh(self, views, now_ms):
        """Called with every live refresh of the panel."""
        if self.rd is not None and self.dock._store is not self._store:
            self._reset()               # another folder: the loaded day belongs to the old one
            return
        if self.on and self.dock.on_map.isChecked() and self.dock.layer.live() is None:
            self._draw()                # the layer was made again (a new project): put the replay back on it

    def shutdown(self):
        self._closed = True
        self._load_id += 1
        self.pause()

    # ---- loading
    def _fill_devs(self):
        cur = self.dev.currentData()
        self.dev.blockSignals(True)
        self.dev.clear()
        self.dev.addItem(tr("All vehicles"), "")
        for v in sorted(self.dock._views, key=lambda v: v["label"].lower())[:DEVS_MAX]:
            self.dev.addItem(v["label"], v["dev"])
        self.dev.setCurrentIndex(max(0, self.dev.findData(cur)))
        self.dev.blockSignals(False)

    def _names(self):
        """The vehicles' names: those the live model knows, and the field photos panel's list of phones (best effort)."""
        names = {}
        try:
            fp = self.dock._fp()
            if fp is not None:
                names.update({r["dev"]: r["name"] for r in fp._get_presence().rows() if r.get("name")})
        except Exception:  # noqa: BLE001 - names are a nicety
            pass
        names.update(self.dock.model.names)
        return names

    def _tab_changed(self, i):
        if i == self.tab_index:
            self._fill_devs()

    def load(self, _checked=False, day=None, dev=None):
        """Read the day in the background; when it is here the replay starts at its first record."""
        dock = self.dock
        store = dock._store
        if store is None:
            self.status.setText(tr("There are no track files yet."))
            return
        day = day or self.date.date().toString("yyyy-MM-dd")
        dev = self.dev.currentData() if dev is None else dev
        names = self._names()
        types, colors = dict(self.types), dict(self.colors)
        self._load_id += 1
        lid = self._load_id
        self.pause()
        self.load_btn.setEnabled(False)
        self.status.setText(tr("Loading the day…"))

        def work():
            return replay.load_day(store, day, names=names, devs=[dev] if dev else None, types=types, colors=colors,
                                   cancel=lambda: lid != self._load_id)

        def done(res, err):
            if lid != self._load_id or self._closed:
                return
            self.load_btn.setEnabled(True)
            if err is not None or res is None:
                self.status.setText(tr("The day could not be read: {e}").format(e=err))
                return
            self._loaded(res, day, store)

        background.run(work, done)

    def _loaded(self, rd, day, store):
        if rd.empty:
            self.status.setText(tr("No records on this day."))
            if self.rd is None:
                self._enable()
            return
        self.rd, self.day, self._store = rd, day, store
        lo, hi = rd.span()
        self._setting = True
        self.slider.setRange(0, max(1, int((hi - lo) / 1000)))
        self._setting = False
        self.t_from.setText(_ltr(self._hm(lo)))
        self.t_to.setText(_ltr(self._hm(hi)))
        self._say_loaded()
        self._enable()
        self._enter()
        self.seek(lo)
        self.dock.roads.for_replay(self, rd, day, store)        # [roads] the vehicles are matched to the roads in the background

    def _say_loaded(self):
        rd = self.rd
        text = tr("{n} vehicles and {p} positions are loaded.").format(n=len(rd.tracks), p=rd.n_points)
        if rd.truncated:
            text += "\n" + tr("{k} vehicles were left out because the day is too large. Choose one vehicle to see all of its day.").format(k=rd.skipped)
        from .roads_part import replay_lines                    # [roads]

        text += "".join("\n" + x for x in replay_lines(self.roads_state))     # [roads]
        self.status.setText(text)

    def set_roads(self):
        """[roads] The roads part has the matched trips (or says why not): the status, the banner and the map are made again."""
        if self.rd is None:
            return
        self._say_loaded()
        self._show_banner()
        self._draw()

    def _reset(self):
        self.pause()
        if self.on:
            self.back_to_live()
        self.rd, self.day, self._store, self.t = None, "", None, None
        self.roads_state = {"used": False, "note": ""}      # [roads]
        self._setting = True
        self.slider.setRange(0, 0)
        self._setting = False
        self.clock.setText("--:--:--")
        self.t_from.setText("--:--")
        self.t_to.setText("--:--")
        self.status.setText(tr("Choose a day and press «Load the day» to see where every vehicle was."))
        self._enable()

    def _enable(self):
        ok = self.rd is not None
        for w in (self.slider, self.play_btn, *self.speed_btns.values()):
            w.setEnabled(ok)
        self._set_play_text()

    # ---- the clock
    def _tz(self):
        return self.rd.tz if self.rd is not None and self.rd.tz else None      # None: this computer's clock on that date

    def _hm(self, t_ms):
        return dt.datetime.fromtimestamp(t_ms / 1000, self._tz()).strftime("%H:%M")

    def _hms(self, t_ms):
        return dt.datetime.fromtimestamp(t_ms / 1000, self._tz()).strftime("%H:%M:%S")

    def _enter(self):
        self.on = True
        self._show_banner()

    def _show_banner(self):
        self.banner.setVisible(self.on)
        if self.on and self.rd is not None and self.t is not None:
            text = tr("Showing the day {day} at {clock}").format(day=_ltr(self.day), clock=_ltr(self._hms(self.t)))
            if self.roads_state.get("used"):                                                                       # [roads]
                text += "\n" + tr("Between measured points the place is estimated along the roads.") + "\n" + tr("Roads: © OpenStreetMap contributors (ODbL)")
            self.banner_lbl.setText(text)

    def back_to_live(self, _checked=False):
        """End the replay: the layer shows the live vehicles again."""
        self.pause()
        if not self.on:
            return
        self.on = False
        self._show_banner()
        dock = self.dock
        dock.refresh()                  # the live refresh draws on the layer again now that the replay is off
        if dock.on_map.isChecked() and not dock._views:
            dock.layer.update([])

    # ---- moving through the day
    def seek(self, t_ms):
        """Show the moment t_ms (clamped to the loaded day) and move the slider and the clock to it."""
        if self.rd is None:
            return
        lo, hi = self.rd.span()
        self.t = max(lo, min(hi, int(t_ms)))
        self._setting = True
        self.slider.setValue(round((self.t - lo) / 1000))
        self._setting = False
        self.clock.setText(_ltr(self._hms(self.t)))
        self._show_banner()
        self._draw()

    def _slider_moved(self, value):
        if self._setting or self.rd is None:
            return
        if not self.on:
            self._enter()
        self.seek(self.rd.span()[0] + value * 1000)

    def _draw(self):
        if self.rd is None or self.t is None or not self.on or not self.dock.on_map.isChecked():
            return
        self.dock.layer.update(self.rd.at(self.t))

    def _map_toggled(self, on):
        if on and self.on:
            self._draw()                # the panel has just drawn the live vehicles on the layer

    # ---- playing
    def set_speed(self, sp):
        if sp in self.speed_btns:
            self.speed = sp
            self.speed_btns[sp].setChecked(True)

    def play(self):
        if self.rd is None:
            return
        lo, hi = self.rd.span()
        if not self.on:
            self._enter()
        if self.t is None or self.t >= hi:
            self.seek(lo)
        else:
            self.seek(self.t)
        self.playing = True
        self._last = time.monotonic()
        self._timer.start()
        self._set_play_text()

    def pause(self):
        self.playing = False
        self._timer.stop()
        self._set_play_text()

    def toggle(self, _checked=False):
        if self.playing:
            self.pause()
        else:
            self.play()

    def tick(self, elapsed_ms=None):
        """One step of the replay: the day moves on by `elapsed_ms` of real time (the clock's own time when not given) at
        the chosen speed. At the end of the day it pauses. Paused or hidden: nothing happens."""
        now = time.monotonic()
        if elapsed_ms is None:
            elapsed_ms = (now - self._last) * 1000.0 if self._last is not None else TICK_MS
        self._last = now
        if not self.playing or self.rd is None:
            return
        if not self.dock.isVisible():
            self.pause()
            return
        self.seek(self.t + max(0.0, elapsed_ms) * self.speed)
        if self.t >= self.rd.span()[1]:
            self.pause()

    def _set_play_text(self):
        icons = getattr(self, "_icons", None)
        if icons is None:
            return
        on = self.play_btn.isEnabled()
        src = icons if on else self._icons_off
        self.play_btn.setIcon(src["pause" if self.playing else "play"])
        self.play_btn.setText(tr("Pause") if self.playing else tr("Play"))
