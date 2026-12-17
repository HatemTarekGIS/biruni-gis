"""Hold a save back without losing an edit.

The engine gives a plugin no way to say "do not save" (``beforeCommitChanges`` cannot refuse). The edits are taken
back one by one, as Undo does, so the save writes nothing, and are put back in the edit session one turn of the
event loop later. Used by the spatial rules and by the shapefile guard.
"""
from qgis.core import QgsFeature, QgsGeometry


def stash(lyr):
    """A copy of the edits waiting in the layer."""
    buf = lyr.editBuffer()
    added = [QgsFeature(f) for f in buf.addedFeatures().values()]
    geoms = {fid: QgsGeometry(g) for fid, g in buf.changedGeometries().items() if fid >= 0}
    attrs = {fid: dict(a) for fid, a in buf.changedAttributeValues().items() if fid >= 0}
    return added, geoms, attrs, list(buf.deletedFeatureIds())


def has_field_changes(lyr):
    buf = lyr.editBuffer()
    return bool(buf.addedAttributes() or buf.deletedAttributeIds() or
                (buf.renamedAttributes() if hasattr(buf, "renamedAttributes") else {}))


def set_aside(lyr, label):
    """Empty the edit session. The edits set aside, or None when they cannot be held back (fields were added or
    removed, or edits were made without Undo): then everything is as it was and the save will write them."""
    if has_field_changes(lyr):
        return None
    kept = stash(lyr)
    stack = lyr.undoStack()
    while stack.canUndo():
        stack.undo()
    if not lyr.editBuffer().isModified():
        return kept
    put_back(lyr, kept, label, partly=True)
    return None


def put_back(lyr, kept, label, partly=False):
    """The edits set aside, back in the layer's edit session. False when the layer cannot be edited any more."""
    added, geoms, attrs, deleted = kept
    try:
        if not lyr.isEditable() and not lyr.startEditing():
            return False
    except RuntimeError:
        return False
    if partly:     # what Undo could not take back is still in the buffer: only what it took back is put again
        buf = lyr.editBuffer()
        added = [f for f in added if f.id() not in buf.addedFeatures()]
        geoms = {k: v for k, v in geoms.items() if k not in buf.changedGeometries()}
        attrs = {k: v for k, v in attrs.items() if k not in buf.changedAttributeValues()}
        deleted = [d for d in deleted if d not in buf.deletedFeatureIds()]
    lyr.beginEditCommand(label)
    for fid, g in geoms.items():
        lyr.changeGeometry(fid, g)
    for fid, a in attrs.items():
        lyr.changeAttributeValues(fid, a)
    if added:
        lyr.addFeatures(added)
    if deleted:
        lyr.deleteFeatures(deleted)
    lyr.endEditCommand()
    return True
