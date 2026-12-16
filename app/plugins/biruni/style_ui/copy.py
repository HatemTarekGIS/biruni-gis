"""Copy the symbology and labels of one layer to another layer of the same geometry kind."""
from qgis.core import QgsProject, QgsRenderContext, QgsVectorLayer

from ..i18n import tr
from . import apply, undo


def targets(lid):
    """[(layer id, name)] of the other layers that take the style: the same kind of geometry, in project order."""
    src = QgsProject.instance().mapLayer(lid)
    if src is None:
        return []
    kind = apply.kind_of(src)
    if kind in ("other",):
        return []
    out = []
    for layer in QgsProject.instance().mapLayers().values():
        if layer.id() != lid and apply.kind_of(layer) == kind and layer.isValid():
            out.append((layer.id(), layer.name()))
    return out


def missing_fields(src, dst):
    """The fields the style of ``src`` uses that ``dst`` does not have."""
    if not isinstance(src, QgsVectorLayer) or not isinstance(dst, QgsVectorLayer):
        return []
    names = set()
    r = src.renderer()
    if r is not None:
        names |= {n for n in r.usedAttributes(QgsRenderContext()) if n}
    lab = src.labeling()
    if lab is not None and src.labelsEnabled():
        try:
            names |= {s.fieldName for s in [lab.settings()] if not s.isExpression and s.fieldName}
        except (AttributeError, RuntimeError):
            pass
    have = {f.name() for f in dst.fields()}
    return sorted(n for n in names if n not in have and not n.startswith("$"))


def copy_style(src_lid, dst_lid, store):
    """Copy, with an undo step on the target first. -> (ok, message in the user's language)."""
    project = QgsProject.instance()
    src, dst = project.mapLayer(src_lid), project.mapLayer(dst_lid)
    if src is None or dst is None:
        return False, tr("The layer is no longer in the map")
    lacking = missing_fields(src, dst)
    if lacking:
        return False, tr("The other layer has no field {field}").format(field=lacking[0])
    xml = undo.export(src, undo.COPY_CATEGORIES)
    if xml is None:
        return False, tr("This style cannot be copied")
    store.push(dst)
    ok, message = undo.load(dst, xml, undo.COPY_CATEGORIES)
    if not ok:
        store.pop(dst_lid)
        return False, message or tr("This style cannot be copied")
    dst.triggerRepaint()
    dst.emitStyleChanged()
    return True, ""
