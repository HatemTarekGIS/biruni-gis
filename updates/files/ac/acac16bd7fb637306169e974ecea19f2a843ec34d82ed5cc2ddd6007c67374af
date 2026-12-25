"""The index of a LAS/LAZ file (.copc.laz), built by Biruni where the engine cannot (review 12-24, G3-01).

The engine starts its indexer, untwine, with its path unquoted: in a program folder with a space in its name - the
normal install, "Biruni GIS" - it never starts, and a point file is shown as its outline only. The engine takes an
index that is already beside the file (<name>.copc.laz), so Biruni starts the same untwine properly and puts the
index there, or in the user's cache when that folder cannot be written.
"""
import hashlib
import os
import shutil
import tempfile

from qgis.core import Qgis, QgsApplication, QgsPointCloudLayer, QgsProject, QgsTask
from qgis.gui import QgsCustomDropHandler
from qgis.PyQt.QtCore import QTimer
from qgis.PyQt.QtWidgets import QProgressBar, QPushButton

from . import external_tools as xt
from . import safe_write, tool_paths
from .i18n import tr
from .tool_paths import Cancelled
from .version import APP_NAME
from .safe_text import bar_text

EXTENSIONS = (".las", ".laz")
_JOBS = {}          # file -> the running job


class IndexFailed(Exception):
    pass


def untwine_exe():
    return os.path.normpath(os.path.join(QgsApplication.libexecPath(), "untwine.exe"))


def engine_breaks_indexing():
    return os.name == "nt" and " " in untwine_exe()


def _is_points(path):
    low = path.lower()
    return low.endswith(EXTENSIONS) and not low.endswith(".copc.laz") and os.path.isfile(path)


def sibling(path):
    return os.path.splitext(path)[0] + ".copc.laz"


def cached(path):
    """Where the index of a file in a read-only folder is kept; a changed file gets a new one."""
    st = os.stat(path)
    key = f"{safe_write.real(path)}|{st.st_size}|{st.st_mtime_ns}"
    root = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(root, APP_NAME, "point_index", hashlib.sha1(key.encode("utf-8")).hexdigest() + ".copc.laz")


def takes(path):
    """Biruni has to deal with this file before the engine sees it."""
    return engine_breaks_indexing() and _is_points(path) and not os.path.isfile(sibling(path))


def _writable(folder):
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def build(path, feedback=None, progress=None):
    """The index of ``path``: the one that is there, or a new one. Returns its path. Raises IndexFailed or Cancelled;
    the point file is only read, and nothing half made is left."""
    for have in (sibling(path), cached(path)):
        if os.path.isfile(have):
            return have
    exe = untwine_exe()
    if not os.path.isfile(exe):
        raise IndexFailed("untwine.exe")
    target = sibling(path) if _writable(os.path.dirname(os.path.abspath(path))) else cached(path)
    work = tool_paths.work_dir("biruni_pdal_")
    try:
        src = path
        if len(os.path.abspath(path)) >= tool_paths.LONG:
            src = tool_paths.stage_in(path, work, "input" + os.path.splitext(path)[1], feedback)
        engine_bin = os.path.join(xt.engine_root(), "bin")
        env = dict(os.environ, PATH=os.pathsep.join([os.path.dirname(exe), engine_bin, os.environ.get("PATH", "")]))
        with safe_write.safe_output(target, loaded_ok=True) as out:     # a new file: no layer reads it yet
            dst = out.tmp if len(out.tmp) < tool_paths.LONG else os.path.join(work, "output.copc.laz")
            code, text = xt.run([exe, f"--files={src}", f"--output_dir={dst}", "--progress_debug"], env=env,
                                feedback=feedback, progress=progress)
            if code is None:
                raise Cancelled()
            if code != 0 or not os.path.isfile(dst) or not os.path.getsize(dst):
                lines = [ln for ln in text.splitlines() if ln.strip() and "progress" not in ln]
                raise IndexFailed("\n".join(lines[-3:])[-300:] or str(code))
            if dst != out.tmp:
                tool_paths.move(dst, out.tmp)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return target


def _source_for(path):
    """(address, provider) of the layer: the file itself when the index is beside it, so the project keeps it."""
    return (path, "pdal") if os.path.isfile(sibling(path)) else (cached(path), "copc")


class _Job(QgsTask):
    def __init__(self, path):
        super().__init__(tr("Building the point cloud index: {file}").format(file=os.path.basename(path)),
                         QgsTask.Flag.CanCancel)
        self.path, self.error, self.then, self.index = path, "", [], ""

    def run(self):
        try:
            self.index = build(self.path, self, self.setProgress)
            return True
        except Cancelled:
            return False
        except Exception as e:  # noqa: BLE001 - said on the main thread
            self.error = str(e)
            return False

    def finished(self, ok):
        _JOBS.pop(safe_write.real(self.path), None)
        for done in self.then:
            done(ok, self)


