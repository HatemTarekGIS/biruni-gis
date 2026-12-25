"""The DWG buttons: open a DWG drawing as GIS layers (through CAD to GIS), and save layers or a DXF as a DWG."""
import os
import shutil
import tempfile
import threading

from qgis.core import Qgis, QgsSettings, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QApplication, QFileDialog, QProgressDialog

from .. import row_count, safe_write
from .. import text_encoding as te
from ..extent_check import has_place, with_room
from ..i18n import tr
from ..ui_kit.dialogs import run_dialog
from ..version import APP_NAME
from . import core
from ..safe_text import bar_text

DIR_KEY = "biruni/dwg_dir"


def _dir():
    return QgsSettings().value(DIR_KEY, "") or os.path.expanduser("~")


def _remember(path):
    QgsSettings().setValue(DIR_KEY, os.path.dirname(path))


def _bar(plugin, text, level=Qgis.MessageLevel.Success, seconds=10):
    plugin.iface.messageBar().pushMessage(APP_NAME, bar_text(text), level, seconds)


def _missing(plugin):
    _bar(plugin, tr("LibreDWG, which reads and writes DWG drawings, is not installed with the program."),
         Qgis.MessageLevel.Warning, 10)


def open_ui(plugin, path=None, run=None):
    """Pick a DWG and open CAD to GIS on it (layers, arcs, blocks, Arabic texts as from a DXF)."""
    if not core.available():
        _missing(plugin)
        return None
    if path is None:
        path, _f = QFileDialog.getOpenFileName(plugin.iface.mainWindow(), tr("Open a DWG Drawing"), _dir(),
                                               "AutoCAD DWG (*.dwg *.DWG)")
        if not path:
            return None
    _remember(path)
    if not core.version_of(path):
        _bar(plugin, tr("This is not a DWG drawing."), Qgis.MessageLevel.Warning, 8)
        return None
    if run is None:
        import processing

        run = processing.execAlgorithmDialog
    return run("biruni:cadtogis", {"INPUT": path})


def _chosen(plugin):
    try:
        sel = [l for l in plugin.iface.layerTreeView().selectedLayers() if isinstance(l, QgsVectorLayer)]
    except AttributeError:
        sel = []
    return sel


def layers_extent(layers, target_crs):
    """What the layers cover, in ``target_crs``, with room around it (one point is a place too); None: nothing."""
    from qgis.core import QgsCoordinateTransform, QgsProject

    ext = None
    for l in layers:
        e = l.extent()
        if not has_place(e):
            continue
        if target_crs.isValid() and l.crs().isValid() and l.crs() != target_crs:
            e = QgsCoordinateTransform(l.crs(), target_crs, QgsProject.instance()).transformBoundingBox(e)
        ext = e if ext is None else (ext.combineExtentWith(e) or ext)
    return None if ext is None else with_room(ext, geographic=target_crs.isValid() and target_crs.isGeographic())


def _fitting_codepage(text):
    """The code page that holds the drawing's texts: Arabic first, then the other Windows ones."""
    for enc in ["cp1256", "cp1252"] + [c for c in te.DXF_CODEPAGES if c != "utf-8"]:
        try:
            text.encode(enc)
            return enc
        except (UnicodeEncodeError, LookupError):
            continue
    return "cp1256"


def _fix_dxf_codepage(path, codepage="ANSI_1256", encoding="cp1256"):
    """Ensure the DXF file is encoded in ``encoding`` (Windows-1256 for Arabic) and declares ``codepage`` in
    its header. Qt6's QgsDxfExport may write UTF-8 bytes even when asked for cp1256; re-encoding keeps Arabic
    layer names and text labels readable in every AutoCAD version. ``codepage`` None: the one that fits."""
    import codecs
    import re

    with open(path, "rb") as fh:
        raw = fh.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode(encoding, "replace")
    if codepage is None:
        encoding = _fitting_codepage(text)
        codepage = te.DXF_CODEPAGES.get(encoding, "ANSI_1256")
    nl = "\r\n" if "\r\n" in text else "\n"
    if re.search(r"\$DWGCODEPAGE\s*\r?\n\s*3\s*\r?\n", text):
        text = re.sub(r"(\$DWGCODEPAGE\s*\r?\n\s*3\s*\r?\n)[^\r\n]*",
                      lambda m: m.group(1) + codepage, text, count=1)
    else:
        text = re.sub(r"(\$ACADVER\s*\r?\n\s*1\s*\r?\nAC\d{4})",
                      lambda m: m.group(1) + f"{nl}  9{nl}$DWGCODEPAGE{nl}  3{nl}{codepage}", text, count=1)
    codecs.register_error("biruni_dxf", lambda e: (
        "".join(f"\\U+{ord(ch):04X}" for ch in e.object[e.start:e.end]), e.end))
    with open(path, "wb") as fh:
        fh.write(text.encode(encoding, "biruni_dxf"))


