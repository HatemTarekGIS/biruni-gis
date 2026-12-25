"""What the window says: one question or one value as plain words. No widgets.

Everything that comes from the copy or from the file (a value, a feature's label, a person's name, a column's name)
goes through ``clean``: control and direction-override characters are shown as marks, long values are cut, and long
runs get a break point so they never widen a window. The labels that show these texts are plain text."""
import unicodedata
from datetime import datetime

from ...i18n import format_number, is_rtl, tr
from ...ui_kit import fmt
from .. import model, values

FSI, PDI = "\u2068", "\u2069"
MAX_TEXT = 160                     # characters of one value shown
MAX_NAME = 80
_KEEP = {"\u200c", "\u200d"}       # joiners: part of ordinary Persian and Arabic words
_RUN = 28                          # characters without a space before a break point is added


def clean(text, limit=MAX_TEXT):
    """``text`` safe to show: one line, hidden characters written out, cut at ``limit``."""
    text = str(text)
    total = len(text)
    cut = total > limit
    if cut:
        text = text[:limit]
    out, run = [], 0
    for ch in text:
        if ch in "\r\n\t\u2028\u2029":
            ch = " "
        elif ch not in _KEEP and unicodedata.category(ch) in ("Cc", "Cf", "Co", "Cs", "Cn"):
            ch = f"[U+{ord(ch):04X}]"
        out.append(ch)
        run = 0 if ch.isspace() else run + len(ch)
        if run >= _RUN:
            out.append("\u200b")
            run = 0
    shown = "".join(out)
    if cut:
        shown += "… " + tr("(characters: {n})").format(n=fmt.isolate(format_number(total, 0)))
    return shown


def directed(text):
    """In a right-to-left language each line is marked so: a line made only of names, numbers and marks would else
    be laid out from the left."""
    if not text or not is_rtl():
        return text
    return "\n".join("\u200f" + line for line in str(text).split("\n"))


def name(text, limit=MAX_NAME):
    """A name (a feature, a column, a person, a file), kept apart from the words around it."""
    return FSI + clean(text, limit) + PDI


def quoted(text):
    """``text`` between the quotation marks of the interface language."""
    return tr("“{text}”").format(text=text)


def column(field, names=None):
    """A column by its alias, between quotation marks."""
    return quoted(name((names or {}).get(field) or field))


def count(n):
    return fmt.isolate(fmt.count(n))


def when(text):
    """A date or date and time as it is said in the interface language; other text as it is."""
    text = str(text or "")
    if len(text) > 16 and text.endswith("Z"):            # the Diwan's log is in UTC: said in this computer's time
        try:
            text = datetime.fromisoformat(text).astimezone().isoformat()
        except (ValueError, OverflowError, OSError):
            pass
    if len(text) >= 10 and text[4:5] == "-" and text[7:8] == "-":
        shown = fmt.date(text[:10])
        clock = text[11:16] if len(text) >= 16 and text[13:14] == ":" else ""
        return FSI + shown + PDI + (" " + fmt.isolate(clock) if clock else "")
    return clean(text, MAX_NAME)


def _number(v):
    """Not rounded: a change in the last decimal must be seen. Whole numbers carry no separators (they may be ids)."""
    if isinstance(v, int):
        return str(v)
    if v != v or v in (float("inf"), float("-inf")):
        return str(v)
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return format(v, ".15g")


def value(v, kind=""):
    """One stored value as text. ``kind``: the column's kind (model.INT ...), "" when unknown."""
    if values.empty(v):
        return tr("(empty)")
    if isinstance(v, bool):
        return tr("Yes") if v else tr("No")
    if isinstance(v, (int, float)):
        if kind == model.BOOL and v in (0, 1):
            return tr("Yes") if v else tr("No")
        return fmt.isolate(_number(v))
    if isinstance(v, (bytes, bytearray)):
        return tr("Binary data, bytes: {n}").format(n=count(len(v)))
    if isinstance(v, model.Stamp):
        if v.kind == "time":
            return fmt.isolate(clean(v.text[:8], 20))
        return when(v.text.replace("T", " "))
    return FSI + clean(v) + PDI


def kind_of(schema, field):
    f = schema.field(field) if schema is not None and field else None
    return f.kind if f is not None else ""


def changed_columns(one, two, schema=None):
    """The columns whose values differ between two States (either may be None)."""
    a = one.a if isinstance(one, model.State) else {}
    b = two.a if isinstance(two, model.State) else {}
    out = []
    for n in list(a) + [n for n in b if n not in a]:
        x, y = a.get(n), b.get(n)
        if not values.same(x, y, kind_of(schema, n) or model.TEXT, 0):
            out.append(n)
    return out


