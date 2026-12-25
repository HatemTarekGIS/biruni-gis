"""What the check and the result know of the window. They call this and never touch the widget."""
from qgis.core import (QgsApplication, QgsMapLayer, QgsProcessingAlgorithm, QgsProcessingAlgRunnerTask,
                       QgsProcessingContext, QgsProcessingFeedback)
from qgis.gui import QgsProcessingParametersGenerator
from qgis.PyQt.QtCore import QObject

from ..ui_kit import safe
from . import log


class _SideRun(QObject):
    """One helper tool run in the background. It keeps the task and what the task uses until it has ended."""

    def __init__(self, host, alg, params, done):
        super().__init__(host.widget)
        from processing.tools import dataobjects

        self.host, self.done = host, done
        self.alg = alg
        self.feedback = QgsProcessingFeedback()
        self.context = dataobjects.createContext(self.feedback)
        self.params = dict(params)
        self.task = None

    def start(self):
        if self.alg.flags() & QgsProcessingAlgorithm.Flag.FlagNoThreading:
            results, ok = self.alg.run(self.params, self.context, self.feedback, {}, False)
            self.ended(ok, results)
            return
        self.task = QgsProcessingAlgRunnerTask(self.alg, self.params, self.context, self.feedback)
        if self.task.isCanceled():          # the parameters were refused before it could start
            self.ended(False, {})
            return
        self.task.executed.connect(self.ended)
        QgsApplication.taskManager().addTask(self.task)

    def ended(self, ok, results):
        self.host.sides.discard(self)
        try:
            out = dict(results or {})
            for key, value in out.items():          # temporary layers are handed over, or they die with the context
                if isinstance(value, str) and self.context.temporaryLayerStore().mapLayer(value) is not None:
                    out[key] = self.context.takeResultLayer(value)
            if not ok:
                log(f"side run {self.alg.id()}: {self.feedback.textLog()[-600:]}")
            self.done(ok, out)
        except Exception as e:  # noqa: BLE001 - a slot of the task manager
            log(f"side run {self.alg.id()}: {e}")
        self.done = None
        self.host.busy_changed()


class Host:
    alg = None
    alg_id = ""
    in_place = False

    def __init__(self, widget, dress=None):
        self.widget = widget
        self.dress = dress
        self.alg = widget.algorithm()
        self.alg_id = self.alg.id()
        self.in_place = bool(getattr(widget, "in_place", False))
        self.sides = set()
        self._context = None
        self._next = []
        self.skips_invalid = False
        self._hooked = False

    def parameters(self):
        """-> dict; never raises; {} when the form is incomplete"""
        try:
            panel = self.widget.mainWidget()
            if panel is None:
                return {}
            return dict(panel.createProcessingParameters(QgsProcessingParametersGenerator.Flag.SkipValidation))
        except Exception:  # noqa: BLE001 - a box that holds nonsense: the engine's own run says so
            return {}

    def context(self):
        """-> QgsProcessingContext, our own: the one of a run belongs to the run."""
        if self._context is None:
            from processing.tools import dataobjects

            self._context = dataobjects.createContext()
        try:
            self.widget.applyContextOverrides(self._context)
        except (AttributeError, RuntimeError):
            pass
        return self._context

    def set_value(self, name, value):
        panel = self.widget.mainWidget()
        wrapper = panel.wrappers.get(name) if panel is not None else None
        if wrapper is None:
            return
        if isinstance(value, QgsMapLayer):
            value = value.id() if value.id() else value
        wrapper.setParameterValue(value, panel.processing_context)
        self.recheck()

    def label(self, name):
        """The words beside a field, or the field itself when it has none."""
        panel = self.widget.mainWidget()
        wrapper = getattr(panel, "wrappers", {}).get(name)
        if wrapper is None:
            return None
        for get in ("wrappedLabel", "label"):
            found = getattr(wrapper, get, None)
            found = found() if get == "wrappedLabel" and callable(found) else found
            if found is not None and safe.alive(found):
                return found
        widget = getattr(wrapper, "wrappedWidget", lambda: None)()
        return widget

    def mark(self, name, severity):
        """Marks a field of the form ("" takes the mark off)."""
        if self.dress is not None:
            self.dress.mark(name, severity)

    def side_run(self, alg_id, params, done):
        """A helper tool run in the background; ``done(ok, results)``. Temporary results come as layers."""
        alg = QgsApplication.processingRegistry().createAlgorithmById(alg_id)
        if alg is None:
            done(False, {})
            return
        side = _SideRun(self, alg, params, done)
        self.sides.add(side)
        self.busy_changed()
        side.start()

    def busy(self):
        return bool(self.sides)

    def busy_changed(self):
        if self.dress is not None:
            self.dress.busy_changed()

    def for_next_run(self, fn):
        """``fn(context)``, applied once, when the next run is about to start."""
        if not self._hooked:
            self.widget.algorithmAboutToRun.connect(self._about_to_run)
            self._hooked = True
        self._next.append(fn)

    def _about_to_run(self, context=None):
        fns, self._next = self._next, []
        self.skips_invalid = False
        for fn in fns:
            try:
                fn(context if isinstance(context, QgsProcessingContext) else self.widget.context)
            except Exception as e:  # noqa: BLE001 - a slot
                log(f"for the next run: {e}")

    def recheck(self):
        if self.dress is not None:
            self.dress.schedule()

    def window(self):
        """-> QWidget, to be the parent of a window that is opened from here"""
        return self.widget
