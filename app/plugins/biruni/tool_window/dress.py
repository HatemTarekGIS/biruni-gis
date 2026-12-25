"""Puts Biruni's parts on the engine's window, and takes them off again.

One ``Dress`` hangs on each tool window that Biruni follows. On a dressed window it adds the header, the strip of the
check before the run, the running page and the result page, and gives the engine's buttons Biruni's words and look. An
in-place window is only watched (for the line with "Undo"). Everything the engine built stays where it was: ``take_off``
removes what was added and puts back what was changed. Every part is called inside its own ``try``: a failure of ours
leaves the engine's window working."""
import re
import time

from qgis.core import (Qgis, QgsMapLayer, QgsProcessingFeatureSourceDefinition, QgsProcessingOutputLayerDefinition,
                       QgsProject)
from qgis.PyQt.QtCore import QEvent, QObject, QSize, Qt, QTimer
from qgis.PyQt.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialogButtonBox, QDockWidget, QFrame, QGroupBox,
                                 QHBoxLayout, QLabel, QLineEdit, QMenu, QProgressBar,
                                 QTextBrowser, QToolButton, QVBoxLayout,
                                 QWidget)

from .. import icons
from ..i18n import tr
from ..ui_kit import safe, tokens as tk
from ..ui_kit.jobs import JobRunner
from ..ui_kit.safe import Connections
from ..ui_kit.states import Spinner
from ..ui_kit.takeover import Hidden
from . import facts as facts_mod
from . import failed, findings as fd, log, names, result as result_mod, rules
from .check_view import CheckView, link
from .host import Host
from .style import qss

ATTRIBUTE = "_biruni_dress"
DEBOUNCE = 400      # ms after the last change before the form is checked again
# The finding after which the engine's own yes/no box about unmatched systems is not asked a second time (rule 18)
CRS_WARNINGS = {getattr(fd, "CRS_QUESTION", "crs-no-reproject")}
# The engine's own refusal of the values (rule 34): a half-filled form is not scolded, so it is said once Run is asked for
AFTER_RUN_ONLY = {"engine"}


def dress(widget):
    """Puts Biruni's parts on a tool window that was just built. -> the Dress, or None when it could not"""
    d = Dress(widget)
    setattr(widget, ATTRIBUTE, d)
    try:
        d.put_on()
    except Exception as e:  # noqa: BLE001 - the engine's window as it was
        failed("dressing", e)
        d.take_off()
        setattr(widget, ATTRIBUTE, None)
        return None
    return d


def watch_in_place(widget):
    """An in-place window stays the engine's; its runs are only followed, for the result line with "Undo"."""
    setattr(widget, ATTRIBUTE, Dress(widget))


def _plain(html):
    text = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\s+", " ", text).strip()


def _description(alg):
    """One line that says what the tool does."""
    text = _plain(alg.shortDescription())
    if not text:
        help_text = alg.shortHelpString() or ""
        first = re.split(r"</p>|\n", help_text.strip(), maxsplit=1)[0]
        text = _plain(first)
        if len(text) > 180:
            text = text[:177].rsplit(" ", 1)[0] + "…"
    return text


class _Running(QWidget):
    """The result page while the tool works: a turning ring, the time so far and the way to the log."""

    def __init__(self):
        super().__init__()
        self.started = time.monotonic()
        column = QVBoxLayout(self)
        column.setContentsMargins(24, 24, 24, 24)
        column.setSpacing(8)
        column.addStretch(1)
        self.spinner = Spinner(36)
        column.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        title = QLabel(tr("Running…"))
        title.setObjectName("biruniBig")
        column.addWidget(title, 0, Qt.AlignmentFlag.AlignHCenter)
        self.clock = QLabel()
        self.clock.setObjectName("biruniDim")
        column.addWidget(self.clock, 0, Qt.AlignmentFlag.AlignHCenter)
        self.details = link(tr("Details and log"))
        column.addWidget(self.details, 0, Qt.AlignmentFlag.AlignHCenter)
        column.addStretch(2)
        self.spinner.start()
        self.tick()

    def tick(self):
        seconds = int(time.monotonic() - self.started)
        self.clock.setText(tr("Time so far: {t}").format(t=f"\u2066{seconds // 60}:{seconds % 60:02d}\u2069"))