def changes(old, new, names=None, schema=None, limit=4):
    """What turns ``old`` into ``new`` (two States), one line per column, then the shape."""
    lines = []
    fields = changed_columns(old, new, schema)
    for n in fields[:limit]:
        kind = kind_of(schema, n)
        lines.append(tr("{field}: from {old} to {new}").format(
            field=column(n, names), old=value(old.a.get(n) if isinstance(old, model.State) else None, kind),
            new=value(new.a.get(n) if isinstance(new, model.State) else None, kind)))
    if len(fields) > limit:
        lines.append(tr("Other columns that changed: {n}").format(n=count(len(fields) - limit)))
    if isinstance(old, model.State) and isinstance(new, model.State) and old.g != new.g:
        lines.append(tr("The shape changed."))
    return lines


def contents(state, names=None, schema=None, limit=3):
    """The first filled values of a feature, to recognise a new or a deleted one."""
    if not isinstance(state, model.State):
        return []
    out = []
    for n, v in state.a.items():
        if values.empty(v) or isinstance(v, (bytes, bytearray)):
            continue
        out.append(tr("{field}: {value}").format(field=column(n, names), value=value(v, kind_of(schema, n))))
        if len(out) >= limit:
            break
    return out


def side_labels(row):
    """(here, in the copy, when the copy was made) for this row's road: a room says it differently."""
    if row.note == "overwritten":
        return tr("There now"), tr("Yours"), tr("Before")
    if row.note == "room":
        return tr("Now in the room"), tr("Yours"), tr("Before")
    return tr("Here"), tr("In the copy"), tr("When the copy was made")


def sides(row, schema=None):
    """[(label, value text)] of a question about one column; [] for the others."""
    if not row.field or row.kind == model.NEW_COLUMN:
        return []
    here, there, before = side_labels(row)
    kind = kind_of(schema, row.field)
    out = [(here, value(row.ours, kind)), (there, value(row.theirs, "" if row.kind == model.UNREADABLE else kind))]
    if row.kind != model.NO_BASE and row.base is not None:
        out.append((before, value(row.base, kind)))
    return out


def who_line(row):
    if not row.who and not row.when:
        return ""
    if row.note in ("room", "overwritten"):
        return tr("Changed by {who}").format(who=name(row.who)) if row.who else ""
    if row.who and row.when:
        return tr("Changed here by {who}, {when}").format(who=name(row.who), when=when(row.when))
    if row.who:
        return tr("Changed here by {who}").format(who=name(row.who))
    return tr("Changed here, {when}").format(when=when(row.when))


def _tie_line(row):
    if not row.tie:
        return ""
    if str(row.tie).startswith("split:"):
        note = str(row.note or "")
        if note.startswith("parts:") and note[6:].isdigit():
            return tr("Divided in the copy into parts: {n}. They are taken together or not at all.").format(
                n=count(int(note[6:])))
        return tr("This feature was divided in the copy. Its parts are taken together or not at all.")
    if str(row.tie).startswith("join:"):
        return tr("These features were joined in the copy. They are taken together or not at all.")
    return tr("These features are taken together or not at all.")


def _choices(row, theirs, ours, later=None):
    """[(choice, label)]: at most three; a question whose only choice is "ours" is information: no button."""
    offered = tuple(row.choices or (model.OURS, model.THEIRS))
    if model.THEIRS not in offered and model.JOIN not in offered:
        return []
    out = []
    if model.THEIRS in offered:
        out.append((model.THEIRS, theirs))
    if model.OURS in offered:
        out.append((model.OURS, ours))
    if model.JOIN in offered:
        out.append((model.JOIN, tr("Join both")))
    if len(out) < 3:
        out.append((model.LATER, later or tr("Decide later")))
    return out


