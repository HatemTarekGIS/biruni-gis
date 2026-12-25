"""The jobs home and the job detail page of the field jobs window.

`JobsHome` shows the jobs as cards (or as the compact table that `JobsDialog.table` has always been), with search,
status filters, sorting, a derived status chip, a progress bar and a menu on every card. `JobDetail` shows one job:
progress, team, due date, job data, a small map and the four tabs of `ProgressView`. The rows both pages draw come
from `job_rows`, which holds no widgets."""
import datetime as dt
import json

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject,
                       QgsRectangle, QgsSettings)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QSize, Qt, QUrl, pyqtSignal
from qgis.PyQt.QtGui import QColor, QDesktopServices, QFontMetrics
from qgis.PyQt.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox, QFrame,
                                 QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea, QSizePolicy,
                                 QStackedWidget, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import icons
from ..i18n import tr
from ..search_text import fold, matches as text_matches
from .capture import cap_payload, clean_cap, clean_due, clean_schema, clean_team, job_status, progress_counts
from .capture import tree as build_tree
from .capture_jobs import _schema_label, resolve_job_schema
from .capture_ui import (CardFrame, Chip, EmptyState, FlowGrid, IconBadge, MeterBar, MoreButton, SearchBox, lri, qss,
                         tokens)
from ..safe_text import shown as safe_shown

CARD = (336, 172)
WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
STATUS_ORDER = ("not_started", "active", "ready", "late", "closed", "unknown")


# ---- status words, filters and actions ------------------------------------------------------------------------------

def status_info(status):
    """(text, chip kind, Tabler icon) of a derived job status."""
    return {
        "not_started": (tr("Not started"), "neutral", "circle-dashed"),
        "active": (tr("In progress"), "accent", "circle-dot"),
        "ready": (tr("Ready to close"), "ok", "checks"),
        "late": (tr("Late"), "err", "alert-triangle"),
        "closed": (tr("Closed"), "neutral", "lock"),
        "unknown": (tr("Unknown"), "warn", "help-circle"),
    }.get(status, (tr("Unknown"), "warn", "help-circle"))


def filter_choices():
    """[(key, text)] of the status filters, in display order."""
    return [("all", tr("All")), ("active", tr("In progress")), ("ready", tr("Ready to close")), ("late", tr("Late")),
            ("closed", tr("Closed")), ("unknown", tr("Unknown"))]


def sort_choices():
    return [("recent", tr("Newest first")), ("oldest", tr("Oldest first")), ("title", tr("Title")),
            ("due", tr("Due date")), ("progress", tr("Least progress first"))]


def filter_of(status):
    """The filter a status belongs to (not started counts as active)."""
    return "active" if status == "not_started" else status


def job_actions(row):
    """[(key, text, icon, danger, separator_before)] for the menu of a job card or of the detail page."""
    out = [("open", tr("Open"), "clipboard-check", False, False),
           ("report", tr("Report (PDF)…"), "file-type-pdf", False, False)]
    if row.get("unknown"):
        return out
    out += [("map", tr("Show on the map"), "map-pin", False, False),
            ("duplicate", tr("Duplicate as a new job"), "copy", False, False),
            ("archive", tr("Build job archive"), "file-zip", False, False)]
    if row["status"] == "closed":
        out.append(("reopen", tr("Reopen job"), "refresh", False, True))
    else:
        out.append(("close", tr("Close job"), "lock", True, True))
    return out


# ---- data: one row per job ------------------------------------------------------------------------------------------

def team_names(job):
    """The assignee names of a job: the team, or the single `to` of an older job."""
    names = [m["n"] for m in clean_team((job or {}).get("team"))]
    if not names and (job or {}).get("to"):
        names = [str(job["to"])]
    return names


def _record_ids(records, job_id):
    out = set()
    for r in records or ():
        if isinstance(r, dict) and r.get("id"):
            cap = clean_cap(r.get("cap"))
            if cap and cap["j"] == job_id:
                out.add(r["id"])
    return out


def _row_for(job_id, job, schema, merged, records, today):
    tm = build_tree(schema, merged, records)
    pc = progress_counts(tm)
    pids = set(_record_ids(records, job_id))
    for ids in (merged.get("ph") or {}).values():
        pids.update(i for i in ids if isinstance(i, str))
    answers = sum(len(v) for v in (merged.get("ans") or {}).values() if isinstance(v, dict))
    counts = dict(pc, photos=len(pids), answers=answers)
    unknown = job is None
    status = job_status({"unknown": True} if unknown else job, counts, today)
    due = clean_due((job or {}).get("due"))
    days = None
    if due:
        days = (dt.date.fromisoformat(due) - today).days
    names = team_names(job)
    tpl = (job or {}).get("tpl") or {}
    row = {
        "id": job_id, "job": job, "unknown": unknown, "schema": schema, "status": status,
        "title": (job.get("title") if job else None) or job_id,
        "template": _schema_label(schema, tpl), "pct": pc["percent"], "done": pc["done"], "total": pc["total"],
        "missing": pc["missing"], "photos": len(pids), "answers": answers, "team": names,
        "to": (job or {}).get("to") or "", "due": due, "days": days, "created": (job or {}).get("created") or 0,
        "closed_at": (job or {}).get("closed_at") or 0, "loc": (job or {}).get("loc"), "area": (job or {}).get("area"),
        "note": (job or {}).get("note") or "", "rev": schema.get("rev"), "tpl": tpl,
    }
    row["search"] = [row["title"], job_id, row["template"], " ".join(names), row["note"]]
    return row


