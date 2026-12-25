"""A vector layer written in another system into a new GeoPackage. No window, and no file is ever replaced."""
import os
import tempfile

from qgis.core import (QgsCoordinateTransform, QgsProject, QgsVectorFileWriter, QgsVectorLayer)

from .. import row_count
from ..free_names import free_path
from ..i18n import tr


def suggested_path(layer, code, project=None):
    """A free file name beside the layer's own file, or in the project's folder."""
    project = project or QgsProject.instance()
    source = layer.source().split("|")[0]
    folder = os.path.dirname(source) if os.path.isfile(source) else ""
    folder = folder or project.absolutePath() or os.path.join(os.path.expanduser("~"), "Documents")
    name = "".join(c for c in layer.name() if c not in '<>:"/\\|?*').strip(" .") or "layer"
    tail = "".join(c for c in code.replace(":", "_") if c.isalnum() or c == "_")[:30]
    return free_path(os.path.join(folder, f"{name}_{tail}.gpkg"))


def write(layer, target, path, project=None):
    """Writes ``layer`` in ``target`` into the new file ``path``, through the operation the project uses.
    -> (the new layer, not added to the project; features written; an approximate operation was used).
    Raises OSError with a sentence for the user; nothing is left behind then."""
    project = project or QgsProject.instance()
    if not path.lower().endswith(".gpkg"):
        path += ".gpkg"
    if os.path.exists(path):
        raise OSError(tr("There is already a file of that name. Choose another name: nothing is replaced."))
    if not layer.crs().isValid():
        raise OSError(tr("This layer has no coordinate system yet. Define it first, then convert."))
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        raise OSError(tr("This folder does not exist."))
    transform = QgsCoordinateTransform(layer.crs(), target, project)
    transform.setAllowFallbackTransforms(True)
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = os.path.splitext(os.path.basename(path))[0]
    options.fileEncoding = "UTF-8"
    options.ct = transform
    fid = layer.fields().lookupField("fid")
    if fid >= 0:                     # a field of this name that is not a proper key stays an ordinary field
        options.layerOptions = ["FID=biruni_fid"]
    # written beside the target under a name of its own, then given the name: a half-written file never carries it
    with tempfile.TemporaryDirectory(prefix=".biruni_convert_", dir=folder) as work:
        part = os.path.join(work, "new.gpkg")
        result = QgsVectorFileWriter.writeAsVectorFormatV3(layer, part, project.transformContext(), options)
        code, message = result[0], result[1]
        if code != QgsVectorFileWriter.WriterError.NoError:
            raise OSError(tr("The new file could not be written: {e}").format(e=message))
        check = QgsVectorLayer(f"{part}|layername={options.layerName}", "check", "ogr")
        count = check.featureCount() if check.isValid() else -1
        expected = row_count.count(layer)     # the engine's guess would call a whole conversion incomplete
        del check
        if count < 0 or (expected >= 0 and count < expected):
            raise OSError(tr("Not every feature could be converted ({n} of {all}). No file was written.").format(
                n=max(count, 0), all=expected))
        fallback = transform.fallbackOperationOccurred()
        try:
            os.rename(part, path)            # fails when a file appeared meanwhile: never replaces
        except OSError as exc:
            raise OSError(tr("The new file could not be written: {e}").format(e=exc.strerror or exc)) from exc
    out = QgsVectorLayer(f"{path}|layername={options.layerName}", f"{layer.name()} ({target.authid()})", "ogr")
    return out, count, fallback
