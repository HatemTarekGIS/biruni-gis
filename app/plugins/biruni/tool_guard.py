"""No tool of the engine may write over its own input either (review 12-24, L17-12).

Biruni's own tools refuse it in ``BiruniAlgorithm``. The engine's tools (Buffer, Dissolve, Reproject...) do not: with a
shapefile the engine deletes the old files first and then fails, and the shapefile is gone. Their code is compiled, so
the question is asked at the three doors every run goes through: the tool window, the batch window and scripts."""
import functools

from .algorithms.base import same_file_message
from .safe_text import bar_text

_MARK = "_biruni_guarded"


def _message(alg, parameters, context):
    try:
        return same_file_message(alg, parameters, context) if parameters else ""
    except Exception as e:  # noqa: BLE001 - a guard that cannot read a parameter never stops a tool
        from qgis.core import QgsMessageLog

        QgsMessageLog.logMessage(f"tool guard: {e}", "Biruni GIS")
        return ""


def _wrap(owner, name, make, static=False):
    old = getattr(owner, name)
    if getattr(old, _MARK, False):
        return
    new = functools.wraps(old)(make(old))
    setattr(new, _MARK, True)
    setattr(owner, name, staticmethod(new) if static else new)


def _script(old):
    def run(algOrName, parameters, onFinish=None, feedback=None, context=None):  # noqa: N803 - the engine's names
        from qgis.core import QgsApplication, QgsProcessingAlgorithm, QgsProcessingContext, QgsProcessingException

        alg = algOrName if isinstance(algOrName, QgsProcessingAlgorithm) else \
            QgsApplication.processingRegistry().algorithmById(str(algOrName))
        if alg is not None:
            own = context
            if own is None:
                from qgis.core import QgsProject

                own = QgsProcessingContext()
                own.setProject(QgsProject.instance())
            msg = _message(alg, parameters, own)
            if msg:
                raise QgsProcessingException(msg)
        return old(algOrName, parameters, onFinish, feedback, context)
    return run


def _window(old):
    def run(self):
        from qgis.PyQt.QtWidgets import QMessageBox

        try:
            parameters = self.mainWidget().createProcessingParameters() if self.mainWidget() is not None else {}
        except Exception:  # noqa: BLE001 - an empty or wrong box: the engine's own run says so
            parameters = {}
        msg = _message(self.algorithm(), parameters, self.processingContext()) if parameters else ""
        if msg:
            QMessageBox.warning(self, self.algorithm().displayName(), msg)
            return None
        return old(self)
    return run


def _batch(old):
    def row(self, *args, **kwargs):
        parameters, ok = old(self, *args, **kwargs)
        context = kwargs.get("context") or (args[1] if len(args) > 1 else None)
        msg = _message(self.alg, parameters, context) if ok and context is not None else ""
        if not msg:
            return parameters, ok
        bar = getattr(self.parent, "messageBar", None)
        if bar is not None:
            bar().pushWarning("", bar_text(msg))
        return {}, False
    return row


def install():
    from processing.core.Processing import Processing
    from processing.gui.algorithm_widget import AlgorithmWidget
    from processing.gui.BatchPanel import BatchPanel

    _wrap(Processing, "runAlgorithm", _script, static=True)
    _wrap(AlgorithmWidget, "runAlgorithm", _window)
    _wrap(BatchPanel, "parametersForRow", _batch)