def job_rows(store, records=(), today=None):
    """One dict per job (known jobs in the store order, then the unknown ones): title, template label, derived status,
    progress numbers, team names, due date. No widgets: the home page, the table and the detail page all draw these."""
    today = today or dt.date.today()
    rows = []
    for j in store.list_jobs():
        merged = store.merged_state(j["id"])
        rows.append(_row_for(j["id"], j, j["schema"], merged, records, today))
    for ujid in store.unknown_job_ids(records):
        merged = store.merged_state(ujid)
        schema, _ = resolve_job_schema(store, ujid, merged, records)
        row = _row_for(ujid, None, schema, merged, records, today)
        s_ref = merged.get("s") or f"{schema['id']}@{schema['rev']}"
        row["title"] = f"{tr('Unknown job')} {lri('(' + ujid + ')')}"
        row["template"] = f"{schema['title']} {lri('(' + str(s_ref) + ')')}"
        rows.append(row)
    return rows


def payload_size(jobs, limit=10 ** 9):
    """Bytes of the phone payload for these jobs (open ones count); 0 when none is open, None when it cannot be built."""
    try:
        payload = cap_payload(jobs, limit=limit)
    except ValueError:
        return None
    if not payload:
        return 0
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def size_text(size, limit):
    """«Send size: 18.3 of 60 KB» (the figures are kilobytes of 1000 bytes, like the limit itself)."""
    return tr("Send size: {a} of {b} KB").format(a=f"{(size or 0) / 1000:.1f}", b=f"{limit / 1000:.0f}")


def due_text(row):
    if not row.get("due"):
        return ""
    d = dt.date.fromisoformat(row["due"])
    return tr("Due {date}").format(date=lri(d.strftime("%d/%m")))


def progress_text(row):
    if row.get("unknown") and not row["total"]:
        return "—"
    if row["missing"] == 0:
        return tr("Complete")
    return tr("{done} of {total} · {n} missing").format(done=row["done"], total=row["total"], n=row["missing"])


def _icon(name, color, fallback="info-circle"):
    return icons.icon(name if icons.exists(name) else fallback, color)


# ---- coordinates between the map canvas and WGS84 ----------------------------------------------------------------------

def canvas_crs(canvas):
    try:
        crs = canvas.mapSettings().destinationCrs()
        return crs if crs.isValid() else WGS84
    except Exception:  # noqa: BLE001
        return WGS84


def _transform(src, dst):
    return None if src == dst else QgsCoordinateTransform(src, dst, QgsProject.instance())


def wgs_to_canvas_point(canvas, lon, lat):
    pt = QgsPointXY(lon, lat)
    tf = _transform(WGS84, canvas_crs(canvas))
    return tf.transform(pt) if tf else pt


def canvas_point_to_wgs(canvas, pt):
    """[lon, lat] of a canvas point, or None when it is not a valid position."""
    try:
        tf = _transform(canvas_crs(canvas), WGS84)
        p = tf.transform(QgsPointXY(pt.x(), pt.y())) if tf else QgsPointXY(pt.x(), pt.y())
    except Exception:  # noqa: BLE001
        return None
    if -180 <= p.x() <= 180 and -90 <= p.y() <= 90:
        return [round(p.x(), 7), round(p.y(), 7)]
    return None


def wgs_to_canvas_rect(canvas, area):
    a, b = (wgs_to_canvas_point(canvas, area[0], area[1]), wgs_to_canvas_point(canvas, area[2], area[3]))
    return QgsRectangle(min(a.x(), b.x()), min(a.y(), b.y()), max(a.x(), b.x()), max(a.y(), b.y()))


def canvas_rect_to_wgs(canvas, rect):
    """[minLon, minLat, maxLon, maxLat] of a canvas rectangle, or None when it is empty or outside the world."""
    if rect is None or rect.isEmpty() or rect.isNull():
        return None
    a = canvas_point_to_wgs(canvas, QgsPointXY(rect.xMinimum(), rect.yMinimum()))
    b = canvas_point_to_wgs(canvas, QgsPointXY(rect.xMaximum(), rect.yMaximum()))
    if a is None or b is None:
        return None
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]


def canvas_layers(iface):
    try:
        return list(iface.mapCanvas().layers())
    except Exception:  # noqa: BLE001
        return []


def job_extent(job):
    """The WGS84 rectangle a job covers: its area, else a small box around its place; None without a place."""
    if not job:
        return None
    area = job.get("area")
    if isinstance(area, (list, tuple)) and len(area) == 4:
        return list(area)
    loc = job.get("loc")
    if isinstance(loc, (list, tuple)) and len(loc) == 2:
        d = 0.002  # about 200 m
        return [loc[0] - d, loc[1] - d, loc[0] + d, loc[1] + d]
    return None


def zoom_canvas_to(iface, extent):
    """Zoom the main map to a WGS84 rectangle; True when it was done."""
    if extent is None or iface is None or not hasattr(iface, "mapCanvas") or iface.mapCanvas() is None:
        return False
    canvas = iface.mapCanvas()
    rect = wgs_to_canvas_rect(canvas, extent)
    rect.scale(1.15)
    canvas.setExtent(rect)
    canvas.refresh()
    return True


