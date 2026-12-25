"""How it goes, before anything leaves (lane A): one sentence, what the other side does, who can open it, one button."""
import dataclasses
import importlib
import logging
import time

from qgis.core import QgsProject
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ...i18n import tr
from ...ui_kit.banner import Banner
from ...ui_kit.flow import FlowLayout
from ...ui_kit.safe import Connections, alive
from ...ui_kit.draw import StatusGlyph
from .. import choose, facts as factsmod, failed, registry, run_command, words
from . import privacy
from .door_page import Label, LineRow, Page, clear, link

_log = logging.getLogger("biruni.sharing")

# the ways that keep "for whom": each leaves a file or a published link with a line of its own. The others keep
# nothing, so the field is not shown for them.
KEEPS_WHO = ("qfield", "package_zip", "review_page", "web_file", "sales_page", "pub_file", "pub_drive",
             "dash_publish", "copy_ticket", "copy_plain")


def primary_text(way, facts):
    if way.id == "live_view" and facts.live_entry:
        return tr("Show the link")             # it is already running: nothing is changed
    if way.all_columns and facts.personal_columns:
        return tr("Send with every column")
    wid = way.id
    if wid in ("fp_keep", "fp_bridge", "fp_local", "fp_own_address", "fp_org_server", "fleet_start", "gps_bridge"):
        return tr("Start and show the code")
    return {
        "surveyor_codes": tr("Open the codes"), "phone_beside": tr("Open the phone page"),
        "qfield": tr("Make the package"), "room_show": tr("Open the room"), "room_drive": tr("Open a room"),
        "room_direct": tr("Open a room"), "room_files": tr("Start with files"), "room_join": tr("Join"),
        "copy_ticket": tr("Make the copy"), "copy_plain": tr("Make the copy"), "package_zip": tr("Make the file"),
        "review_page": tr("Make the page"), "web_file": tr("Make the page"), "sales_page": tr("Make the page"),
        "pub_drive": tr("Make the link"), "pub_file": tr("Make the file"), "live_view": tr("Start showing"),
        "dash_publish": tr("Publish the dashboard"), "dash_live": tr("Start the dashboard"),
        "dash_make": tr("Make a dashboard"), "delivery_list": tr("Show the delivery tools"),
    }.get(wid, tr("Continue"))


def banner(kind, text, action=""):
    """A kit banner whose words are never read as markup."""
    b = Banner(kind, text, action)
    b._label.setTextFormat(Qt.TextFormat.PlainText)
    b._label.setMinimumWidth(1)
    b.setAccessibleName(text)
    return b


