"""Explicit user actions for the File menu."""
from qgis.core import QgsProject
from qgis.PyQt.QtWidgets import QApplication, QMessageBox

from ...i18n import tr
from ...version import APP_NAME


def save_all(plugin):
    from ...edit_guard import save_all as commit, unsaved_edit_layers

    layers = unsaved_edit_layers()
    if layers:
        names = ", ".join(layer.name() for layer in layers)
        question = tr("Save edits to these layers?") + "\n" + names
        if QMessageBox.question(plugin.iface.mainWindow(), APP_NAME, question) != QMessageBox.StandardButton.Yes:
            return
        _, failures = commit(layers)
        if failures:
            QMessageBox.warning(plugin.iface.mainWindow(), APP_NAME,
                                "\n".join(f"{name}: {why}" for name, why in failures))
            return
    plugin.project.save()


def copy_path(plugin):
    path = QgsProject.instance().fileName()
    if path and not QgsProject.instance().projectStorage():
        QApplication.clipboard().setText(path)


def commands(command):
    return (command("save_all", "Save all", "device-floppy", run=save_all),
            command("copy_project_path", "Copy project path", "copy", run=copy_path))