class FitCanvas(QgsMapCanvas):
    """A map canvas that keeps a wanted extent while it is laid out (a canvas that is resized after `setExtent` keeps its
    scale, not its extent). `release()` stops the fitting once the user takes over."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fit = None

    def fitTo(self, rect):  # noqa: N802
        self._fit = QgsRectangle(rect)
        if self.isVisible():
            self.setExtent(self._fit)
            self.refresh()

    def release(self):
        self._fit = None

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        if self._fit is not None:
            self.setExtent(self._fit)

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        if self._fit is not None:
            self.setExtent(self._fit)
            self.refresh()


# ---- small widgets ------------------------------------------------------------------------------------------------------

class ElidedLabel(QLabel):
    """A one-line label that cuts long text with an ellipsis and keeps the full text as its tooltip."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setFullText(text)

    def fullText(self):  # noqa: N802
        return self._full

    def setFullText(self, text):  # noqa: N802
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._elide()

    def _elide(self):
        w = max(self.width() - 2, 10)
        super().setText(QFontMetrics(self.font()).elidedText(self._full, Qt.TextElideMode.ElideRight, w))

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._elide()

    def minimumSizeHint(self):  # noqa: N802
        return QSize(24, super().minimumSizeHint().height())


def jobs_qss(t, root):
    """The capture kit's sheet plus the pill filters and the tabs of the jobs window."""
    return qss(t, root) + f"""
#{root} QPushButton#FilterChip {{ border: 1px solid {t['border']}; border-radius: 14px; padding: 4px 12px;
    background: transparent; color: {t['text_dim']}; font-weight: 600; }}
#{root} QPushButton#FilterChip:hover {{ background: {t['hover']}; }}
#{root} QPushButton#FilterChip:checked {{ background: {t['accent_soft']}; color: {t['accent']}; border-color: {t['accent']}; }}
#{root} QPushButton#SegTab {{ border: none; border-bottom: 2px solid transparent; border-radius: 0; padding: 6px 14px;
    background: transparent; color: {t['text_dim']}; font-weight: 600; }}
#{root} QPushButton#SegTab:hover {{ color: {t['text']}; }}
#{root} QPushButton#SegTab:checked {{ color: {t['accent']}; border-bottom: 2px solid {t['accent']}; }}
#{root} QToolButton#Flat::menu-indicator {{ image: none; width: 0px; }}
#{root} QToolButton#ViewToggle {{ border: 1px solid {t['border']}; padding: 4px; background: transparent; }}
#{root} QToolButton#ViewToggle:checked {{ background: {t['accent_soft']}; border-color: {t['accent']}; }}
#{root} QFrame#Notice {{ background: {t['ok_soft']}; border: 1px solid {t['ok']}; border-radius: 8px; }}
#{root} QFrame#Notice QLabel {{ color: {t['ok']}; font-weight: 600; background: transparent; }}
#{root} QLabel#DetailTitle {{ font-size: 15pt; font-weight: 700; color: {t['text']}; }}
#{root} QLabel#Late {{ color: {t['err']}; font-weight: 600; }}
#{root} QLabel#Initials {{ background: {t['accent_soft']}; color: {t['accent']}; border-radius: 12px; font-weight: 700; }}
"""


# ---- the job card ------------------------------------------------------------------------------------------------------

