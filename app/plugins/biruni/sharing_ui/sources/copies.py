"""Copies that are out (merge3, redesign R4) (lane B).

The office's records are small SQLite files in ".sent" beside the project or the GeoPackage. They are read here, read
only, so the list is right whether or not merge3 is in this version, or loaded."""
import json
import logging
import os
import sqlite3
import time

from qgis.core import QgsProject

from ...i18n import tr
from ...safe_files import sqlite_uri
from ..model import Item, StopResult
from .base import Source, loaded, unreadable
from .files import ledger_of, lines_of

_log = logging.getLogger("biruni.sharing")

FOLDER = ".sent"                 # merge3.ticket.FOLDER
COMMAND = "returns_record"       # R4's window "What came back"
MOST = 500


def mains():
    """The files a copy can have been made from: the project and the GeoPackages of its layers."""
    project = QgsProject.instance()
    out = {}
    if project.fileName():
        out[os.path.normcase(os.path.abspath(project.fileName()))] = project.fileName()
    for layer in project.mapLayers().values():
        source = str(layer.source()).split("|")[0]
        if source.lower().endswith(".gpkg"):
            out.setdefault(os.path.normcase(os.path.abspath(source)), source)
    return list(out.values())


def out_now():
    """The numbers of the copies kept beside the open project and its GeoPackages."""
    out = set()
    for box in {os.path.join(os.path.dirname(os.path.abspath(m)), FOLDER) for m in mains()}:
        try:
            out.update(n[:-7] for n in os.listdir(box) if n.endswith(".ticket"))
        except OSError:
            pass
    return out


def read_ticket(path):
    """(meta, number of features). sqlite3.Error: not a ticket or unreadable."""
    con = sqlite3.connect(sqlite_uri(path, mode="ro"), uri=True, timeout=0.2)
    try:
        meta = dict(con.execute("SELECT key, value FROM r4_ticket"))
        count = 0
        for (info,) in con.execute("SELECT info FROM r4_tables"):
            try:
                count += int(json.loads(info).get("count", 0))
            except (TypeError, ValueError, AttributeError):
                pass
        return meta, count
    finally:
        con.close()


def _command():
    commands = loaded("commands")
    return commands is not None and COMMAND in commands.CATALOG


class CopiesSource(Source):
    name = "copies"

    def items(self, plugin, ledger):
        whom = {}
        try:            # "for whom", when it was written in the sharing window and not in the copy's own question
            whom = {r["ticket"]: r["who"] for r in ledger_of(ledger).lines() if r.get("ticket") and r["who"]}
        except Exception:  # noqa: BLE001 - the rows are shown without the names
            _log.exception("sharing: the list of what was shared could not be read")
        boxes = {}
        for main in mains():
            boxes.setdefault(os.path.join(os.path.dirname(os.path.abspath(main)), FOLDER), {})[
                os.path.basename(main).lower()] = main
        out, broken = [], False
        more = (("returns", tr("Open “What came back”")),) if _command() else ()
        for box, names in boxes.items():
            if not os.path.isdir(box):
                continue
            for name in sorted(os.listdir(box))[:MOST]:
                if not name.endswith(".ticket"):
                    continue
                try:
                    meta, count = read_ticket(os.path.join(box, name))
                    made_from = os.path.basename(str(meta.get("main", "")))
                    main = names.get(made_from.lower())
                    renamed = ""
                    if main is None:
                        # a file of that name beside it: another project's copy. No such file: it was renamed or
                        # moved away, and the copy is still out
                        if not made_from or os.path.exists(os.path.join(os.path.dirname(box), made_from)):
                            continue
                        renamed = tr("Made from {name}, which is not in this folder now.").format(
                            name="\u2068" + made_from + "\u2069")
                    made = float(meta.get("made_at") or 0)
                except (sqlite3.Error, OSError, ValueError):
                    broken = True
                    continue
                state = "back" if meta.get("state") == "back" else "out"
                out.append(Item(
                    key=f"copies:{name[:-7]}", source=self.name, kind="copy",
                    title=str(meta.get("copy") or "") or tr("Copy to edit"), who=str(meta.get("to") or "") or whom.get(name[:-7], ""),
                    since=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(made)) if made else "",
                    project=QgsProject.instance().fileName(), who_can="file", reach=state, more=more,
                    detail=lines_of(tr("Features sent: {n}").format(n=count), renamed,
                                    tr("The copy came back.") if state == "back" else
                                    tr("A file that has left cannot be taken back."))))
        if broken:
            out.append(unreadable(self))
        return out

    def check(self, plugin, item):
        tid = item.key.split(":", 1)[1]
        for main in mains():
            path = os.path.join(os.path.dirname(os.path.abspath(main)), FOLDER, tid + ".ticket")
            if os.path.isfile(path):
                try:
                    return "back" if read_ticket(path)[0].get("state") == "back" else "out"
                except (sqlite3.Error, OSError):
                    return "unknown"
        return "unknown"

    def stop(self, plugin, item, parent=None, action=""):
        if action == "returns" and _command():
            self.show(plugin, item)
        return StopResult(False, self.check(plugin, item), tr("A file that has left cannot be taken back."))

    def show(self, plugin, item):
        if _command():
            from .. import run_command

            run_command(plugin, COMMAND)


SOURCE = CopiesSource