def question(row, names=None, schema=None):
    """(title, detail, [(choice, label)]) of one plan.Row."""
    if row.note == "said":       # the host wrote the words itself (the Diwan's branches, the team room)
        return row.label, "\n".join(row.ours or ()), list(row.choices)
    feature = name(row.label)
    field = column(row.field, names) if row.field else ""
    take, keep = tr("Take the copy's"), tr("Keep what is here")
    detail = []
    kind = row.kind
    state = isinstance(row.theirs, model.State) or isinstance(row.ours, model.State)

    if row.note == "overwritten":
        who = name(row.who) if row.who else tr("another member")
        title = tr("You and {name} changed the same thing. {name}'s is there now; yours is kept here.").format(name=who)
        title = tr("{feature}: {text}").format(feature=feature, text=title) if row.label else title
        offered = tuple(row.choices or ())
        out = [(model.THEIRS, tr("Put mine back")), (model.OURS, tr("Keep what is there now"))]
        if model.JOIN in offered:
            out.append((model.JOIN, tr("Join both")))
        lines = [tr("{field}: {value}").format(field=a, value=b) for a, b in sides(row, schema)]
        return title, "\n".join(lines), out

    if row.note == "room":
        if row.field:
            title = tr("{feature}: {field} was changed by you and in the room.").format(feature=feature, field=field)
        else:
            title = tr("{feature}: the shape was changed by you and in the room.").format(feature=feature)
        lines = [tr("{field}: {value}").format(field=a, value=b) for a, b in sides(row, schema)]
        return title, "\n".join(lines), _choices(row, tr("Put mine back"), tr("Keep what is there now"))

    if kind == model.NEW_COLUMN:
        title = tr("The copy has a new column {field} with values in this many features: {n}.").format(
            field=field, n=count(row.theirs or 0))
        return title, tr("If it is left open, the column is not added."), _choices(
            row, tr("Add the column"), tr("Leave it out"))
    if kind == model.NOT_IN_COPY:
        title = tr("{feature} is not in the copy.").format(feature=feature)
        return title, "\n".join(contents(row.base or row.ours, names, schema)), _choices(
            row, tr("Delete it here"), tr("Keep it here"))
    if kind == model.GONE_THERE:
        title = tr("{feature} was deleted in the copy and changed here.").format(feature=feature)
        lines = changes(row.base, row.ours, names, schema) if isinstance(row.base, model.State) else []
        choices = _choices(row, tr("Delete it here"), tr("Keep it here"))
    elif kind == model.TWIN:
        title = tr("{feature}: in the copy it is on another row (cut and pasted, or a pasted copy whose original was "
                   "deleted). Is it still the same feature?").format(feature=feature)
        lines = changes(row.ours, row.theirs, names, schema)
        choices = [(model.THEIRS, tr("It is the same: take the change")), (model.OURS, keep)]
        if model.NEW in tuple(row.choices or ()):
            choices.append((model.NEW, tr("It is a new feature: add it")))
        choices.append((model.LATER, tr("Decide later")))
    elif kind == model.GONE_HERE:
        title = tr("{feature} was deleted here and changed in the copy.").format(feature=feature)
        lines = changes(row.base, row.theirs, names, schema) if isinstance(row.base, model.State) else []
        choices = _choices(row, tr("Bring the feature back"), tr("Leave it deleted"))
    elif kind in (model.FOUND_BY_LOOK, model.UNSURE) and state:
        if kind == model.FOUND_BY_LOOK:
            title = tr("{feature}: its id was not in the copy; it was found by its shape or its values.").format(
                feature=feature)
        else:
            title = tr("{feature}: it is not certain that this is the same feature as in the copy.").format(
                feature=feature)
        lines = changes(row.ours, row.theirs, names, schema)
        choices = _choices(row, take, keep)
    elif kind == model.FIELD:
        title = tr("{feature}: {field} was changed here and in the copy.").format(feature=feature, field=field)
        lines, choices = [], _choices(row, take, keep)
    elif kind == model.NO_BASE:
        if row.field:
            title = tr("{feature}: {field} differs.").format(feature=feature, field=field)
        else:
            title = tr("{feature}: the shape differs.").format(feature=feature)
        lines, choices = [], _choices(row, take, keep)
    elif kind == model.CORNERS:
        title = tr("{feature}: the shape was changed here and in the copy at the same points.").format(feature=feature)
        lines = [tr("The other points of both sides are joined whichever you choose.")]
        choices = _choices(row, take, keep)
    elif kind == model.SHAPE:
        title = tr("{feature}: the shape was changed here and in the copy.").format(feature=feature)
        why = {"parts": tr("The two sides do not have the same number of parts or rings."),
               "rings": tr("The two sides do not have the same number of parts or rings."),
               "invalid": tr("Joining the two would not give a valid shape.")}.get(row.note)
        lines, choices = [why] if why else [], _choices(row, take, keep)
    elif kind == model.ARCS:
        title = tr("{feature} has arcs. The copy's format has none.").format(feature=feature)
        lines = [tr("Taking the copy's shape turns the arcs into short lines.")]
        choices = _choices(row, take, keep)
    elif kind == model.HEIGHTS:
        choices = _choices(row, take, keep)
        if row.note == "new feature":
            title = tr("{feature} is new in the copy and has no heights.").format(feature=feature)
            choices = _choices(row, tr("Add it"), tr("Leave it out"))
        elif row.note == "cannot keep":
            title = tr("{feature}: this layer cannot keep the heights of the copy's shape.").format(feature=feature)
        else:
            title = tr("{feature}: the copy's shape has lost heights.").format(feature=feature)
        lines = []
    elif kind == model.NO_SHAPE:
        title = tr("{feature}: the copy has no shape for it.").format(feature=feature)
        lines, choices = [], _choices(row, tr("Remove the shape"), tr("Keep the shape here"))
    elif kind == model.PARTS:
        title = tr("{feature}: the copy's shape has several parts; this layer takes one.").format(feature=feature)
        lines, choices = [], _choices(row, take, keep)
    elif kind == model.OTHER_SYSTEM:
        title = tr("{feature}: the copy's shape is in another coordinate system and cannot be converted.").format(
            feature=feature)
        lines, choices = [], _choices(row, take, keep)
    elif kind == model.CHILD_OF_NEW:
        title = tr("{feature} belongs to a feature that is new in the copy, so it is not added.").format(feature=feature)
        lines, choices = [], _choices(row, take, keep)
    elif kind == model.NOT_ALLOWED:
        title = tr("{feature}: {field} does not accept the copy's value.").format(feature=feature, field=field)
        lines, choices = [], _choices(row, tr("Take it anyway"), keep)
    elif kind == model.UNREADABLE:
        number = kind_of(schema, row.field) in (model.INT, model.REAL)
        if row.note == "column gone":
            title = tr("{feature}: the column {field} is no longer here.").format(feature=feature, field=field)
        elif row.field and number:
            title = tr("{feature}: the copy holds {value} in {field}, which is a number column here.").format(
                feature=feature, value=quoted(value(row.theirs)), field=field)
        elif row.field:
            title = tr("{feature}: the copy's value in {field} cannot be stored here.").format(
                feature=feature, field=field)
        elif row.note == "another kind of shape":
            title = tr("{feature}: the copy's shape is of another kind.").format(feature=feature)
        else:
            title = tr("{feature}: the shape in the copy cannot be read.").format(feature=feature)
        lines, choices = [], _choices(row, take, keep)
    else:
        title = tr("{feature} needs your decision.").format(feature=feature)
        lines, choices = [], _choices(row, take, keep)

    if not choices:
        lines = lines + [tr("It cannot be taken from the copy. What is here stays.")]
    tie = _tie_line(row)
    detail = [tie] if tie else []
    detail += [tr("{field}: {value}").format(field=a, value=b) for a, b in sides(row, schema)]
    return title, "\n".join(detail + lines), choices