def export_layers_dxf(layers, path, crs=None, include_labels=True, symbology_scale=1000.0):
    """The layers as an AutoCAD 2000 DXF (Windows-1256, so Arabic layer names, attributes and labels keep their
    letters). Written beside the target first; only a whole drawing replaces the file that was there."""
    from qgis.core import QgsDxfExport, QgsMapSettings
    from qgis.PyQt.QtCore import QFile, QIODevice

    layers = [l for l in (layers or []) if isinstance(l, QgsVectorLayer) and l.isValid()]
    if not layers:
        raise core.DwgError("no layers")
    if all(row_count.is_empty(l) for l in layers):
        raise core.DwgError("empty layers")
    target_crs = crs if (crs is not None and crs.isValid()) else layers[0].crs()

    ex = QgsDxfExport()
    ms = QgsMapSettings()
    ms.setLayers(layers)
    ms.setDestinationCrs(target_crs)
    ext = layers_extent(layers, target_crs)
    if ext is not None:
        ms.setExtent(ext)
    ex.setMapSettings(ms)
    ex.setDestinationCrs(target_crs)
    ex.setSymbologyExport(Qgis.FeatureSymbologyExport.PerFeature if include_labels
                          else Qgis.FeatureSymbologyExport.NoSymbology)
    ex.setSymbologyScale(float(symbology_scale or 1000.0))
    ex.addLayers([QgsDxfExport.DxfLayer(l) for l in layers])

    with safe_write.safe_output(path, check=_whole_dxf) as out:
        f = QFile(out.tmp)
        if not f.open(QIODevice.OpenModeFlag.WriteOnly | QIODevice.OpenModeFlag.Truncate):
            raise OSError(path)
        try:
            res = ex.writeToFile(f, "cp1256")
        finally:
            f.close()
        if res != QgsDxfExport.ExportResult.Success:
            raise core.DwgError(f"failed: DXF export {res}")
        _fix_dxf_codepage(out.tmp, "ANSI_1256")
    return path


def _whole_dxf(path):
    """A drawing ends with EOF: one cut short (a full disk) never replaces a good file."""
    with open(path, "rb") as f:
        f.seek(max(0, os.path.getsize(path) - 64))
        if f.read().split()[-1:] != [b"EOF"]:
            raise OSError(tr("The DXF was not written completely. Nothing was changed."))


class _Cancel:
    """What the command-line runner asks (``isCanceled``) while the work is on its own thread."""

    def __init__(self):
        self.cancelled = False

    def isCanceled(self):  # noqa: N802
        return self.cancelled


def run_with_cancel(parent, text, work):
    """Run ``work(feedback)`` on a worker thread while a progress window with a Cancel button keeps the program
    responsive. Returns work's result; what it raised is raised here."""
    fb = _Cancel()
    box = {}

    def target():
        try:
            box["res"] = work(fb)
        except BaseException as e:  # noqa: BLE001 - handed to the caller's thread
            box["err"] = e

    th = threading.Thread(target=target, name="biruni-dwg-write", daemon=True)
    th.start()
    dlg = QProgressDialog(text, tr("Cancel"), 0, 0, parent)
    dlg.setWindowTitle(APP_NAME)
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(300)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)

    def _cancel():
        fb.cancelled = True
        dlg.setLabelText(tr("Cancelling…"))

    dlg.canceled.connect(_cancel)
    try:
        while th.is_alive():
            QApplication.processEvents()
            th.join(0.05)
    finally:
        dlg.close()
        dlg.deleteLater()
    if "err" in box:
        raise box["err"]
    return box.get("res")