class JobCard(CardFrame):
    """One job: status icon, title and template, status chip and due date, progress bar and numbers, the team, a menu."""

    actionRequested = pyqtSignal(str, str)

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.row = row
        self.job_id = row["id"]
        self.setFixedSize(*CARD)
        label, kind, icon = status_info(row["status"])
        self.setAccessibleName(f"{row['title']} - {label}")
        self.setToolTip(safe_shown(f"{row['title']}\n{lri(row['id'])}"))

        top = QHBoxLayout()
        top.setSpacing(10)
        self.badge = IconBadge("clipboard-check", 34, kind)
        top.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        names = QVBoxLayout()
        names.setSpacing(1)
        self.title = ElidedLabel(row["title"])
        self.title.setObjectName("Title")
        self.sub = ElidedLabel(row["template"])
        self.sub.setObjectName("Hint")
        names.addWidget(self.title)
        names.addWidget(self.sub)
        top.addLayout(names, 1)
        self.more = MoreButton()
        for key, text, ic, danger, sep in job_actions(row):
            self.more.add(text, lambda k=key: self.actionRequested.emit(k, self.job_id), ic, danger, sep)
        top.addWidget(self.more, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        mid = QHBoxLayout()
        self.chip = Chip(label, kind, icon)
        mid.addWidget(self.chip)
        mid.addStretch(1)
        self.due = QLabel(due_text(row))
        self.due.setObjectName("Late" if row["status"] == "late" else "Hint")
        mid.addWidget(self.due)
        self.body.addLayout(mid)

        prog = QHBoxLayout()
        self.meter = MeterBar(row["pct"], 100)
        self.meter.setKind("err" if row["status"] == "late" else "ok" if row["status"] in ("ready", "closed") else "accent")
        prog.addWidget(self.meter, 1)
        self.pct = QLabel(f"{row['pct']}%")
        self.pct.setObjectName("Value")
        prog.addWidget(self.pct)
        self.body.addLayout(prog)

        self.counts = QLabel(progress_text(row))
        self.counts.setObjectName("Hint")
        self.body.addWidget(self.counts)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.team_icon = QLabel()
        self.team_icon.setFixedSize(16, 16)
        self.team_icon.setPixmap(_icon("users", tokens(self)["text_dim"]).pixmap(16, 16))
        foot.addWidget(self.team_icon)
        self.team = ElidedLabel(self._team_text(row))
        self.team.setObjectName("Hint")
        foot.addWidget(self.team, 1)
        self.body.addLayout(foot)

    @staticmethod
    def _team_text(row):
        names = row.get("team") or []
        if not names:
            return tr("Any field member")
        return names[0] if len(names) == 1 else f"{names[0]} +{len(names) - 1}"

    def refresh_theme(self):
        super().refresh_theme()
        if hasattr(self, "team_icon"):
            self.team_icon.setPixmap(_icon("users", (self._applied or tokens(self))["text_dim"]).pixmap(16, 16))


# ---- the home page ------------------------------------------------------------------------------------------------------

class JobsHome(QWidget):
    """The jobs as cards or as a table (`self.table`), with search, status filters, sort and a menu on each job."""

    selectionChanged = pyqtSignal(str)
    openRequested = pyqtSignal(str)
    newRequested = pyqtSignal()
    templatesRequested = pyqtSignal()
    actionRequested = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("CapHome")
        self._rows = []
        self._cards = {}
        self._items = {}
        self._sel = None
        self._filter = "all"
        self._sort = "recent"
        self._query = ""
        self._building = False
        self._settings = QgsSettings()
        self._view = "list" if str(self._settings.value("biruni/capture_jobs/view", "cards")) == "list" else "cards"

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)

        self.notice = QFrame()
        self.notice.setObjectName("Notice")
        nl = QHBoxLayout(self.notice)
        nl.setContentsMargins(12, 8, 8, 8)
        self.notice_icon = QLabel()
        self.notice_icon.setFixedSize(18, 18)
        nl.addWidget(self.notice_icon)
        self.notice_lbl = QLabel()
        nl.addWidget(self.notice_lbl, 1)
        self.notice_open = QPushButton(tr("Open job"))
        self.notice_open.setObjectName("Link")
        nl.addWidget(self.notice_open)
        self.notice_close = QToolButton()
        self.notice_close.setObjectName("Flat")
        self.notice_close.setToolTip(tr("Close"))
        self.notice_close.setAccessibleName(tr("Close"))
        self.notice_close.clicked.connect(lambda: self.notice.setVisible(False))
        nl.addWidget(self.notice_close)
        self.notice.setVisible(False)
        self.notice_open.clicked.connect(lambda: self.openRequested.emit(self._notice_job))
        self._notice_job = ""
        v.addWidget(self.notice)

        # toolbar
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = SearchBox(tr("Search jobs"))
        self.search.setMinimumWidth(220)
        self.search.setMaximumWidth(300)
        self.search.changed.connect(self.set_query)
        bar.addWidget(self.search)
        self.chips = {}
        for key, text in filter_choices():
            b = QPushButton(text)
            b.setObjectName("FilterChip")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self.set_filter(k))
            self.chips[key] = b
            bar.addWidget(b)
        bar.addStretch(1)
        self.sort_combo = QComboBox()
        for key, text in sort_choices():
            self.sort_combo.addItem(text, key)
        self.sort_combo.setToolTip(tr("Sort"))
        self.sort_combo.setAccessibleName(tr("Sort"))
        self.sort_combo.currentIndexChanged.connect(lambda _i: self.set_sort(self.sort_combo.currentData()))
        bar.addWidget(self.sort_combo)
        self.cards_btn = QToolButton()
        self.cards_btn.setObjectName("ViewToggle")
        self.cards_btn.setCheckable(True)
        self.cards_btn.setToolTip(tr("Cards"))
        self.cards_btn.setAccessibleName(tr("Cards"))
        self.list_btn = QToolButton()
        self.list_btn.setObjectName("ViewToggle")
        self.list_btn.setCheckable(True)
        self.list_btn.setToolTip(tr("List"))
        self.list_btn.setAccessibleName(tr("List"))
        self.cards_btn.clicked.connect(lambda: self.set_view("cards"))
        self.list_btn.clicked.connect(lambda: self.set_view("list"))
        bar.addWidget(self.cards_btn)
        bar.addWidget(self.list_btn)
        self.more = MoreButton()
        self.more.add(tr("Search archive…"), lambda: self.actionRequested.emit("search_archive", ""), "search")
        self.more.add(tr("Refresh"), lambda: self.actionRequested.emit("refresh", ""), "refresh")
        bar.addWidget(self.more)
        v.addLayout(bar)

        # body
        self.stack = QStackedWidget()
        self.grid = FlowGrid(cell=CARD, spacing=12)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(self.grid)
        self.stack.addWidget(self.scroll)

        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setHeaderLabels([tr("ID"), tr("Title"), tr("Template"), tr("Status"), tr("Progress"),
                                    tr("Assigned to"), tr("Due date")])
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.currentItemChanged.connect(self._table_current)
        self.table.itemDoubleClicked.connect(lambda it, _c: self.openRequested.emit(it.data(0, Qt.ItemDataRole.UserRole)))
        self.stack.addWidget(self.table)

        self.empty = EmptyState("clipboard-check", tr("No jobs yet"),
                                tr("Pick a template, choose the place and the surveyor, then follow the progress."),
                                tr("Create the first job"), tr("Browse templates"))
        self.empty.primaryClicked.connect(self.newRequested)
        self.empty.secondaryClicked.connect(self.templatesRequested)
        self.steps_lbl = QLabel(tr("1 Choose a template   2 Place and date   3 Assign and send"))
        self.steps_lbl.setObjectName("Hint")
        self.steps_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_page = QWidget()
        ev = QVBoxLayout(empty_page)
        ev.addStretch(1)
        ev.addWidget(self.empty)
        ev.addWidget(self.steps_lbl)
        ev.addStretch(1)
        self.stack.addWidget(empty_page)
        self.no_match = EmptyState("search", tr("No jobs match"), tr("Try another word or filter."))
        self.stack.addWidget(self.no_match)
        v.addWidget(self.stack, 1)

        self.setStyleSheet(jobs_qss(tokens(self), "CapHome"))
        self._sync_toggles()

    # -- data -----------------------------------------------------------------------------------------------------
    def set_rows(self, rows):
        self._rows = list(rows or ())
        self._rebuild()

    def rows(self):
        return list(self._rows)

    def row(self, jid):
        return next((r for r in self._rows if r["id"] == jid), None)

    def counts(self):
        out = {k: 0 for k, _t in filter_choices()}
        for r in self._rows:
            out["all"] += 1
            out[filter_of(r["status"])] += 1
        return out

    def _ordered(self):
        rows = list(self._rows)
        key = self._sort
        known = [r for r in rows if not r["unknown"]]
        unknown = [r for r in rows if r["unknown"]]
        closed = lambda r: r["status"] == "closed"  # noqa: E731
        if key == "oldest":
            known.sort(key=lambda r: (closed(r), r["created"], r["id"]))
        elif key == "title":
            known.sort(key=lambda r: (fold(r["title"]), r["id"]))
        elif key == "due":
            known.sort(key=lambda r: (closed(r), r["due"] or "9999-99-99", -r["created"]))
        elif key == "progress":
            known.sort(key=lambda r: (closed(r), r["pct"], -r["created"]))
        return known + unknown

    def _visible(self, r):
        if self._filter != "all" and filter_of(r["status"]) != self._filter:
            return False
        return text_matches(self._query, *r["search"])

    def shown_ids(self):
        """Ids of the jobs the filters and the search let through, in display order."""
        return [r["id"] for r in self._ordered() if self._visible(r)]

    # -- build ----------------------------------------------------------------------------------------------------
    def _rebuild(self):
        self._building = True
        try:
            keep = self._sel
            counts = self.counts()
            for key, text in filter_choices():
                b = self.chips[key]
                b.setText(f"{text} ({counts[key]})")
                b.setChecked(key == self._filter)
                b.setVisible(key != "unknown" or counts["unknown"] > 0 or self._filter == "unknown")
            ordered = self._ordered()
            shown = [r["id"] for r in ordered if self._visible(r)]
            self.table.clear()
            self._items = {}
            t = tokens(self)
            for r in ordered:
                label, kind, _ic = status_info(r["status"])
                detail = tr("Complete") if r["missing"] == 0 else tr("{n} missing").format(n=r["missing"])
                it = QTreeWidgetItem([r["id"], r["title"], r["template"], label, f"{r['pct']}% ({detail})",
                                      ", ".join(r["team"]) or "—", r["due"] or "—"])
                it.setData(0, Qt.ItemDataRole.UserRole, r["id"])
                it.setData(4, Qt.ItemDataRole.UserRole, r["pct"])
                fg = {"ok": t["ok"], "warn": t["warn"], "err": t["err"], "accent": t["accent"]}.get(kind)
                if fg:
                    it.setForeground(3, QColor(fg))
                loc = r.get("loc")
                if not r["unknown"] and not (isinstance(loc, (list, tuple)) and len(loc) == 2):
                    it.setToolTip(1, tr("This job has no location"))  # the phone gives directions only to a job with a place
                if r["unknown"]:
                    it.setToolTip(1, tr("The data of this job came from a phone, and its file is not on this computer."))
                self.table.addTopLevelItem(it)
                it.setHidden(r["id"] not in shown)
                self._items[r["id"]] = it
            self.grid.clear()
            self._cards = {}
            by_id = {r["id"]: r for r in ordered}
            for jid in shown:
                card = JobCard(by_id[jid])
                card.clicked.connect(lambda j=jid: self._pick(j))
                card.activated.connect(lambda j=jid: self.openRequested.emit(j))
                card.menuRequested.connect(lambda pos, c=card: c.more.menu().popup(pos))
                card.actionRequested.connect(self._card_action)
                self._cards[jid] = card
                self.grid.addCard(card)
            if keep not in by_id or (shown and keep not in shown):
                keep = shown[0] if shown else (ordered[0]["id"] if ordered else None)
            self._sel = keep
            if keep in self._items:
                self.table.setCurrentItem(self._items[keep])
            for jid, c in self._cards.items():
                c.setSelected(jid == keep)
        finally:
            self._building = False
        self._show_page(bool(self._rows), bool(shown))

    def _show_page(self, has_rows, has_shown):
        if not has_rows:
            self.stack.setCurrentIndex(2)
        elif not has_shown:
            self.stack.setCurrentIndex(3)
        else:
            self.stack.setCurrentIndex(0 if self._view == "cards" else 1)

    # -- selection ------------------------------------------------------------------------------------------------
    def selected(self):
        it = self.table.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None

    def select(self, jid):
        it = self._items.get(jid)
        if it is not None:
            self.table.setCurrentItem(it)

    def _pick(self, jid):
        self.select(jid)

    def _table_current(self, cur, _prev):
        if self._building:
            return
        jid = cur.data(0, Qt.ItemDataRole.UserRole) if cur is not None else None
        self._sel = jid
        for k, c in self._cards.items():
            c.setSelected(k == jid)
        if jid:
            self.selectionChanged.emit(jid)

    def _card_action(self, key, jid):
        self.select(jid)
        self.actionRequested.emit(key, jid)

    # -- view state -----------------------------------------------------------------------------------------------
    def set_filter(self, key):
        if key not in self.chips:
            key = "all"
        self._filter = key
        self._rebuild()

    def set_sort(self, key):
        if key not in dict(sort_choices()):
            key = "recent"
        self._sort = key
        i = self.sort_combo.findData(key)
        if i >= 0 and self.sort_combo.currentIndex() != i:
            self.sort_combo.blockSignals(True)
            self.sort_combo.setCurrentIndex(i)
            self.sort_combo.blockSignals(False)
        self._rebuild()

    def set_query(self, text):
        self._query = str(text or "")
        self._rebuild()

    def set_view(self, mode):
        self._view = "list" if mode == "list" else "cards"
        self._settings.setValue("biruni/capture_jobs/view", self._view)
        self._sync_toggles()
        self._show_page(bool(self._rows), bool(self.shown_ids()))

    def view_mode(self):
        return self._view

    def _sync_toggles(self):
        t = tokens(self)
        self.cards_btn.setIcon(_icon("layout-grid", t["accent"] if self._view == "cards" else t["icon"]))
        self.list_btn.setIcon(_icon("list", t["accent"] if self._view == "list" else t["icon"]))
        self.cards_btn.setChecked(self._view == "cards")
        self.list_btn.setChecked(self._view == "list")

    def show_notice(self, text, jid=""):
        self._notice_job = jid or ""
        t = tokens(self)
        self.notice_icon.setPixmap(_icon("check", t["ok"]).pixmap(18, 18))
        self.notice_lbl.setText(text)
        self.notice_open.setVisible(bool(jid))
        self.notice.setVisible(True)

    def focus_search(self):
        self.search.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.search.selectAll()