def group_title(group, names=None):
    """The heading of one kind of question ("like this")."""
    kind, field = group.kind, group.field
    if kind == "said":           # the host's own heading
        return field
    pattern = group.like.split("|", 2)[2] if group.like.count("|") >= 2 else ""
    f = column(field, names) if field else ""
    if pattern in ("room", "overwritten"):
        return tr("Your changes to {field}").format(field=f) if field else tr("Your changes to shapes")
    if kind == model.FIELD:
        title = tr("{field} was changed here and in the copy").format(field=f)
    elif kind == model.NO_BASE:
        title = tr("{field} differs").format(field=f) if field else tr("The shape differs")
    elif kind == model.CORNERS:
        title = tr("The same points were moved on both sides")
    elif kind == model.SHAPE:
        title = tr("The shape was changed on both sides")
    elif kind == model.ARCS:
        title = tr("Arcs would become short lines")
    elif kind == model.GONE_THERE:
        title = tr("Deleted in the copy, changed here")
    elif kind == model.GONE_HERE:
        title = tr("Deleted here, changed in the copy")
    elif kind == model.NOT_ALLOWED:
        title = tr("{field} does not accept the value").format(field=f)
    elif kind == model.UNREADABLE:
        title = tr("{field}: cannot be read").format(field=f) if field else tr("A shape that cannot be read")
    elif kind == model.HEIGHTS:
        title = tr("Heights")
    elif kind == model.PARTS:
        title = tr("Shapes with several parts")
    elif kind == model.NO_SHAPE:
        title = tr("Features without a shape in the copy")
    elif kind == model.NEW_COLUMN:
        title = tr("New column {field}").format(field=f)
    elif kind in (model.FOUND_BY_LOOK, model.UNSURE):
        title = tr("Features recognised without their id")
    elif kind == model.TWIN:
        title = tr("The same feature, or a pasted copy?")
    elif kind == model.OTHER_SYSTEM:
        title = tr("Another coordinate system")
    else:
        title = tr("Needs your decision")
    if field and kind in (model.FIELD, model.NO_BASE):
        if pattern == "ours-empty":
            title = tr("{title} (empty here)").format(title=title)
        elif pattern == "theirs-empty":
            title = tr("{title} (empty in the copy)").format(title=title)
    return title


def refused(error):
    """One sentence for a merge3.Refused."""
    shown = {k: name(v) for k, v in getattr(error, "values", {}).items()}
    text = tr(getattr(error, "text", str(error)))
    try:
        return text.format(**shown) if shown else clean(text, 400)
    except (KeyError, IndexError, ValueError):
        return clean(text, 400)
