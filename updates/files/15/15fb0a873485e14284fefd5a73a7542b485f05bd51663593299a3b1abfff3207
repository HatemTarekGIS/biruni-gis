"""The page «الإنترنت والخصوصية», id "net" (lane C). The proxy and code in received projects are shown, never set:
the proxy carries credentials and is applied by the engine's own page."""
from qgis.core import QgsNetworkAccessManager, QgsSettings
from qgis.PyQt.QtCore import QSettings, QUrl
from qgis.PyQt.QtGui import QDesktopServices

from .. import scrub
from ..i18n import tr
from . import model, page_common as common, store

PAGE = "net"
UPDATES_KEY = "biruni/check-updates"            # support.CHECK_KEY
TIMEOUT_KEY = "network/network-timeout"
PRIVACY_URL = "https://biruni-gis.com/privacy.html"


def _auto():
    from ..support import Support

    return Support.auto_enabled()


def _set_auto(on):
    common.plugin().support.set_auto(on)


def _default_auto():
    """The installer's choice (the engine's global settings file), else on."""
    path = QgsSettings.globalSettingsPath()
    if path:
        value = QSettings(path, QSettings.Format.IniFormat).value(UPDATES_KEY)
        if value is not None:
            return str(value).lower() not in ("false", "0")
    return True


def _timeout():
    return max(1, round(QgsNetworkAccessManager.timeout() / 1000))


def _set_timeout(seconds):
    QgsNetworkAccessManager.setTimeout(seconds * 1000)


def proxy_text():
    """One sentence about the proxy: on or off and the host, never a user name or a password."""
    s = QgsSettings()
    if str(s.value("proxy/proxy-enabled", False)).lower() not in ("true", "1"):
        return tr("Proxy: not set in Biruni.")
    host = str(s.value("proxy/proxy-host", "") or "").split("//")[-1].split("/")[0].split("@")[-1][:80]
    if not host:
        return tr("Proxy: on, as Windows is set.")
    return tr("Proxy: on, through {host}.").format(host="\u2066" + host + "\u2069")


def code_text():
    from .. import project_doctor

    value = project_doctor.trust_setting()
    if value == "Never":
        return tr("Code inside received projects does not run.")
    if value == "Ask":
        return tr("Code inside received projects runs only after you agree.")
    return tr("Code inside received projects runs without asking.")


def _open_page(page):
    def run(_plugin, parent):
        from . import engine_options

        engine_options(parent, page)
    return run


def _privacy(_plugin, _parent):
    QDesktopServices.openUrl(QUrl(PRIVACY_URL))


def _notes(_project):
    code = code_text()
    return [
        model.Note("info", proxy_text(), tr("Proxy settings"), _open_page("mOptionsPageNetwork")),
        model.Note("warning" if code.endswith(tr("Code inside received projects runs without asking.")) else "info",
                   code, tr("Project trust"), _open_page("mOptionsPageGeneral")),
        model.Note("info", tr("Biruni connects only for what you ask for and to check for a new version."),
                   tr("What Biruni sends"), _privacy),
    ]


_NET = tr("Connections")
_PRIVACY = tr("What leaves this computer")

PAGES = (model.Page(PAGE, tr("Internet and privacy"), "world", rows=(
    model.Row("net.updates", PAGE, _NET, model.PC, model.BOOL, tr("Look for updates automatically"),
              tr("Biruni asks its website for a new version."), words=tr("update; version; internet"),
              store=store.own(_auto, _set_auto, _default_auto, key=UPDATES_KEY),
              available=lambda: getattr(common.plugin(), "support", None) is not None),
    model.Row("net.timeout", PAGE, _NET, model.PC, model.INT, tr("How long to wait for a server"),
              tr("Raise it for a slow connection."), words=tr("timeout; network; slow"),
              low=1, high=86400, unit=tr("seconds"),
              store=store.own(_timeout, _set_timeout, 60, key=TIMEOUT_KEY), portable=True),
    model.Row("net.fonts", PAGE, _NET, model.PC, model.BOOL, tr("Download missing fonts from the internet"),
              tr("Used when a project or a style names a font that is not installed."), words=tr("font; download"),
              store=store.tree("fonts", "downloadMissingFonts"), portable=True, effect=model.NEXT_USE),
    model.Row("net.scrub", PAGE, _PRIVACY, model.PC, model.BOOL, tr("Remove hidden details before sending"),
              tr("Exported files are cleaned of authors, paths and earlier contents."),
              words=tr("privacy; metadata; clean"),
              store=store.own(scrub.enabled, scrub.set_enabled, True, key=scrub.SETTING), portable=True),
), notes=_notes, engine=(
    (tr("Network and proxy"), model.OPTIONS_WINDOW, "mOptionsPageNetwork"),
    (tr("Passwords and certificates"), model.OPTIONS_WINDOW, "mOptionsPageAuth"),
    (tr("Project trust"), model.OPTIONS_WINDOW, "mOptionsPageGeneral"),
)),)