def busy():
    return bool(_JOBS)


def _start(iface, path, then):
    """Builds the index in the background with a progress bar and Cancel, then calls ``then`` on the main thread."""
    key = safe_write.real(path)
    job = _JOBS.get(key)
    if job is not None:
        job.then.append(then)
        return
    job = _JOBS[key] = _Job(path)
    bar = iface.messageBar()
    item = bar.createMessage(APP_NAME, bar_text(job.description()))
    meter = QProgressBar()
    meter.setRange(0, 100)
    stop = QPushButton(tr("Cancel"))
    stop.clicked.connect(lambda _=False: job.cancel())
    item.layout().addWidget(meter)
    item.layout().addWidget(stop)
    bar.pushWidget(item, Qgis.MessageLevel.Info, 0)

    def on_progress(p):
        try:
            meter.setValue(int(p))
        except RuntimeError:      # the user closed the message: the task goes on
            pass

    job.progressChanged.connect(on_progress)

    def report(ok, job):
        try:
            bar.popWidget(item)
        except RuntimeError:
            pass
        name = os.path.basename(path)
        if ok:
            if not os.path.isfile(sibling(path)):
                bar.pushMessage(APP_NAME, bar_text(tr("{file}: its folder cannot be written, so the point cloud index is kept "
                                             "on this computer.").format(file=name)), Qgis.MessageLevel.Info, 10)
        elif job.error:
            bar.pushMessage(APP_NAME, bar_text(tr(
                "{file} cannot be drawn: its index could not be built. The point file was not changed. Check the free "
                "disk space and that the file is complete, then add it again. Details: {why}").format(
                    file=name, why=job.error)), Qgis.MessageLevel.Critical, 0)

    job.then += [report, then]
    QgsApplication.taskManager().addTask(job)


def add(iface, path, name=None):
    """Index ``path``, then add it to the map."""
    def done(ok, _job):
        if ok:
            uri, provider = _source_for(path)
            QgsProject.instance().addMapLayer(QgsPointCloudLayer(
                uri, name or os.path.splitext(os.path.basename(path))[0], provider))

    _start(iface, path, done)


def repair(iface, layer_id):
    """A layer the engine could not index: index its file and give the layer the index, in its place."""
    layer = QgsProject.instance().mapLayer(layer_id)
    if layer is None or layer.dataProvider() is None or layer.dataProvider().hasValidIndex():
        return
    path = layer.source()
    if not _is_points(path) or os.path.isfile(sibling(path)):     # an index that is there and unreadable: leave it
        return

    def done(ok, _job):
        lyr = QgsProject.instance().mapLayer(layer_id)
        if not ok or lyr is None or lyr.source() != path:
            return
        style = lyr.renderer().clone() if lyr.renderer() is not None and lyr.renderer().type() != "extent" else None
        uri, provider = _source_for(path)
        lyr.setDataSource(uri, lyr.name(), provider)
        if style is not None:
            lyr.setRenderer(style)
        lyr.triggerRepaint()

    _start(iface, path, done)


class _Drop(QgsCustomDropHandler):
    def __init__(self, iface):
        super().__init__()
        self.iface = iface

    def handleFileDrop(self, file):  # noqa: N802
        if not takes(file):
            return False
        add(self.iface, file)
        return True


def install(plugin):
    """Dropped files are indexed before the engine tries; layers it added some other way (a project opened, the Data
    Source Manager) are repaired. Returns the undo."""
    iface, project = plugin.iface, QgsProject.instance()
    drop = _Drop(iface)
    iface.registerCustomDropHandler(drop)

    def later(layer_id):
        QTimer.singleShot(0, lambda: repair(iface, layer_id))

    def on_added(layers):
        for lyr in layers:
            if not isinstance(lyr, QgsPointCloudLayer) or lyr.providerType() != "pdal":
                continue
            if engine_breaks_indexing():
                later(lyr.id())
            else:       # the engine indexes by itself; step in only when it says it could not
                lyr.raiseError.connect(lambda msg, i=lyr.id(): later(i) if "COPC" in msg else None)

    project.layersAdded.connect(on_added)

    def undo():
        iface.unregisterCustomDropHandler(drop)
        try:
            project.layersAdded.disconnect(on_added)
        except (TypeError, RuntimeError):
            pass
        for job in list(_JOBS.values()):
            job.cancel()

    return undo