class Dress(QObject):
    def __init__(self, widget):
        super().__init__(widget)
        self.widget = widget
        self.host = Host(widget, self)
        self.dressed = False
        self.findings = []
        self.facts = None
        self.view = None
        self.header = None
        self.ticket = None
        self.record = None
        self.pressed = False            # Run was asked for once: the engine's own refusals may be said from now on
        self._allow = False             # "Run anyway", for the one run it starts
        self._finished = False
        self._deep = None               # (key, answer) of the dearer checks
        self._job_key = None
        self._runner = None
        self._hidden = Hidden()
        self._undo = []                 # (function, value) that put a changed text or property back
        self._conns = Connections()
        self._layer_conns = Connections()
        self._watched = ()
        self._marked = {}               # parameter -> (widget, its sheet before)
        self._run_disabled = False
        self._mode = None
        self._running = None
        self._page = None               # the result page: running, or the card of a result
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setInterval(DEBOUNCE)
        self._later.timeout.connect(self.check_now)
        self._clock = QTimer(self)
        self._clock.setInterval(500)
        self._clock.timeout.connect(self._tick)
        widget.algorithmFinished.connect(self._engine_finished)

    # ---- putting on and taking off ---------------------------------------------------------------------------
    def put_on(self):
        w = self.widget
        self.dressed = True
        self._set(w.setTitle, w.windowTitle(), w.algorithm().displayName())
        self._add_header()
        self._add_check()
        self._words()
        self._undo.append((self._progress_row, True))
        self._progress_row(False)
        self._restyle()
        self._watch_form()
        w.installEventFilter(self)
        self.schedule()

    def take_off(self):
        """Every part of ours goes and every change is put back."""
        self.dressed = False
        for timer in (self._later, self._clock):
            timer.stop()
        if self._runner is not None:
            self._runner.teardown()
        self._conns.close()
        self._layer_conns.close()
        self._watched = ()
        w = self.widget
        if not safe.alive(w):
            return
        w.removeEventFilter(self)
        self._unmark()
        self._drop_page()
        for part in (self.header, self.view):
            if part is not None and safe.alive(part):
                w.layout().removeWidget(part)
                part.hide()
                part.setParent(None)
                part.deleteLater()
        self.header = self.view = None
        self._enable_run(True)
        for setter, value in reversed(self._undo):
            try:
                setter(value)
            except RuntimeError:
                pass
        self._undo = []
        self._hidden.restore()

    def _set(self, setter, old, new):
        self._undo.append((setter, old))
        setter(new)

    def _restyle(self):
        t = tk.ambient(None)
        mode = tk.mode_of(t)
        if mode == self._mode:
            return
        self._mode = mode
        if not any(setter == self.widget.setStyleSheet for setter, _ in self._undo):
            self._undo.append((self.widget.setStyleSheet, self.widget.styleSheet()))
        self.widget.setStyleSheet(qss(t))
        for button, icon_name in (getattr(self, "_icons", None) or ()):
            button.setIcon(icons.icon(icon_name, t["icon"], t["icon_disabled"], t["accent"]))
        for finding in self.findings if self._marked else ():       # the marks in the new theme's colours
            if finding.param in self._marked:
                self.mark(finding.param, finding.severity)

    # ---- the header ------------------------------------------------------------------------------------------
    def _add_header(self):
        w, alg = self.widget, self.widget.algorithm()
        header = QFrame()
        header.setObjectName("biruniHeader")
        column = QVBoxLayout(header)
        column.setContentsMargins(4, 2, 4, 6)
        column.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title = QLabel(alg.displayName())
        self.title.setObjectName("biruniTitle")
        self.title.setWordWrap(True)
        self.title.setMinimumWidth(80)
        texts.addWidget(self.title)
        line = _description(alg)
        self.subtitle = QLabel(line)
        self.subtitle.setObjectName("biruniSubtitle")
        self.subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.subtitle.setWordWrap(True)
        self.subtitle.setMinimumWidth(80)
        self.subtitle.setVisible(bool(line))
        texts.addWidget(self.subtitle)
        browser = w.findChild(QTextBrowser, "textShortHelp")
        help_html = browser.toHtml() if browser is not None and _plain(alg.shortHelpString() or "") else ""
        self.help_link = link(tr("What is this tool?"))
        self.help_link.clicked.connect(self._unfold_help)
        self.help_link.setVisible(bool(help_html))
        texts.addWidget(self.help_link, 0, Qt.AlignmentFlag.AlignLeading)
        if QApplication.isRightToLeft():
            for label in (self.title, self.subtitle):
                label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignAbsolute)
        top.addLayout(texts, 1)

        self.dock_button = self._tool_button("layout-sidebar", "")
        self.dock_button.clicked.connect(self._toggle_dock)
        top.addWidget(self.dock_button, 0, Qt.AlignmentFlag.AlignTop)
        self.menu_button = self._tool_button("dots", tr("More"))
        menu = QMenu(self.menu_button)
        menu.addAction(tr("Open the engine's window"), self._plain_once)
        menu.addAction(tr("Always use the engine's window for this tool"), self._plain_tool)
        menu.addAction(tr("Use the engine's window for all tools"), self._plain_all)
        self.menu_button.setMenu(menu)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        top.addWidget(self.menu_button, 0, Qt.AlignmentFlag.AlignTop)
        self._icons = [(self.dock_button, "layout-sidebar"), (self.menu_button, "dots")]
        column.addLayout(top)

        self.help = QTextBrowser()
        self.help.setObjectName("biruniHelp")
        self.help.setOpenExternalLinks(True)
        self.help.setHtml(help_html)
        self.help.setFixedHeight(150)
        self.help.hide()
        column.addWidget(self.help)

        w.layout().insertWidget(1, header)          # under the engine's message bar
        self.header = header
        self._hidden.hide(browser)                  # the same words are one click away in the header

    def _tool_button(self, icon_name, tip):
        button = QToolButton()
        button.setObjectName("biruniTool")
        t = tk.ambient(None)
        button.setIcon(icons.icon(icon_name, t["icon"], t["icon_disabled"], t["accent"]))
        button.setIconSize(QSize(18, 18))
        button.setToolTip(tip)
        button.setAccessibleName(tip)
        return button

    def _unfold_help(self, _checked=False):
        show = self.help.isHidden()
        self.help.setVisible(show)
        self.help_link.setText(tr("Hide the explanation") if show else tr("What is this tool?"))

    def _is_docked(self):
        return isinstance(self.widget.parentWidget(), QDockWidget)

    def _place_known(self):
        """At show time: what the dock button says."""
        tip = tr("Show as a window") if self._is_docked() else tr("Dock beside the map")
        self.dock_button.setToolTip(tip)
        self.dock_button.setAccessibleName(tip)

    # ---- the three ways back, and the dock -------------------------------------------------------------------
    def _reopen(self, plain):
        """The same tool again with what was typed, in the engine's window or ours; then this one closes."""
        from . import engine_window, open as open_window

        try:
            alg_id, parameters, old = self.host.alg_id, self.host.parameters(), self.widget
            new = engine_window(alg_id, parameters) if plain else open_window(alg_id, parameters)
            if new is not None:
                old.close()
        except Exception as e:  # noqa: BLE001 - this window stays
            log(f"reopening: {e}")

    def _toggle_dock(self, _checked=False):
        from . import set_docked

        set_docked(not self._is_docked())
        self._reopen(False)

    def _plain_once(self):
        self._reopen(True)

    def _plain_tool(self):
        from . import set_keeps_engine

        set_keeps_engine(self.host.alg_id, True)
        self._reopen(True)

    def _plain_all(self):
        from . import set_enabled

        set_enabled(False)
        self._reopen(True)

    # ---- the engine's words and buttons ----------------------------------------------------------------------
    def _words(self):
        w = self.widget
        run = w.runButton()
        self._set(run.setText, run.text(), tr("Run now"))
        self._undo.append((self._primary, None))
        self._primary(run)
        batch = getattr(w, "runAsBatchButton", None)
        if batch is not None:
            self._set(batch.setText, batch.text(), tr("Batch"))
        box = w.buttonBox()
        for button in box.buttons():
            if button.menu() is not None:           # "Advanced": settings and the command of this run
                self._set(button.setText, button.text(), tr("Expert"))
            elif box.standardButton(button) == QDialogButtonBox.StandardButton.Help \
                    or box.buttonRole(button) == QDialogButtonBox.ButtonRole.HelpRole:
                self._hidden.hide(button)           # the whole help is in the header
        tabs = w.tabWidget()
        for index, text in ((0, tr("Inputs")), (1, tr("Details"))):
            old = tabs.tabText(index)
            self._undo.append((self._tab_back, (index, old)))
            tabs.setTabText(index, text)
        for group in w.mainWidget().findChildren(QGroupBox):
            if group.objectName() == "grpAdvanced":
                self._set(group.setTitle, group.title(), tr("More options"))

    def _progress_row(self, on):
        """The bar and "Cancel" are in sight only while something runs."""
        for part in (self.widget.findChild(QProgressBar, "progressBar"), self.widget.cancelButton()):
            if part is not None:
                part.setVisible(on)

    def _primary(self, button):
        run = button if button is not None else self.widget.runButton()
        run.setProperty("biruniPrimary", "true" if button is not None else None)
        run.style().unpolish(run)
        run.style().polish(run)

    def _tab_back(self, saved):
        self.widget.tabWidget().setTabText(*saved)

    # ---- the check before the run ----------------------------------------------------------------------------
    def _add_check(self):
        layout = self.widget.layout()
        self.view = CheckView()
        below = self.widget.findChild(QLabel, "lblProgress")
        index = layout.indexOf(below) if below is not None else -1
        layout.insertWidget(index if index >= 0 else layout.count() - 1, self.view)
        self.view.fix.connect(self._apply_fix)
        self.view.run_anyway.connect(self._run_anyway)

    def _watch_form(self):
        panel = self.widget.mainWidget()
        for wrapper in panel.wrappers.values():
            changed = getattr(wrapper, "widgetValueHasChanged", None)
            if changed is not None:
                self._conns.connect(changed, self._changed)
        # not every field tells its wrapper of every change (the engine's GDAL window does the same)
        for edit in panel.findChildren(QLineEdit):
            self._conns.connect(edit.textChanged, self._changed)
        for box in panel.findChildren(QCheckBox):
            self._conns.connect(box.toggled, self._changed)
        for box in panel.findChildren(QComboBox):
            self._conns.connect(box.currentIndexChanged, self._changed)

    def _changed(self, *_args):
        self.schedule()

    def _layer_changed(self, *_args):
        self._job_key = self._deep = None       # the dearer checks read the layer's rows again
        self.schedule()

    def _watch_layers(self, ids):
        ids = tuple(sorted(i for i in ids if i))
        if ids == self._watched:
            return
        self._layer_conns.close()
        self._watched = ids
        for lid in ids:
            layer = QgsProject.instance().mapLayer(lid)
            if layer is None:
                continue
            for name in ("selectionChanged", "subsetStringChanged", "layerModified", "editingStopped",
                         "crsChanged", "dataChanged"):
                signal = getattr(layer, name, None)
                if signal is not None:
                    self._layer_conns.connect(signal, self._layer_changed)

    def schedule(self):
        """A check a moment from now; a window that is closed is not checked until it is shown again."""
        if self.dressed and safe.alive(self.widget) and self.widget.isVisible():
            self._later.start()

    def check_now(self):
        """Reads the form, asks the rules and shows what they say. On the window thread only ``facts.gather``."""
        if not self.dressed or not safe.alive(self.widget) or self.widget.isRunning():
            return
        self._later.stop()
        try:
            parameters = self.host.parameters()
            context = self.host.context()
            facts = facts_mod.gather(self.host.alg, parameters, context, QgsProject.instance())
            facts.extra["skips_invalid"] = self.host.skips_invalid
            self.facts = facts
            if self.pressed:
                facts_mod.ask_engine(facts, self.host.alg, context)
            key = self._key(parameters, context)
            deep = self._deep[1] if self._deep and self._deep[0] == key else None
            found = [f for f in rules.check(facts, deep) or [] if self.pressed or f.id not in AFTER_RUN_ONLY]
        except Exception as e:  # noqa: BLE001 - a check that fails says nothing and stops nothing
            log(f"check {self.host.alg_id}: {type(e).__name__}: {e}")
            self._show_findings([])
            return
        self._show_findings(found)
        self._deeper(key)
        try:
            self._watch_layers(set(_layer_ids(parameters.values())) | {i.lid for i in facts.inputs})
        except Exception as e:  # noqa: BLE001
            log(f"watching layers: {e}")

    def _key(self, parameters, context):
        try:
            return self.host.alg.asPythonCommand(parameters, context)
        except Exception:  # noqa: BLE001
            return repr(sorted(parameters.items()))

    def _deeper(self, key):
        if key == self._job_key:
            return
        self._job_key = key
        try:
            job = facts_mod.deep_job(self.facts)
            if job is None:
                return
            if self._runner is None:
                self._runner = JobRunner(self, debounce_ms=0)
                self._runner.done.connect(self._deep_done)
                self._runner.failed.connect(self._deep_failed)
            self._runner.submit(*job)
        except Exception as e:  # noqa: BLE001
            log(f"deeper check: {type(e).__name__}: {e}")

    def _deep_done(self, generation, answer):
        if generation == self._runner.generation():
            self._deep = (self._job_key, answer)
            self.schedule()

    def _deep_failed(self, _generation, text):
        log(f"deeper check: {text}")

    def _show_findings(self, found):
        try:
            self.findings = found
            self.view.set(found)
            self._unmark()
            for finding in found:
                if finding.param and finding.severity in (fd.STOP, fd.WARN):
                    self.mark(finding.param, finding.severity)
            self._enable_run(not self._stopped())
        except Exception as e:  # noqa: BLE001
            log(f"showing the check: {type(e).__name__}: {e}")
            self._enable_run(True)

    def _stopped(self):
        return self.host.busy() or any(f.severity == fd.STOP for f in self.findings)

    def _enable_run(self, on):
        """Only undoes what it did itself: the engine disables and enables its button around a run."""
        if not safe.alive(self.widget) or self.widget.isRunning():
            return
        if not on:
            self._run_disabled = True
            self.widget.runButton().setEnabled(False)
        elif self._run_disabled:
            self._run_disabled = False
            self.widget.runButton().setEnabled(True)

    def mark(self, name, severity):
        old = self._marked.pop(name, None)
        if old is not None and safe.alive(old[0]):
            old[0].setStyleSheet(old[1])
        if not severity:
            return
        label = self.host.label(name)
        if label is None:
            return
        colour = tk.ambient(None)["danger" if severity == fd.STOP else "warning"]
        self._marked[name] = (label, label.styleSheet())
        label.setStyleSheet(f"QLabel, QCheckBox {{ color: {colour}; font-weight: 700; }}")

    def _unmark(self):
        for name in list(self._marked):
            self.mark(name, "")

    def busy_changed(self):
        if not self.dressed or not safe.alive(self.widget):
            return
        self.view.set_busy(tr("Preparing…") if self.host.busy() else "")
        self._enable_run(not self._stopped())
        if not self.host.busy():
            self.schedule()

    def _apply_fix(self, fix):
        try:
            fd.apply(fix, self.host)
        except Exception as e:  # noqa: BLE001 - a button
            log(f"fix {fix.id}: {type(e).__name__}: {e}")
            self.widget.messageBar().pushMessage("", tr("This fix could not be done. Nothing was changed."),
                                                 level=Qgis.MessageLevel.Warning, duration=6)
        self._job_key = self._deep = None
        self.schedule()

    def _run_anyway(self):
        self._allow = True
        self._enable_run(True)
        self.widget.runAlgorithm()

    # ---- the run ---------------------------------------------------------------------------------------------
    def run(self, engine_run):
        """In place of the engine's ``runAlgorithm``: the gate, then the engine's own."""
        allow, self._allow = self._allow, False
        w = self.widget
        if w.isRunning():
            return engine_run(w)
        if self.dressed and not self._gate(allow):
            return None
        self._before()
        if self.dressed:
            self._progress_row(True)
        quiet = self._quiet_crs_question()
        try:
            return engine_run(w)
        finally:
            if quiet is not None:
                quiet[0].value = quiet[1]
            if self.dressed and safe.alive(w):
                if w.isRunning():
                    self._show_running()
                else:
                    self._progress_row(False)
                    self.schedule()         # refused by the engine, or already over

    def _gate(self, allow):
        try:
            self.pressed = True
            self.check_now()
            if self.host.busy():
                return False
            stops = [f for f in self.findings if f.severity == fd.STOP]
            if stops and (not allow or any(f.hard for f in stops)):
                self._enable_run(False)
                return False
            return True
        except Exception as e:  # noqa: BLE001 - our check never keeps a tool from running
            log(f"gate: {type(e).__name__}: {e}")
            return True

    def _quiet_crs_question(self):
        """The strip has said that the systems differ and Run was pressed: the engine's yes/no box about it is not
        asked again for this call. Changed in memory only. -> (setting, its value) to put back, or None"""
        try:
            if not any(f.id in CRS_WARNINGS and f.severity in (fd.WARN, fd.STOP) for f in self.findings):
                return None
            from processing.core.ProcessingConfig import ProcessingConfig

            setting = ProcessingConfig.settings[ProcessingConfig.WARN_UNMATCHING_CRS]
            old = setting.value
            setting.value = False
            return setting, old
        except Exception as e:  # noqa: BLE001
            log(f"crs question: {e}")
            return None

    def _before(self):
        self.ticket = None
        self._finished = False
        try:
            parameters = self.host.parameters()
            facts = self.facts
            if not self.dressed:
                facts = facts_mod.gather(self.host.alg, parameters, self.host.context(), QgsProject.instance())
            else:
                self._drop_page()
            self.parameters = parameters
            self.ticket = result_mod.before_run(self.host, parameters, facts)
        except NotImplementedError:
            pass
        except Exception as e:  # noqa: BLE001
            log(f"before the run: {type(e).__name__}: {e}")

    def before_finish(self, successful, context):
        """The names of temporary results, before the engine loads them."""
        try:
            if not successful or self.widget.in_place or getattr(self.widget, "iterateParam", None) is not None:
                return
            name = names.result_name(self.host.alg, getattr(self, "parameters", {}), context)
            if name:
                _rename(self.host.alg, getattr(self, "parameters", {}), context, name)
        except Exception as e:  # noqa: BLE001
            log(f"naming the result: {type(e).__name__}: {e}")

    def _engine_finished(self, *_args):
        self._finished = True

    def after_finish(self, successful, results, context, feedback):
        try:
            self._stop_running()
            ticket, self.ticket = self.ticket, None
            if ticket is None:
                return
            if getattr(self.widget, "iterateParam", None) is not None:
                results = {}            # the engine hands the parameters back here, not results
            record = result_mod.after_run(ticket, bool(successful and self._finished), dict(results or {}), context,
                                          feedback)
            self.record = record
            from processing.core.ProcessingConfig import ProcessingConfig

            closes = successful and not self.widget.in_place \
                and not ProcessingConfig.getSetting(ProcessingConfig.KEEP_DIALOG_OPEN)
            if closes or self.widget.in_place:
                from . import plugin

                result_mod.announce(record, plugin())
            elif self.dressed and safe.alive(self.widget):
                page = result_mod.card(record, self.host)
                self._show_page(page)
        except NotImplementedError:
            pass
        except Exception as e:  # noqa: BLE001 - the log page still says all that happened
            log(f"after the run: {type(e).__name__}: {e}")
        finally:
            if self.dressed and safe.alive(self.widget):
                self._run_disabled = False
                self.schedule()

    # ---- the result page -------------------------------------------------------------------------------------
    def _show_page(self, page):
        tabs = self.widget.tabWidget()
        self._drop_page()
        self._page = page
        tabs.addTab(page, tr("Result"))
        tabs.setCurrentWidget(page)

    def _drop_page(self):
        page, self._page = self._page, None
        self._running = None
        self._clock.stop()
        if page is None or not safe.alive(page) or not safe.alive(self.widget):
            return
        tabs = self.widget.tabWidget()
        index = tabs.indexOf(page)
        if index >= 0:
            tabs.removeTab(index)
        page.hide()
        page.deleteLater()

    def _show_running(self):
        try:
            running = _Running()
            running.details.clicked.connect(self._show_log)
            self._show_page(running)
            self._running = running
            self._clock.start()
        except Exception as e:  # noqa: BLE001 - the engine's log page shows the progress
            log(f"running page: {e}")

    def _stop_running(self):
        if self._running is not None and safe.alive(self.widget):
            self._drop_page()
            self.widget.showLog()
        if self.dressed and safe.alive(self.widget):
            self._progress_row(False)

    def _show_log(self, _checked=False):
        self.widget.showLog()

    def _tick(self):
        if self._running is None or not safe.alive(self.widget):
            self._clock.stop()
        elif not self.widget.isRunning():       # ended without a finish (a run per feature that failed)
            self._stop_running()
            self.schedule()
        else:
            self._running.tick()

    # ---- what happens to the window --------------------------------------------------------------------------
    def eventFilter(self, obj, event):
        try:
            if obj is self.widget and self.dressed:
                kind = event.type()
                if kind == QEvent.Type.Show:
                    self._place_known()
                    self.schedule()
                elif kind == QEvent.Type.PaletteChange:
                    self._restyle()
                elif kind == QEvent.Type.ActivationChange and self.widget.isActiveWindow():
                    self.schedule()             # a file may have come or gone while the user was away
        except Exception as e:  # noqa: BLE001 - a filter of Qt
            log(f"window event: {e}")
        return False