# ---- the template outline ---------------------------------------------------------------------------------------------

def type_text(t):
    return {"text": tr("Text"), "number": tr("Number"), "integer": tr("Whole number"), "choice": tr("One choice"),
            "multi": tr("Several choices"), "yesno": tr("Yes / No"), "date": tr("Date"), "barcode": tr("Barcode"),
            "time": tr("Time"), "longtext": tr("Long text"), "info": tr("Note")}.get(t, t)


class SchemaOutlineDialog(QDialog):
    """A read-only outline of a template: the job data questions, then sections, photo items and their questions."""

    def __init__(self, schema, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Template content"))
        self.resize(640, 520)
        s = clean_schema(schema)
        v = QVBoxLayout(self)
        head = QLabel(safe_shown(f"{s['title']}  {lri('(' + s['id'] + '@' + str(s['rev']) + ')')}"))
        head.setObjectName("Title")
        v.addWidget(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Item"), tr("Type"), tr("Photos")])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        v.addWidget(self.tree, 1)
        t = tokens(self)

        def questions(parent, qs):
            for q in qs:
                it = QTreeWidgetItem(parent, [q["label"] + (" *" if q.get("req") else ""), type_text(q["type"]), ""])
                it.setIcon(0, _icon("forms", t["icon"]))

        if s.get("job"):
            top = QTreeWidgetItem(self.tree, [tr("Job data (filled in at the office)"), tr("Section"), ""])
            top.setIcon(0, _icon("clipboard", t["icon"]))
            questions(top, s["job"])

        def walk(parent, nodes):
            for n in nodes:
                ph = n.get("photos")
                kind = tr("Repeating group") if n.get("repeat") else tr("Photo item") if ph else tr("Section")
                if n.get("repeat"):
                    kind = f"{kind} {lri(str(n['repeat']['min']) + '..' + str(n['repeat']['max']))}"
                it = QTreeWidgetItem(parent, [n["label"] + (" *" if n.get("req", True) else ""), kind,
                                              lri(f"{ph[0]}-{ph[1]}") if ph else ""])
                it.setIcon(0, _icon("camera" if ph else "folder", t["icon"]))
                questions(it, n.get("q") or ())
                walk(it, n.get("nodes") or ())

        walk(self.tree, s.get("nodes") or ())
        self.tree.expandAll()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.accept)
        buttons.accepted.connect(self.accept)
        v.addWidget(buttons)


# ---- the detail page ----------------------------------------------------------------------------------------------------

class JobDetail(QWidget):
    """One job: header with actions, a left column (progress, team, due date, job data, small map) and the progress tabs."""

    backRequested = pyqtSignal()
    actionRequested = pyqtSignal(str, str)

    def __init__(self, store, iface=None, records=(), parent=None):
        super().__init__(parent)
        self.setObjectName("CapDetail")
        self.store = store
        self.iface = iface
        self.records = list(records or ())
        self.job_id = ""
        self.row = None
        self.view = None
        self._map = None
        self._map_key = None

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        self.back_btn = QToolButton()
        self.back_btn.setObjectName("Flat")
        self.back_btn.setToolTip(tr("Back to the jobs"))
        self.back_btn.setAccessibleName(tr("Back to the jobs"))
        self.back_btn.clicked.connect(self.backRequested)
        head.addWidget(self.back_btn)
        names = QVBoxLayout()
        names.setSpacing(2)
        trow = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("DetailTitle")
        trow.addWidget(self.title)
        self.chip = Chip("", "neutral")
        trow.addWidget(self.chip)
        trow.addStretch(1)
        names.addLayout(trow)
        self.subtitle = QLabel()
        self.subtitle.setObjectName("Hint")
        names.addWidget(self.subtitle)
        head.addLayout(names, 1)
        self.id_btn = QPushButton()
        self.id_btn.setObjectName("Link")
        self.id_btn.setToolTip(tr("Copy the job ID"))
        self.id_btn.clicked.connect(self._copy_id)
        head.addWidget(self.id_btn)
        self.report_btn = QPushButton(tr("Report (PDF)…"))
        self.report_btn.clicked.connect(lambda: self.actionRequested.emit("report", self.job_id))
        head.addWidget(self.report_btn)
        self.close_btn = QPushButton(tr("Close job"))
        self.close_btn.setObjectName("Primary")
        self.close_btn.clicked.connect(lambda: self.actionRequested.emit(self._close_key, self.job_id))
        self._close_key = "close"
        head.addWidget(self.close_btn)
        self.more = MoreButton()
        head.addWidget(self.more)
        v.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(14)
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setFixedWidth(350)
        left = QWidget()
        self.left = QVBoxLayout(left)
        self.left.setContentsMargins(0, 0, 4, 0)
        self.left.setSpacing(10)
        left_scroll.setWidget(left)
        body.addWidget(left_scroll)

        self.progress_card = self._card()
        self.pct_lbl = QLabel()
        self.pct_lbl.setObjectName("Big")
        self.meter = MeterBar(0, 100)
        self.p_done = QLabel()
        self.p_missing = QLabel()
        self.p_photos = QLabel()
        for w in (self.p_done, self.p_missing, self.p_photos):
            w.setObjectName("Hint")
        lay = self.progress_card.layout()
        lay.addWidget(self._heading(tr("Progress")))
        lay.addWidget(self.pct_lbl)
        lay.addWidget(self.meter)
        lay.addWidget(self.p_done)
        lay.addWidget(self.p_missing)
        lay.addWidget(self.p_photos)

        self.team_card = self._card()
        self.team_card.layout().addWidget(self._heading(tr("Team")))
        self.team_box = QVBoxLayout()
        self.team_box.setSpacing(4)
        self.team_card.layout().addLayout(self.team_box)
        self.due_lbl = QLabel()
        self.due_lbl.setObjectName("Hint")
        self.team_card.layout().addWidget(self.due_lbl)

        self.data_card = self._card()
        self.data_card.layout().addWidget(self._heading(tr("Job data")))
        self.data_box = QVBoxLayout()
        self.data_box.setSpacing(2)
        self.data_card.layout().addLayout(self.data_box)

        self.map_card = self._card()
        self.map_card.layout().addWidget(self._heading(tr("Place")))
        self.map_holder = QVBoxLayout()
        self.map_card.layout().addLayout(self.map_holder)
        self.zoom_btn = QPushButton(tr("Zoom the map to the job"))
        self.zoom_btn.clicked.connect(lambda: self.actionRequested.emit("map", self.job_id))
        self.map_card.layout().addWidget(self.zoom_btn)
        self.left.addStretch(1)

        self.right = QVBoxLayout()
        body.addLayout(self.right, 1)
        v.addLayout(body, 1)

    def _card(self):
        f = QFrame()
        f.setObjectName("Card")
        lay = QVBoxLayout(f)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        self.left.addWidget(f)
        return f

    @staticmethod
    def _heading(text):
        lab = QLabel(safe_shown(text))
        lab.setObjectName("Title")
        return lab

    def _copy_id(self):
        QApplication.clipboard().setText(self.job_id)

    # -- content --------------------------------------------------------------------------------------------------
    def show_job(self, row, records=None):
        """Show `row` (a job_rows entry). A different job rebuilds the tabs; the same job only refreshes."""
        if records is not None:
            self.records = list(records)
        same = bool(self.view is not None and self.job_id == row["id"])
        self.job_id = row["id"]
        self.row = row
        if not same:
            if self.view is not None:
                self.view.setParent(None)
                self.view.deleteLater()
            from .capture_progress import ProgressView

            self.view = ProgressView(self.store, row["id"], self.records, self.iface, parent=self)
            self.right.addWidget(self.view, 1)
        else:
            self.view.set_records(self.records)
        self._fill(row)

    def set_records(self, records):
        self.records = list(records or ())
        if self.view is not None:
            self.view.set_records(self.records)

    def _clear(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif it.layout() is not None:
                self._clear(it.layout())

    def _fill(self, row):
        t = tokens(self)
        label, kind, icon = status_info(row["status"])
        job = row.get("job") or {}
        self.back_btn.setIcon(_icon("arrow-right" if self.layoutDirection() == Qt.LayoutDirection.RightToLeft
                                    else "arrow-left", t["icon"]))
        self.title.setText(row["title"])
        self.chip.setText(label)
        self.chip.setKind(kind)
        self.chip.setIcon(icon)
        if row["unknown"]:
            self.subtitle.setText(tr("The data of this job came from a phone, and its file is not on this computer."))
        else:
            sub = [row["template"]]
            if row.get("rev"):
                sub.append(tr("This job keeps its own copy of the template (version {n}).").format(n=row["rev"]))
            self.subtitle.setText("  ·  ".join(sub))
        self.id_btn.setText(lri(row["id"]))
        self.id_btn.setIcon(_icon("copy", t["accent"]))
        self.report_btn.setIcon(_icon("file-type-pdf", t["icon"]))
        self.close_btn.setVisible(not row["unknown"])
        if row["status"] == "closed":
            self.close_btn.setText(tr("Reopen job"))
            self._close_key = "reopen"
        else:
            self.close_btn.setText(tr("Close job"))
            self._close_key = "close"
        self.more.clearActions()
        if not row["unknown"]:
            self.more.add(tr("Build job archive"), lambda: self.actionRequested.emit("archive", self.job_id), "file-zip")
            self.more.add(tr("Search archive…"), lambda: self.actionRequested.emit("search_archive", self.job_id),
                          "search")
            self.more.add(tr("Open the job folder"), lambda: self.actionRequested.emit("folder", self.job_id),
                          "folder-open")
            self.more.add(tr("Edit job details…"), lambda: self.actionRequested.emit("edit", self.job_id), "edit",
                          separator_before=True)
            self.more.add(tr("Duplicate as a new job"), lambda: self.actionRequested.emit("duplicate", self.job_id),
                          "copy")
            self.more.add(tr("View the template content"), lambda: self.actionRequested.emit("template", self.job_id),
                          "template")
        else:
            self.more.add(tr("Open the job folder"), lambda: self.actionRequested.emit("folder", self.job_id),
                          "folder-open")

        # progress
        self.pct_lbl.setText(f"{row['pct']}%")
        self.meter.setValue(row["pct"])
        self.meter.setKind("err" if row["status"] == "late" else "ok" if row["status"] in ("ready", "closed") else "accent")
        self.p_done.setText(tr("{done} of {total} done").format(done=row["done"], total=row["total"]))
        self.p_missing.setText(tr("{n} missing").format(n=row["missing"]) if row["missing"] else tr("Complete"))
        self.p_photos.setText(tr("{n} photos").format(n=row["photos"]))

        # team and due date
        self._clear(self.team_box)
        names = row["team"] or [tr("Any field member")]
        for n in names:
            line = QHBoxLayout()
            ini = QLabel(n[:1].upper() if row["team"] else "")
            ini.setObjectName("Initials")
            ini.setFixedSize(24, 24)
            ini.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if not row["team"]:
                ini.setPixmap(_icon("users", t["accent"]).pixmap(14, 14))
            line.addWidget(ini)
            line.addWidget(QLabel(n), 1)
            wrap = QWidget()
            wrap.setLayout(line)
            line.setContentsMargins(0, 0, 0, 0)
            self.team_box.addWidget(wrap)
        if row["due"]:
            d = dt.date.fromisoformat(row["due"])
            when = lri(d.strftime("%Y-%m-%d"))
            days = row["days"]
            if row["status"] in ("closed",) or days is None:
                self.due_lbl.setText(tr("Due {date}").format(date=when))
            elif days < 0:
                self.due_lbl.setText(tr("Late: due {date} ({n} days ago)").format(date=when, n=-days))
            elif days == 0:
                self.due_lbl.setText(tr("Due {date} (today)").format(date=when))
            else:
                self.due_lbl.setText(tr("Due {date} (in {n} days)").format(date=when, n=days))
        else:
            self.due_lbl.setText(tr("No due date"))
        self.due_lbl.setObjectName("Late" if row["status"] == "late" else "Hint")
        self.due_lbl.style().unpolish(self.due_lbl)
        self.due_lbl.style().polish(self.due_lbl)
        if row.get("note"):
            self.due_lbl.setText(safe_shown(self.due_lbl.text() + "\n" + row["note"]))

        # job data
        self._clear(self.data_box)
        data = job.get("data") or {}
        qs = (row["schema"].get("job") or ()) if not row["unknown"] else ()
        shown = 0
        for q in qs:
            val = data.get(q["name"])
            if val in (None, "", []):
                continue
            if isinstance(val, bool):
                val = tr("Yes") if val else tr("No")
            elif isinstance(val, list):
                val = "، ".join(str(x) for x in val)
            line = QHBoxLayout()
            k = QLabel(q["label"])
            k.setObjectName("Key")
            k.setWordWrap(True)
            val_lbl = QLabel(str(val))
            val_lbl.setObjectName("Value")
            val_lbl.setWordWrap(True)
            line.addWidget(k, 1)
            line.addWidget(val_lbl, 1)
            wrap = QWidget()
            line.setContentsMargins(0, 0, 0, 0)
            wrap.setLayout(line)
            self.data_box.addWidget(wrap)
            shown += 1
        self.data_card.setVisible(bool(shown))

        self._fill_map(job)

    def _fill_map(self, job):
        extent = job_extent(job)
        key = (self.job_id, tuple(extent) if extent else None)
        if key == self._map_key:
            return
        self._map_key = key
        self._clear(self.map_holder)
        self._map = None
        self.zoom_btn.setEnabled(extent is not None)
        if extent is None:
            lab = QLabel(tr("This job has no location"))
            lab.setObjectName("Hint")
            self.map_holder.addWidget(lab)
            return
        try:
            from qgis.gui import QgsRubberBand, QgsVertexMarker

            canvas = FitCanvas()
            canvas.setFixedHeight(190)
            canvas.setCanvasColor(QColor("#FFFFFF"))
            main = self.iface.mapCanvas() if self.iface is not None and hasattr(self.iface, "mapCanvas") else None
            if main is not None:
                canvas.setDestinationCrs(canvas_crs(main))
                canvas.setLayers(canvas_layers(self.iface))
            else:
                canvas.setDestinationCrs(WGS84)
            rect = wgs_to_canvas_rect(canvas, extent)
            rect.scale(1.4)
            canvas.fitTo(rect)
            area = job.get("area")
            if area:
                band = QgsRubberBand(canvas, Qgis.GeometryType.Polygon)
                band.setColor(QColor(14, 124, 116, 70))
                band.setStrokeColor(QColor(14, 124, 116))
                band.setWidth(2)
                band.setToGeometry(QgsGeometry.fromRect(wgs_to_canvas_rect(canvas, area)), None)
                self._band = band
            loc = job.get("loc")
            if isinstance(loc, (list, tuple)) and len(loc) == 2:
                mk = QgsVertexMarker(canvas)
                mk.setCenter(wgs_to_canvas_point(canvas, loc[0], loc[1]))
                mk.setColor(QColor(14, 124, 116))
                mk.setIconSize(12)
                mk.setPenWidth(3)
                self._marker = mk
            canvas.refresh()
            self._map = canvas
            self.map_holder.addWidget(canvas)
        except Exception as e:  # noqa: BLE001 - a missing map must not break the detail page
            lab = QLabel(tr("The map could not be shown."))
            lab.setObjectName("Hint")
            lab.setToolTip(str(e))
            self.map_holder.addWidget(lab)


def open_folder(path):
    """Open a folder in the file manager."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(path))


__all__ = ["JobsHome", "JobCard", "JobDetail", "SchemaOutlineDialog", "job_rows", "job_actions", "payload_size",
           "size_text", "status_info", "jobs_qss"]
