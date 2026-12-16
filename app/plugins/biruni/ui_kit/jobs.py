"""Background work for the panels: one job at a time, debounced, cancellable, never stale.

``work(args, feedback)`` runs in a QgsTask thread. It may touch only ``args`` (plain data and a sources.Snap),
checks ``feedback.isCanceled()`` now and then, may call ``feedback.setProgress(percent)``, and returns plain data. It makes no QObject and no pixmap.
A result that belongs to an older submit is dropped: the generation number says which one a result is."""
import time

from qgis.core import QgsApplication, QgsFeedback, QgsProject, QgsTask
from qgis.PyQt.QtCore import QObject, QTimer, pyqtSignal

from ..i18n import tr
from .safe import Connections

_KEEP = set()    # tasks that are running: Python must not collect them before the manager is done with them
PROGRESS_GAP = 0.1


class _Mail(QObject):
    ended = pyqtSignal(int, object, str)


class _Task(QgsTask):
    """Runs the work; ``finished`` (called in the main thread) posts the outcome to the runner's mailbox."""

    def __init__(self, gen, work, args, feedback, mail):
        flags = QgsTask.Flag.CanCancel | QgsTask.Flag.Hidden | QgsTask.Flag.Silent
        super().__init__("Biruni background job", flags)
        self._gen = gen
        self._work = work
        self._args = args
        self._fb = feedback
        self._mail = mail
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = self._work(self._args, self._fb)
        except Exception as e:  # noqa: BLE001 - nothing may raise out of a worker
            self.error = f"{type(e).__name__}: {e}"
            return False
        return not self._fb.isCanceled()

    def cancel(self):
        self._fb.cancel()
        super().cancel()

    def finished(self, ok):
        _KEEP.discard(self)
        canceled = self._fb.isCanceled()
        try:
            self._mail.ended.emit(self._gen, None if canceled or self.error else self.result,
                                  "canceled" if canceled and not self.error else self.error)
        except RuntimeError:    # the runner is already deleted
            pass
        self._work = self._args = None


class JobRunner(QObject):
    """``submit(work, args, layer_ids)`` returns the generation number and, after ``debounce_ms`` without a newer
    submit, runs the work in a task. ``done(gen, result)`` or ``failed(gen, text)`` follow, only for the newest
    submit; ``progress(gen, 0..1)`` at most ten times a second. A newer submit, ``cancel()`` and removing one of
    the ``layer_ids`` from the project cancel the running work (removing a layer also gives ``failed``)."""

    done = pyqtSignal(int, object)
    failed = pyqtSignal(int, str)
    progress = pyqtSignal(int, float)

    def __init__(self, parent, debounce_ms=350):
        super().__init__(parent)
        self._debounce = debounce_ms
        self._gen = 0
        self._active = None        # the generation whose result is wanted
        self._pending = None       # (gen, work, args, layer_ids) waiting for the debounce
        self._live = {}            # gen -> task, until it has finished
        self._layers = ()
        self._fb_handle = None
        self._last_progress = 0.0
        self._closed = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._start)
        self._mail = _Mail(self)
        self._mail.ended.connect(self._ended)      # stays connected after teardown: it only keeps the books
        self._conns = Connections()
        self._conns.connect(QgsProject.instance().layersWillBeRemoved, self._layers_removing)

    # -- the API --------------------------------------------------------------------------------------------
    def submit(self, work, args=(), layer_ids=()):
        if self._closed:
            return self._gen
        self._gen += 1
        self._cancel_running()
        self._active = self._gen
        self._pending = (self._gen, work, args, tuple(layer_ids))
        self._layers = tuple(layer_ids)
        self._timer.start(max(0, int(self._debounce)))
        return self._gen

    def cancel(self):
        self._active = None
        self._pending = None
        self._timer.stop()
        self._cancel_running()

    def busy(self):
        return self._active is not None

    def generation(self):
        return self._gen

    def running(self):
        """How many tasks have not finished yet (a cancelled one counts until it has stopped)."""
        return len(self._live)

    def teardown(self):
        self._closed = True
        self.cancel()
        self._conns.close()

    # -- internals ------------------------------------------------------------------------------------------
    def _cancel_running(self):
        if self._fb_handle is not None:
            QObject.disconnect(self._fb_handle)
            self._fb_handle = None
        for task in list(self._live.values()):
            task.cancel()

    def _start(self):
        if self._closed or self._pending is None:
            return
        gen, work, args, _ids = self._pending
        self._pending = None
        fb = QgsFeedback()
        self._fb_handle = fb.progressChanged.connect(self._on_progress)
        task = _Task(gen, work, args, fb, self._mail)
        self._live[gen] = task
        _KEEP.add(task)
        QgsApplication.taskManager().addTask(task)

    def _on_progress(self, value):
        now = time.monotonic()
        if self._active is not None and now - self._last_progress >= PROGRESS_GAP:
            self._last_progress = now
            self.progress.emit(self._active, max(0.0, min(1.0, float(value) / 100.0)))

    def _ended(self, gen, result, error):
        self._live.pop(gen, None)
        if self._closed or gen != self._active:
            return
        self._active = None
        if error == "canceled":
            return
        if error:
            self.failed.emit(gen, error)
        else:
            self.done.emit(gen, result)

    def _layers_removing(self, ids):
        if self._active is None or not self._layers or not set(ids) & set(self._layers):
            return
        gen = self._active
        self.cancel()
        self.failed.emit(gen, tr("The layer is no longer in the map"))
