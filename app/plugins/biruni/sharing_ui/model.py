"""The words the parts of "Sharing" speak to each other (redesign R5): plain values only, no Qt, no QGIS.

Contract: fields may be added with a default; none is renamed or removed."""
from dataclasses import dataclass

DOORS = ("field", "team", "client")
WHO_CAN = ("code", "members", "approved", "link", "file", "link_code")
REACH = ("open", "online", "paused", "out", "back", "stopped", "unknown")
STOP = ("stop", "revoke", "pause", "remove", "leave", "forget", "none")
ANYWHERE = ("bridge", "own")      # saved Field Photos modes that work away from the office (fleet/start.py)


@dataclass(frozen=True)
class Purpose:
    id: str
    door: str
    title: str
    hint: str
    picture: str
    ways: tuple = ()
    advanced: bool = False
    forward: str = ""             # another purpose id: this line only leads there


@dataclass(frozen=True)
class Way:
    id: str
    title: str
    sentence: str
    steps: tuple
    who_can: str
    stays: str                    # one sentence: what stays after Biruni closes
    needs: tuple                  # names of Facts fields or properties that must be true
    old_cid: str                  # the old command this way opens or presses
    breaks_links: bool = False    # choosing it CAN change a code people hold (choose.breaks says when it does)
    all_columns: bool = False     # QField, ZIP
    dialog_warns: bool = False    # the old dialog says who can open it itself
    sends: bool = True            # False: nothing leaves yet (the privacy block is not shown)


@dataclass(frozen=True)
class Facts:
    saved: bool = False
    layers: int = 0
    fp_mode: str = ""             # "" nothing saved | "local" | "bridge" | "own"
    fp_own: bool = False          # an address of one's own is filled in
    fp_running: bool = False
    fp_paired: bool = False       # phones are linked to this computer's code
    gps_running: bool = False
    live_running: bool = False
    dash_running: bool = False
    has_dashboard: bool = False
    drive_desktop: bool = False
    drive_project: bool = False
    lan: bool = False             # this computer has a network address
    pub_online: bool = False
    pub_signed: bool = False
    room: bool = False
    room_kind: str = ""           # "" | "drive" | "direct"
    personal_columns: int = 0
    personal_layers: int = 0
    r4: bool = False
    fp_plain: bool = False        # the office receives photos as normal pictures, not locked
    fp_others: int = 0            # other holders the office added who can open its photos (backup, emergency)
    mailbox: bool = False         # the organisation's cloud mailbox is on
    live_entry: str = ""          # who the running live map lets in: "approve" | "code" | "open"

    @property
    def fp_away(self):
        return self.fp_mode in ANYWHERE

    @property
    def fp_near(self):
        return not self.fp_away


@dataclass(frozen=True)
class Plan:
    purpose: str
    way: str
    ask: str = ""                 # a question to confirm before the step
    others: tuple = ()            # ((way id, why it was not chosen, or ""), ...)
    blocked: str = ""             # "" | "unsaved" | "no_layers": nothing can run until the user has done that


@dataclass
class Outcome:
    ok: bool
    way: str
    message: str = ""
    reason: str = ""              # a key of ways/failures.py
    ledger_id: str = ""
    widget: object = None         # the QR / link block for the receipt
    watch: object = None          # watch(tell) -> stop(): tell(reason) when it fails later, tell("") when it works again


@dataclass(frozen=True)
class Item:
    key: str                      # "<source>:<id>"
    source: str
    kind: str
    title: str
    who: str = ""
    since: str = ""               # UTC, ISO 8601
    project: str = ""             # path of the project file, "" when it belongs to the computer
    who_can: str = "file"
    reach: str = "unknown"
    stop: str = "none"
    detail: str = ""
    here: bool = True             # of the open project (or of no project)
    more: tuple = ()              # ((action id, button label), ...) besides the stop button


@dataclass(frozen=True)
class StopResult:
    ok: bool
    reach: str
    message: str
    cancelled: bool = False       # the user said no to the question: nothing was done, nothing is said
