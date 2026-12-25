"""From the program's buttons to the engine: the Diwan copy, the QField return, "What came back" and its undo.

Each function here runs on the window thread unless its docstring says a job. Qt and the roads are imported inside,
so that importing merge3 stays light. The previous way of each road is the caller's ``old``."""
import logging
import os
import shutil
import tempfile

from . import Cancelled, Refused, planning_failed

_log = logging.getLogger("biruni.merge3")


def _spool():
    return tempfile.mkdtemp(prefix="biruni_merge_")


def _owned(plan, folder):
    """``folder`` (the plan's working files) goes when the plan is closed."""
    close = plan.close

    def both():
        close()
        shutil.rmtree(folder, ignore_errors=True)

    plan.close = both
    return plan


def _as_refused(error):
    """A writer's or a reader's own "no" (Stale, DiwanError): its sentence alone, translated by the window."""
    return Refused(error.text, **error.values)


def _ticket_facts(plans):
    """When the copy was made, for whom, and how many features were sent: from the office's own tickets."""
    out, sent = {}, 0
    for _name, _layer, plan in plans:
        made = getattr(plan, "ticket", None)
        if made is None:
            continue
        out.setdefault("made", made.meta.get("made"))
        out.setdefault("to", made.meta.get("to"))
        sent += sum(info.get("count", 0) for n, _k, info in made.tables if n == getattr(plan, "table_n", None))
    if sent:
        out["sent"] = sent
    return out


# ---- Diwan ------------------------------------------------------------------------------------------------------------
def diwan_writer(path, table, who):
    """``apply(plans, feedback)`` of a Diwan file, for a job."""
    def write(plans, feedback):
        from ..diwan.store import DiwanError
        from .apply import Stale
        from .roads import diwan_road

        try:
            return diwan_road.apply_return(path, table, plans[0][2], who, feedback)
        except (Stale, DiwanError) as e:
            raise _as_refused(e) from None

    return write


def diwan_return(plugin, path, table, copy_path, layer_id, name, who, old, applied, unsaved):
    """Open the merge window on a returned Diwan copy. ``old()``: the previous way, run when comparing fails;
    ``applied(result)``: after a write; ``unsaved()``: the sentence that stops a write, or "". -> the window."""
    from ..i18n import tr
    from . import record, ui

    def build(feedback):
        from ..diwan.store import DiwanError
        from .roads import diwan_road

        folder = _spool()
        try:
            plan = diwan_road.plan_return(path, table, copy_path, folder, feedback)
        except DiwanError as e:
            shutil.rmtree(folder, ignore_errors=True)
            raise _as_refused(e) from None
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return [(name, layer_id, _owned(plan, folder))]

    def failed(error):
        _log.error("merge3: comparing %s failed: %s", copy_path, error)
        planning_failed("diwan")
        old()

    writer = diwan_writer(path, table, who)
    window = None

    def undo(result):
        undo_run(plugin, path, result.run_id, writer, background=True, applied=applied)

    def questions(_result):
        ui.record.open_record(plugin, path, writer, record,
                              {"name": name, "background": True, "applied": applied})

    facts = {"background": True, "after_build": _ticket_facts, "ready": unsaved, "on_error": failed,
             "undo": undo, "questions": questions}
    window = ui.open_window(plugin, tr("Bring back an edited copy"), build, writer, facts)
    window.applied.connect(applied)
    return window


def undo_run(plugin, target, run_id, writer, background, applied=None, name=""):
    """Open the merge window on the undo of one run of the record. -> the window."""
    from ..i18n import tr
    from . import record, ui

    def build(_feedback):
        folder = _spool()
        try:
            plan = record.undo_plan(target, run_id, folder)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return [(name, None, _owned(plan, folder))]

    window = ui.open_window(plugin, tr("Undo"), build, writer, {"background": background})
    if applied is not None:
        window.applied.connect(applied)
    return window


# ---- QField -----------------------------------------------------------------------------------------------------------
def qfield_writer(plugin, project, parent=None):
    """``apply(plans, feedback)`` into the layers' edit sessions, behind a modal progress. Window thread. A failure
    or Cancel undoes the layers already written, so nothing of the return is left."""
    def write(plans, feedback):
        from qgis.PyQt.QtCore import Qt
        from qgis.PyQt.QtWidgets import QProgressDialog

        from ..diwan.live import who
        from ..i18n import tr
        from . import apply
        from .roads import qfield_road

        pairs = [(layer_id, plan) for _name, layer_id, plan in _with_layers(plans)]
        before = {}
        for layer_id, _plan in pairs:
            layer = project.mapLayer(layer_id)
            if layer is not None:
                before[layer_id] = (layer.isEditable(), layer.undoStack().index() if layer.isEditable() else 0)
        waiting = set(apply._Pending.held)
        progress = QProgressDialog(tr("Writing the changes…"), tr("Cancel"), 0, 100,
                                   parent or plugin.iface.mainWindow())
        progress.setWindowModality(Qt.WindowModality.ApplicationModal)
        progress.setMinimumDuration(400)
        progress.canceled.connect(feedback.cancel)
        feedback.progressChanged.connect(lambda v: progress.setValue(int(v)))
        try:
            return qfield_road.apply_return(project, pairs, feedback, who=who())
        except BaseException as e:
            _undo_layers(project, before)
            for pending in set(apply._Pending.held) - waiting:
                pending._drop()
            if isinstance(e, apply.Stale):
                raise _as_refused(e) from None
            raise
        finally:
            progress.close()
            progress.deleteLater()

    return write