def save_ui(plugin, out=None, dxf=None):
    """The layers selected in the Layers panel (or a DXF file, when none is) saved as an AutoCAD 2000 DWG."""
    if not core.available():
        _missing(plugin)
        return None
    mw = plugin.iface.mainWindow()
    layers = [] if dxf else _chosen(plugin)
    if not layers and dxf is None:
        dxf, _f = QFileDialog.getOpenFileName(mw, tr("Save as DWG: the DXF drawing"), _dir(), "DXF (*.dxf *.DXF)")
        if not dxf:
            return None
    if out is None:
        base = layers[0].name() if layers else os.path.splitext(os.path.basename(dxf))[0]
        out, _f = QFileDialog.getSaveFileName(mw, tr("Save as DWG"), os.path.join(_dir(), base + ".dwg"),
                                              "AutoCAD 2000 DWG (*.dwg)")
        if not out:
            return None
    if not out.lower().endswith(".dwg"):
        out += ".dwg"
    _remember(out)
    counts = [row_count.shown(l) for l in layers]
    many = sum(n for n in counts if n is not None)
    # LibreDWG's writer slows down with the size: 2,000 features take a second, 20,000 a minute
    if None in counts or many > 10000:
        text = tr("Writing a large layer as a DWG may take a few minutes.") if None in counts else \
            tr("Writing {n} features as a DWG takes a few minutes.").format(n=many)
        _bar(plugin, text, Qgis.MessageLevel.Info, 8)
        QApplication.processEvents()
    work_dir = None
    try:
        safe_write.refuse_loaded(out)     # before minutes of writing
        if layers:
            work_dir = tempfile.mkdtemp(prefix="biruni_dwg_")
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                dxf = export_layers_dxf(layers, os.path.join(work_dir, "layers.dxf"))
            finally:
                QApplication.restoreOverrideCursor()
        res = run_with_cancel(mw, tr("Writing the DWG drawing…"), lambda fb: core.to_dwg(dxf, out, fb))
    except (core.DwgError, OSError) as e:
        why = str(e)
        if why == "cancelled":
            _bar(plugin, tr("Writing the DWG was cancelled. The file that was there before is unchanged."),
                 Qgis.MessageLevel.Info, 8)
        elif why == "timeout":
            _bar(plugin, tr("LibreDWG did not finish in {m} minutes, so nothing was written. The file that was "
                            "there before is unchanged: save the drawing as DXF instead.").format(
                                m=core.WRITE_TIMEOUT // 60), Qgis.MessageLevel.Critical, 0)
        elif why.startswith("lost"):
            _bar(plugin, tr("LibreDWG could not write the whole drawing ({e} entities would be missing): save it as "
                            "DXF instead.").format(e=why[5:]), Qgis.MessageLevel.Critical, 0)
        else:
            _bar(plugin, tr("The DWG could not be written: {e}").format(e=why[:300]), Qgis.MessageLevel.Critical, 0)
        return None
    finally:
        if work_dir:
            shutil.rmtree(work_dir, ignore_errors=True)
    text = tr("Saved «{f}» as an AutoCAD 2000 drawing (opens in every AutoCAD since 2000).").format(
        f=os.path.basename(out))
    if res["escaped"]:
        text += " " + tr("{n} characters with no code page were written as \\U+ codes.").format(n=res["escaped"])
    _bar(plugin, text, seconds=12)
    return out


def save_dxf_ui(plugin, out=None, layers=None, crs=None, include_labels=True):
    """Save chosen vector layers as an AutoCAD DXF (Windows-1256, Arabic texts kept)."""
    from qgis.core import QgsProject

    if out is not None:
        chosen = layers if layers is not None else _chosen(plugin)
        if not chosen:
            _bar(plugin, tr("Select one or more vector layers to save as DXF."), Qgis.MessageLevel.Warning, 8)
            return None
        if not out.lower().endswith(".dxf"):
            out += ".dxf"
        _remember(out)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_layers_dxf(chosen, out, crs=crs, include_labels=include_labels)
        except (core.DwgError, OSError) as e:
            why = str(e)
            if why == "empty layers":
                _bar(plugin, tr("The selected layers have no features to save."), Qgis.MessageLevel.Warning, 8)
            else:
                _bar(plugin, tr("The DXF could not be written: {e}").format(e=why[:300]), Qgis.MessageLevel.Critical, 0)
            return None
        finally:
            QApplication.restoreOverrideCursor()
        _bar(plugin, tr("Saved «{f}» as DXF ({n} layer(s), Arabic text kept).").format(
            f=os.path.basename(out), n=len(chosen)), seconds=10)
        return out

    vec_layers = [l for l in QgsProject.instance().mapLayers().values() if isinstance(l, QgsVectorLayer)]
    if not vec_layers:
        _bar(plugin, tr("Add a vector layer to the map before saving as DXF."), Qgis.MessageLevel.Warning, 8)
        return None
    from .import_dialog import SaveDxfDialog

    dlg = SaveDxfDialog(plugin, selected=layers if layers is not None else _chosen(plugin))
    if run_dialog(dlg):
        return dlg.saved_path
    return None


def import_cad_ui(plugin, path=None):
    """Open the CAD to GIS dialog with CAD layer selection before import."""
    from .import_dialog import CadImportDialog

    dlg = CadImportDialog(plugin, path=path)
    dlg.exec()
    return dlg
