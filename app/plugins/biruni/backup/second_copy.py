"""Review 12-24, R2-5: until a second copy exists, phones keep every photo and one disk failure can lose the office's
copy. Asked once, when there is first something to protect; "later" is fine, and System Health keeps saying it."""
from ..i18n import tr
from . import SETTINGS, engine

ASKED = SETTINGS + "second-copy-asked"


def needed(ctx):
    from ..health import checks

    get = lambda k, d=None: ctx.setting(k, d)   # noqa: E731
    cfg = engine.config(get)
    if engine.as_bool(ctx.setting(ASKED, False)) or str(ctx.setting(engine.MIRROR_SETTING, "") or "").strip():
        return False
    if cfg["enabled"] and cfg["repo"]:
        return False
    return checks.has_key(ctx.cert_folder) or checks.office_in_use(ctx)


def ask(parent, set_value, choose):
    """The question, not modal. ``set_value(key, value)`` stores that it was asked; ``choose()`` picks the folder."""
    from qgis.PyQt.QtWidgets import QMessageBox

    box = QMessageBox(QMessageBox.Icon.Warning, tr("Second copy"), tr(
        "The field photos on this computer have no second copy. If this disk fails they can be lost, and the phones "
        "keep every original until a second copy exists. Choose a folder on another disk or drive now, or do it later "
        "from System Health."), QMessageBox.StandardButton.NoButton, parent)
    pick = box.addButton(tr("Choose a folder…"), QMessageBox.ButtonRole.AcceptRole)
    later = box.addButton(tr("Later"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(pick)
    box.setEscapeButton(later)

    def answered(*_):
        set_value(ASKED, True)
        if box.clickedButton() is pick:
            choose()

    box.finished.connect(answered)
    box.open()
    return box


class Asker:
    """Looks now and then (the scheduler's timer) and asks at most once."""

    def __init__(self, plugin):
        self.plugin = plugin
        self.box = None

    def look(self):
        try:
            self._look()
        except Exception:  # noqa: BLE001 - a question must never break the timer; Health still says it
            pass

    def _look(self):
        iface = getattr(self.plugin, "iface", None)
        if self.box is not None or iface is None:
            return
        import os

        from qgis.core import QgsApplication, QgsSettings

        from ..field_photos.folders import folder_for, used_folders
        from ..health import Ctx

        s = QgsSettings()
        if engine.as_bool(s.value(ASKED, False)):
            return
        cert = os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni")
        ctx = Ctx(get_setting=lambda k, d=None: s.value(k, d), cert_folder=cert, photos_folder=folder_for(),
                  photos_known=bool(s.value(engine.PHOTOS_SETTING, "")), other_folders=used_folders)
        if not needed(ctx):
            return

        def choose():
            from ..field_photos import dock as fp_dock

            fp_dock.open_dock(self.plugin)._pick_mirror_folder()

        self.box = ask(iface.mainWindow(), s.setValue, choose)