class PlanCard(Page):
    """The plan of one purpose. Nothing runs until the primary button (and, when there is a question, "Yes")."""

    def __init__(self, dock, purpose_id, parent=None):
        super().__init__(dock, parent)
        self.purpose_id = purpose_id
        self.prefer = ""
        self.override = None            # the plan offered after a failure
        self.failure = ""               # the sentence shown after a way did not work
        self.failure_kind = "danger"    # "info"/"warning": something is open or on its way, not a failure
        self.extra = None               # what a way that is not finished gave to show (a room's code)
        self.next_plan = None
        self.who_text = ""
        self.others_open = False
        self.asking = False
        self.busy = False
        self.plan = None
        self.facts = None
        self.who_edit = None
        self.primary = None
        self.yes = None
        self._seen = None
        self._conns = Connections()
        project = QgsProject.instance()
        for signal in (project.projectSaved, project.layersAdded, project.layersRemoved, project.cleared,
                       project.readProject):
            self._conns.connect(signal, self._project_changed)
        self.body = QWidget()
        col = QVBoxLayout(self.body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.body_col = col
        self.add(self.body)
        self.footer = QWidget()
        self.footer_col = QVBoxLayout(self.footer)
        self.footer_col.setContentsMargins(0, 0, 0, 0)
        self.footer_col.setSpacing(6)
        self._read()
        self.render()

    def header(self):
        door = registry.purpose(self.plan.purpose).door
        return tr("Share"), words.door(door)[0]

    def teardown(self):
        self._conns.close()

    # -- the facts --------------------------------------------------------------------------------------------------
    def _read(self):
        self.facts = factsmod.quick(self.plugin)
        if self.override is not None:
            self.plan = dataclasses.replace(self.override, blocked=choose.blocked(self.override.way, self.facts))
        else:
            self.plan = choose.plan(self.purpose_id, self.facts, self.prefer)
            if self.prefer == "web_file" == self.plan.way:      # an unlocked file is never taken without a word
                self.plan = dataclasses.replace(self.plan, ask=words.ask_unlocked_file())
        return (self.plan, self.facts.personal_columns, self.facts.personal_layers)

    def _project_changed(self, *_args):
        if not self.busy:
            self.dock.later.call("refresh_page")

    def refresh(self):
        """The project changed: build again only when the card would say something else."""
        if self.busy:
            return
        if self._read() != self._seen:
            self.asking = False
            self.render()
            self.dock.order_focus()

    # -- building ---------------------------------------------------------------------------------------------------
    def render(self):
        self._seen = (self.plan, self.facts.personal_columns, self.facts.personal_layers)
        if self.who_edit is not None and alive(self.who_edit):
            self.who_text = self.who_edit.text()
        if self.extra is not None and alive(self.extra):
            self.body_col.removeWidget(self.extra)
            self.extra.setParent(None)        # kept: clear() would delete it
        clear(self.body_col)
        clear(self.footer_col)
        self.who_edit = None
        way = registry.way(self.plan.way)
        purpose = registry.purpose(self.plan.purpose)
        col = self.body_col
        col.addWidget(Label(purpose.title, "Heading"))
        if self.failure:
            col.addWidget(banner(self.failure_kind, self.failure))
            if self.extra is not None and alive(self.extra):
                col.addWidget(self.extra)
                self.extra.show()
            if self.next_plan is not None:
                other = registry.way(self.next_plan.way)
                row = LineRow("next", tr("Try another way: {way}").format(way=other.title))
                row.picked.connect(self._take_next)
                col.addWidget(row)
        if self.plan.blocked == "unsaved":
            b = banner("warning", tr("Save the project first: what you share belongs to it."), tr("Save"))
            b.action.connect(self._save)
            col.addWidget(b)
        elif self.plan.blocked == "no_layers":
            b = banner("warning", tr("Add a layer first."), tr("Add data"))
            b.action.connect(self._add_data)
            col.addWidget(b)
        col.addWidget(self._section(tr("How it goes")))
        col.addWidget(Label(way.sentence))
        steps = way.steps
        if way.id == "live_view" and self.facts.live_entry:
            col.addWidget(Label(tr("It is already running. Who can open it is changed in the full panel."), "Hint"))
            if self.facts.live_entry != "approve":
                steps = steps[:1]
        if steps:
            col.addWidget(self._section(tr("What the other side does")))
            for n, step in enumerate(steps, 1):
                line = QHBoxLayout()
                line.setSpacing(6)
                number = Label(f"{n}.", "Hint")
                number.setFixedWidth(16)
                line.addWidget(number, 0, Qt.AlignmentFlag.AlignTop)
                line.addWidget(Label(step), 1)
                col.addLayout(line)
        rows = privacy.block(way, self.facts)
        if rows:
            col.addWidget(self._section(tr("Before it leaves")))
            card = QFrame()
            card.setObjectName("Card")
            inner = QVBoxLayout(card)
            inner.setContentsMargins(10, 8, 10, 8)
            inner.setSpacing(6)
            for kind, sentence in rows:
                line = QHBoxLayout()
                line.setSpacing(8)
                sign = StatusGlyph("warning" if kind in ("columns", "open_photos") else "info", 16)
                line.addWidget(sign, 0, Qt.AlignmentFlag.AlignTop)
                line.addWidget(Label(sentence), 1)
                inner.addLayout(line)
            col.addWidget(card)
        if way.sends and way.id in KEEPS_WHO:
            label = Label(tr("For whom? (optional; kept on this computer only)"), "Hint")
            col.addWidget(label)
            self.who_edit = QLineEdit(self.who_text)
            self.who_edit.setMaxLength(80)
            self.who_edit.setAccessibleName(label.accessibleName())
            self.who_edit.returnPressed.connect(self._press_primary)
            col.addWidget(self.who_edit)
        if self.others_open and self._others():
            col.addWidget(self._section(tr("Other ways")))
            for wid, why in self._others():
                row = LineRow(wid, registry.way(wid).title, note=why)
                row.setEnabled(not why)
                row.picked.connect(self._take)
                col.addWidget(row)
        self._build_footer(way)

    def _others(self):
        """The other ways worth listing: "the open room" and "the saved connection" only when there is one."""
        return tuple((wid, why) for wid, why in self.plan.others if not (why and wid in ("room_show", "fp_keep")))

    def _section(self, text):
        label = Label(text, "Section")
        label.setContentsMargins(0, 6, 0, 0)
        return label

    def _build_footer(self, way):
        self.primary = self.yes = None
        if self.asking and self.plan.ask:
            self.footer_col.addWidget(banner("warning", self.plan.ask))
            line = QHBoxLayout()
            self.yes = QPushButton(tr("Yes, go on"))
            self.yes.setObjectName("Primary")
            self.yes.setAutoDefault(True)
            self.yes.clicked.connect(self._confirmed)
            line.addWidget(self.yes, 1)
            no = QPushButton(tr("Cancel"))
            no.setObjectName("Secondary")
            no.setAutoDefault(True)
            no.clicked.connect(self._declined)
            line.addWidget(no)
            self.footer_col.addLayout(line)
            return
        self.primary = QPushButton(primary_text(way, self.facts))
        self.primary.setObjectName("Primary")
        self.primary.setAutoDefault(True)
        self.primary.setEnabled(not self.plan.blocked)
        self.primary.clicked.connect(self._press_primary)
        self.footer_col.addWidget(self.primary)
        holder = QWidget()
        flow = FlowLayout(holder, 16, 4)
        flow.setContentsMargins(0, 0, 0, 0)
        if self._others():
            another = link(tr("Another way\u2026"), "", "another")
            another.picked.connect(self._another)
            flow.addWidget(another)
        full = link(tr("Open the full panel"), way.old_cid, "full")
        full.picked.connect(self._full)
        flow.addWidget(full)
        self.footer_col.addWidget(holder)

    # -- slots ------------------------------------------------------------------------------------------------------
    def _save(self):
        action = getattr(self.plugin.iface, "actionSaveProject", None)
        if action is not None:
            action().trigger()
        self.dock.later.call("refresh_page")

    def _add_data(self):
        try:
            run_command(self.plugin, "add_data")
        except Exception:  # noqa: BLE001
            _log.exception("sharing: add data")

    def _another(self, _key, _action):
        self.others_open = not self.others_open
        self.render()
        self.dock.order_focus()

    def _take(self, wid):
        self.prefer, self.override, self.failure, self.next_plan = wid, None, "", None
        self.extra = None
        self.others_open = self.asking = False
        self._read()
        self.render()
        self.dock.order_focus(top=True)

    def _take_next(self, _key):
        self.override, self.failure, self.next_plan = self.next_plan, "", None
        self.extra = None
        self.others_open = self.asking = False
        self._read()
        self.render()
        self.dock.order_focus(top=True)

    def _full(self, cid, _action):
        try:
            run_command(self.plugin, cid)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: the old panel could not be opened")

    def _press_primary(self):
        if self.busy or self.plan.blocked or self.primary is None:
            return
        self._read()                             # what holds now, not what held when the card was drawn
        if (self.plan, self.facts.personal_columns, self.facts.personal_layers) != self._seen:
            self.render()
            self.dock.order_focus()
            return
        if self.plan.ask:
            self.asking = True
            self.render()
            self.dock.order_focus()
            self.yes.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.busy = True
        self.primary.setEnabled(False)
        self.dock.later.call("run_way")

    def _declined(self, _checked=False):
        self.asking = False
        self.render()
        self.dock.order_focus()

    def _confirmed(self, _checked=False):
        if self.busy:
            return
        self.busy = True
        self.yes.setEnabled(False)
        self.dock.later.call("run_way")

    # -- running ----------------------------------------------------------------------------------------------------
    def run(self):
        """Hand the plan to the runner of its door (one turn after the press, so the press has returned)."""
        plan, facts = self.plan, self.facts
        who = self.who_edit.text().strip() if self.who_edit is not None else ""
        self.who_text = who
        started = time.time()
        self.dock.forget_way()
        self.extra = None
        try:
            name = f"{__package__.rsplit('.', 1)[0]}.ways.{registry.door_of_way(plan.way)}"
            module = importlib.import_module(name)
            outcome = module.run(self.plugin, self.dock, plan, who)
        except Exception:  # noqa: BLE001 - the user is never left without the tool
            failed("a way")
            if not alive(self):
                return
            self._did_not_work(plan, facts, "error", tr("This did not work. Nothing was sent."))
            self._full(registry.way(plan.way).old_cid, "full")
            return
        factsmod.forget_cache()
        if not alive(self):
            return
        self.busy = self.asking = False
        if outcome.ok:
            self.dock.follow(plan, outcome.watch)
            self.dock.show_receipt(plan, outcome, started)
            if plan.way != "room_show":           # that way is the old panel itself
                self.dock.come_forward()
        elif outcome.reason == "cancelled":
            self._read()
            self.render()
            self.dock.order_focus()
        else:
            self.extra = outcome.widget
            self._did_not_work(plan, factsmod.quick(self.plugin), outcome.reason,
                               outcome.message or self._sentence(outcome.reason))
            from ..ways import failures

            if outcome.widget is not None or outcome.reason not in failures.PENDING:
                self.dock.come_forward()          # what is to be read is on this page

    @staticmethod
    def _sentence(reason):
        try:
            from ..ways import failures

            return failures.sentence(reason)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: no sentence for %s", reason)
            return tr("This did not work. Nothing was sent.")

    def _did_not_work(self, plan, facts, reason, sentence):
        self.busy = self.asking = False
        self.failure = sentence
        self.next_plan = None
        try:
            from ..ways import failures

            pending = reason in failures.PENDING           # not a failure of the way: no other way is offered
            self.failure_kind = ("warning" if reason == "drive_folder" else "info") if pending else "danger"
            if not pending:
                self.next_plan = choose.after_failure(plan, plan.way, reason, facts)
        except Exception:  # noqa: BLE001
            _log.exception("sharing: no next way")
        self._read()
        self.render()
        self.dock.order_focus(top=True)