def _layer_ids(values):
    """The layers of the project that the values of the form name."""
    project = QgsProject.instance()
    for value in values:
        if isinstance(value, QgsProcessingFeatureSourceDefinition):
            value = value.source.staticValue()
        if isinstance(value, QgsMapLayer):
            value = value.id()
        if isinstance(value, (list, tuple)):
            yield from _layer_ids(value)
        elif isinstance(value, str) and project.mapLayer(value) is not None:
            yield value


def _is_temporary(value):
    if isinstance(value, QgsProcessingOutputLayerDefinition):
        value = value.sink.staticValue()
    return value in (None, "", "TEMPORARY_OUTPUT", "memory:")


def _rename(alg, parameters, context, name):
    """Gives the temporary results of this run Biruni's name, one no other layer of the map has. Files keep the
    engine's rule, and a result the tool named itself keeps its name."""
    outputs = {p.name(): p for p in alg.destinationParameterDefinitions() if _is_temporary(parameters.get(p.name()))}
    found = [(dest, d) for dest, d in context.layersToLoadOnCompletion().items() if d.outputName in outputs]
    for dest, details in found:
        own = context.layerToLoadOnCompletionDetails(dest)
        label = outputs[details.outputName].description()
        asked = str(getattr(parameters.get(details.outputName), "destinationName", "") or "")
        if own.name and own.name not in (label, details.outputName, asked):
            continue
        own.name = names.free_layer_name(name if len(found) == 1 else f"{name} ({label})")
        own.forceName = True