def _with_layers(plans):
    """An undo plan carries its layer in ``plan.table``."""
    return [(name, layer_id or getattr(plan, "table", None), plan) for name, layer_id, plan in plans]


def _undo_layers(project, before):
    for layer_id, (was_editing, index) in before.items():
        layer = project.mapLayer(layer_id)
        if layer is None or not layer.isEditable():
            continue
        if was_editing:
            layer.undoStack().setIndex(index)
        else:
            layer.rollBack()


def qfield_return(plugin, project, returned, applied):
    """Compare a returned field copy and open the merge window. Window thread. Raises Refused; any other error is
    the caller's ``merge3.run`` to answer with the previous way. ``applied(totals)``: after a write. -> the window."""
    from qgis.core import QgsProject
    from qgis.PyQt.QtCore import Qt
    from qgis.PyQt.QtWidgets import QApplication

    from ..i18n import tr
    from ..share import qfield
    from . import ui
    from .roads import qfield_road
    from .ui import words

    project = project or QgsProject.instance()
    folder = _spool()
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        plans = qfield_road.plan_return(project, returned, folder)
        try:
            digest = qfield.copy_digest(project, plans[0][1].copy_path, plans.folder) if plans else ""
        except Exception:  # noqa: BLE001 - only the "already applied" note is lost
            _log.warning("merge3: no digest of the field copy", exc_info=True)
            digest = ""
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    finally:
        QApplication.restoreOverrideCursor()

    def closed():                    # the window has closed the plans: what was unpacked and the working files go
        if plans.temp:
            shutil.rmtree(plans.temp, ignore_errors=True)
            plans.temp = ""
        shutil.rmtree(folder, ignore_errors=True)

    listed = []
    for layer_id, plan in plans:
        layer = project.mapLayer(layer_id)
        listed.append((layer.name() if layer is not None else layer_id, layer_id, plan))
    lines = [tr("The layer {layer} is not in the project any more: its changes are left out.").format(
        layer=words.name(n)) for n in plans.missing]
    before = project.readEntry("Biruni", f"/field-applied/{digest}", "")[0] if digest else ""
    if before:
        lines.append(tr("These changes were already applied on {t}.").format(t=words.when(before)))
    writer = qfield_writer(plugin, project)

    def write(shown, feedback):
        totals = writer(shown, feedback)
        if digest:     # what the previous way looks for, so that switching back cannot add the same features again
            project.writeEntry("Biruni", f"/field-applied/{digest}", _now())
        return totals

    def done(totals):
        if totals.get("left"):
            _log.warning("merge3: files left in the field copy: %s", totals["left"])
        applied(totals)

    def questions(_result):
        open_returns(plugin)

    facts = {"line": "\n".join(lines), "after_build": _ticket_facts, "closed": closed, "questions": questions,
             "kept": tr("The layers are in edit mode: review the changes, then Save Edits - or Undo to go back.")}
    if not listed:
        closed()
        raise Refused("None of the layers of this field copy is in the project. Nothing was changed.")
    window = ui.open_window(plugin, tr("Bring back from the field"), listed, write, facts)
    window.applied.connect(done)
    return window


def _now():
    from .apply import today

    return today()


# ---- What came back -----------------------------------------------------------------------------------------------
def record_target(plugin):
    """(target, road, name) of "What came back": the active layer's Diwan file, else the open project."""
    from qgis.core import QgsProject, QgsVectorLayer

    from ..diwan import live

    layer = plugin.iface.activeLayer()
    if isinstance(layer, QgsVectorLayer):
        found = live.diwan_of(layer)
        if found is not None:
            return found[0], "diwan", layer.name()
    path = QgsProject.instance().fileName()
    return path, "qfield", os.path.splitext(os.path.basename(path))[0]


def open_returns(plugin):
    """The window "What came back". -> it, or None when there is nothing it can look at."""
    from qgis.core import QgsProject

    from ..diwan import live
    from ..i18n import tr
    from . import record, ui

    target, road, name = record_target(plugin)
    if not target:
        plugin.iface.messageBar().pushInfo("Biruni", tr("Save the project first."))
        return None
    if road == "diwan":
        def writer(plans, feedback):
            table = plans[0][2].table
            return diwan_writer(target, table, live.who())(plans, feedback)

        def applied(_result):
            for layer in list(QgsProject.instance().mapLayers().values()):
                if live.source_of(layer)[0] == target:
                    layer.reload()
                    layer.triggerRepaint()
    else:
        writer, applied = qfield_writer(plugin, QgsProject.instance()), None
    facts = {"name": name, "background": road == "diwan"}
    window = ui.record.open_record(plugin, target, writer, record, facts)
    window.facts["applied"] = applied
    return window
