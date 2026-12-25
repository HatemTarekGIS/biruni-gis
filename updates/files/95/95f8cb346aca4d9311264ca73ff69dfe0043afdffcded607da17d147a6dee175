"""Office safety check: the context the checks read, the alert at start-up, and the entry points of the windows.

The windows themselves (the check, the owners, someone who left) live in project_ui.health_ui."""
import os
import time

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtWidgets import QApplication, QPushButton

from ..i18n import tr
from . import checks
from ..safe_text import bar_text


def make_ctx(now=None):
    """Build a `checks.Ctx` reading live QgsSettings and Biruni paths."""
    from ..field_photos import folders

    s = QgsSettings()
    cert_folder = os.path.join(QgsApplication.qgisSettingsDirPath(), "biruni")
    photos_folder = folders.folder_for()
    return checks.Ctx(
        get_setting=s.value,
        cert_folder=cert_folder,
        photos_folder=photos_folder,
        now=float(time.time() if now is None else now),
        photos_known=bool(folders.chosen_folder()),
        other_folders=folders.used_folders,
    )


def open_health_dialog(plugin):
    """Open or raise the System Health window (it does not block)."""
    from ..project_ui.health_ui import open_health_dialog as open_it

    return open_it(plugin)


def __getattr__(name):
    """The windows live in project_ui; their old names stay importable from here."""
    if name in ("HealthDialog", "owners_dialog", "someone_left_dialog", "prompt_service_owner"):
        from ..project_ui import health_ui

        return getattr(health_ui, name)
    raise AttributeError(name)


class _OpenButton(QPushButton):
    """The button of the start-up alert: it opens the check."""

    def __init__(self, plugin):
        super().__init__(tr("Open the office safety check"))
        self._plugin = plugin
        self.clicked.connect(self._open)

    def _open(self, _checked=False):
        open_health_dialog(self._plugin)


ALERT_SETTING = "biruni/health/last-alert"


def check_on_startup(plugin, ctx=None, today=None):
    """Run the checks once after startup; if the worst is `bad`, push a messageBar alert at most once a day. Without
    ``ctx`` the folders are read in a thread: a photo folder may be on a computer that is off."""
    def look(c):
        return checks.run(c) if checks.office_in_use(c) else []

    try:
        if ctx is not None:
            return _alert(plugin, look(ctx), ctx.now, today)
        from .. import background

        ctx = make_ctx()
        background.run(lambda: look(ctx), lambda rows, _error: _alert(plugin, rows or [], ctx.now, today))
    except Exception:  # noqa: BLE001 - startup health check never throws
        pass
    return False


def _alert(plugin, rows, now, today=None):
    try:
        if checks.worst(rows) != "bad":
            return False
        s = QgsSettings()
        day = str(today or time.strftime("%Y-%m-%d", time.localtime(now)))
        if str(s.value(ALERT_SETTING, "") or "") == day:
            return False
        s.setValue(ALERT_SETTING, day)
        iface = getattr(plugin, "iface", None)
        bar = iface.messageBar() if iface is not None and hasattr(iface, "messageBar") else None
        if bar is None:
            return False
        from qgis.core import Qgis
        from ..version import APP_NAME

        bad_rows = [r for r in rows if r.get("level") == "bad"]
        first_txt = bad_rows[0]["text"] if bad_rows else tr("One or more office safety checks need attention.")
        msg = tr("Office safety check: {text}").format(text=first_txt)
        if QApplication.isRightToLeft():
            msg += "\u200f"     # the bar is laid out left to right: without it the full stop jumps to the front
        item = bar.createMessage(APP_NAME, bar_text(msg))
        item.layout().addWidget(_OpenButton(plugin))
        bar.pushWidget(item, Qgis.MessageLevel.Warning, 0)
        return True
    except Exception:  # noqa: BLE001 - startup health check never throws
        return False
