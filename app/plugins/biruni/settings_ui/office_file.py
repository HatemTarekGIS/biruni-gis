"""The office settings file: the portable rows with their values, by row id, never by settings key (lane C).

The file is built from rows only; nothing here may list the settings of the profile. An imported file is untrusted:
every value passes ``store.validate`` of its row, and nothing is applied before the user confirms.
"""


def collect():
    """-> {row id: value in force} of every portable row."""
    raise NotImplementedError


def write(path, name):
    """Writes the office file. ``name``: the office's name as typed. -> Summary"""
    raise NotImplementedError


def read(path):
    """Reads and checks a file without applying anything. -> Offer; ValueError with a message for the user."""
    raise NotImplementedError


def preview(offer):
    """-> [(row, before, after)]"""
    raise NotImplementedError


def apply(offer, ids):
    """Applies the rows with these ids through each row's store. -> Applied"""
    raise NotImplementedError


def undo_last():
    """Puts back what the last import changed. -> how many rows"""
    raise NotImplementedError


def office_value(row_id):
    """The value of the office file in force for this row, or None. ``store.default()`` asks it: it reads only,
    never raises and does not ask a store's default."""
    return None
