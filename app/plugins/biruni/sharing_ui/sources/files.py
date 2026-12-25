"""Files that left (lane B): the lines of the R5 ledger. A file cannot be taken back, so the only button forgets the line.

No path is looked at while listing (a folder on a network drive that does not answer would freeze the window)."""
import hashlib
import logging
import os
import re
import threading

from qgis.core import QgsProject
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtGui import QDesktopServices

from ...i18n import tr
from ..model import Item, StopResult
from .base import Source, unreadable

_log = logging.getLogger("biruni.sharing")


def _is_folder(path, wait=1.0):
    """os.path.isdir that never holds the window: a network place that does not answer counts as no folder."""
    got = []
    t = threading.Thread(target=lambda: got.append(os.path.isdir(path)), daemon=True)
    t.start()
    t.join(wait)
    return bool(got and got[0])


def project_id(path):
    """One spelling of a project's path, to compare two."""
    return os.path.normcase(os.path.abspath(path)) if path else ""


def current_project():
    return project_id(QgsProject.instance().fileName())


def here(path):
    """Of the open project, or of no project."""
    return not path or project_id(path) == current_project()


def short_id(text):
    return hashlib.sha1(str(text).encode("utf-8", "replace")).hexdigest()[:16]


def project_name(path):
    return os.path.splitext(re.split(r"[\\/]", path)[-1])[0] if path else ""


def project_line(path):
    """"" for the open project; else the name of the other one, held left to right."""
    return "" if here(path) else tr("Project: {name}").format(name="\u2068" + project_name(path) + "\u2069")


def lines_of(*parts):
    return "\n".join(p for p in parts if p)


def kind_label(kind):
    return {
        "web_map": tr("Web map file"), "site": tr("Website folder"), "kmz": tr("Google Earth file (KMZ)"),
        "qfield": tr("Package for QField"), "review_page": tr("Review page"), "sales_page": tr("Sales page"),
        "map_service": tr("Map service folder"), "pubmap_file": tr("Locked map file"),
        "pubdash_file": tr("Locked dashboard file"), "package_zip": tr("Project ZIP file"),
        "portal": tr("Signed portal folder"), "zip": tr("Project ZIP file"), "copy": tr("Copy to edit"),
    }.get(kind) or tr("File")


def ledger_of(ledger):
    if ledger is None:
        from ..ledger import Ledger

        ledger = Ledger()
    return ledger


class FilesSource(Source):
    name = "files"

    def items(self, plugin, ledger):
        ledger = ledger_of(ledger)
        rows = ledger.lines()
        from .copies import out_now

        listed = out_now() if any(r.get("ticket") for r in rows) else ()      # those rows say more: "copies" has them
        out = [self._item(r) for r in reversed(rows)                 # a line with a ref belongs to its own store
               if not r["ref"] and r.get("ticket") not in listed]
        if ledger.warning:
            out.append(unreadable(self))
        return out

    def _item(self, row):
        kind = row["kind"]
        title = row["title"] or re.split(r"[\\/]", row["path"].rstrip("\\/"))[-1] or kind_label(kind)
        more = (("portal", tr("Open the portal window")),) if kind == "portal" else ()
        return Item(key=f"files:{row['id']}", source=self.name, kind=kind, title=title, who=row["who"],
                    since=row["since"], project=row["project"], who_can=row["who_can"] or "file",
                    reach="back" if row["state"] == "back" else "out", stop="forget",
                    detail=lines_of(kind_label(kind), tr("A file that has left cannot be taken back."),
                                    project_line(row["project"])),
                    here=here(row["project"]), more=more)

    def _row(self, item, ledger=None):
        rid = item.key.split(":", 1)[1]
        return next((r for r in ledger_of(ledger).lines() if r["id"] == rid), None)

    def check(self, plugin, item):
        row = self._row(item)
        return "back" if row is not None and row["state"] == "back" else "out"

    def stop(self, plugin, item, parent=None, action=""):
        if action == "portal":
            from .. import run_command

            run_command(plugin, "portal")
            return StopResult(True, self.check(plugin, item), "")
        try:
            ledger_of(None).forget(item.key.split(":", 1)[1])
        except Exception:  # noqa: BLE001
            _log.exception("sharing: a line was not forgotten")
        if self._row(item) is not None:
            return StopResult(False, self.check(plugin, item), tr("The line could not be removed."))
        return StopResult(True, "out", tr("The line is removed from this list. The file itself stays with whoever has it."))

    def show(self, plugin, item):
        row = self._row(item)
        if row is None or not row["path"]:
            return
        path = row["path"]
        QDesktopServices.openUrl(QUrl.fromLocalFile(path if _is_folder(path) else os.path.dirname(path)))


SOURCE = FilesSource
