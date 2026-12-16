"""Days, hours and sizes for the Project windows. Dates go through ui_kit.fmt; an hour or a size is a number, so it
stays one left-to-right run inside Arabic text."""
import datetime as dt

from ..i18n import tr
from ..ui_kit import fmt


def day_title(day, today=None):
    """Today, Yesterday, or the date in the user's language."""
    today = today or dt.date.today()
    if day == today:
        return tr("Today")
    if day == today - dt.timedelta(days=1):
        return tr("Yesterday")
    return fmt.date(day)


def clock(moment):
    """14:32, as one run."""
    return fmt.isolate(moment.strftime("%H:%M"))


def moment_text(moment, today=None):
    """The day and the hour: Today 14:32, or 12 March 2026 14:32."""
    return f"{day_title(moment.date(), today)} {clock(moment)}"


def size_text(n):
    """4.2 MB."""
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return fmt.isolate(f"{fmt.number(value, 0 if unit == 'B' else 1)} {unit}")
        value /= 1024
    return ""
