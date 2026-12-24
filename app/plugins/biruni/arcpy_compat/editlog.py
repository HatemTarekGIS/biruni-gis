"""What arcpy.da.Editor needs to discard edits: each dataset is copied just before its first write inside a session.

A file (shapefile, dbf, GeoJSON ...) is copied with its side files; one table of a geodatabase or a GeoPackage is
kept feature by feature, so that nothing else in the same database is put back."""
import os
import shutil
import tempfile

from osgeo import ogr

from ..i18n import tr
from . import _base
from . import data as D

EDITORS = []  # the open sessions, each with .levels: one {dataset: Snapshot} for the session and one per operation


class Snapshot:
    def __init__(self, src):
        self.ref = src.ref
        self.layer = src.layer
        D.flush_live()
        self.held = D._HeldRows(self.ref).held  # selections, by row number as it is now
        self.files = self.rows = None
        if self.ref.kind == "file":
            self.folder = tempfile.mkdtemp(prefix="edit_", dir=_base._temp_root())
            self.files = []
            for path in _files_of(self.ref.container):
                shutil.copyfile(path, os.path.join(self.folder, os.path.basename(path)))
                self.files.append(path)
        else:
            ds, lyr = D.open_layer(self.ref)
            lyr.ResetReading()
            self.rows = {f.GetFID(): f.Clone() for f in lyr}

    def restore(self):
        try:
            if self.files is not None:
                self._restore_files()
            else:
                self._restore_rows()
        except (OSError, RuntimeError) as e:
            _base.fail(999999, tr("The edits to {name} could not be discarded: {error}").format(
                name=self.ref.path, error=e))
        for layer, only, selection in self.held:
            if isinstance(layer, D.MapFeatureLayer):
                layer.after_write()
            elif only is not None:
                layer.only = only
            if selection is not None:
                layer.selection = selection
        if self.layer is not None:
            self.layer.after_write()

    def _restore_files(self):
        for path in _files_of(self.ref.container):
            if path not in self.files:
                os.remove(path)
        for path in self.files:  # written over in place: the map may hold the file open
            shutil.copyfile(os.path.join(self.folder, os.path.basename(path)), path)

    def _restore_rows(self):
        ds, lyr = D.open_layer(self.ref, True)
        lyr.ResetReading()
        now = {f.GetFID(): f.Clone() for f in lyr}
        transaction = self.ref.kind == "gpkg" and ds.StartTransaction() == 0
        for fid in now.keys() - self.rows.keys():
            _done(lyr.DeleteFeature(fid))
        for fid, old in self.rows.items():
            current = now.get(fid)
            if current is not None and current.Equal(old):
                continue
            f = ogr.Feature(lyr.GetLayerDefn())
            f.SetFrom(old)
            f.SetFID(fid)
            _done(lyr.CreateFeature(f) if current is None else lyr.SetFeature(f))
        if transaction:
            _done(ds.CommitTransaction())
        lyr.SyncToDisk()


def _done(code):
    if code != 0:
        raise RuntimeError(f"GDAL error {code}")


def _files_of(path):
    """A dataset's file and, for a shapefile or its table, the side files that exist."""
    base, ext = os.path.splitext(path)
    if ext.lower() not in (".shp", ".dbf"):
        return [path] if os.path.isfile(path) else []
    found = {os.path.normcase(base + side): base + side for side in D.SHP_SIDECARS}
    return [p for p in found.values() if os.path.isfile(p)]


def _key(ref):
    return os.path.normcase(D._address(ref))


def remember(src, levels=None):
    """Called before every write: copy the dataset for each session level that has not got it yet."""
    if levels is None:
        levels = [level for editor in EDITORS for level in editor.levels]
    key = _key(src.ref)
    missing = [level for level in levels if key not in level]
    if missing:
        snapshot = Snapshot(src)
        for level in missing:
            level[key] = snapshot


def restore(level):
    """Put back every dataset of one level. Cursors on them are closed first."""
    for cursor in list(D._LIVE):
        src = getattr(cursor, "_src", None)
        if src is not None and _key(src.ref) in level:
            cursor._close(commit=False)
    for snapshot in level.values():
        snapshot.restore()
