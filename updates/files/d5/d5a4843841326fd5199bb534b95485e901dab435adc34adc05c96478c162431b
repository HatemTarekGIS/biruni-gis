"""Excel out and back, values only (plan 3.3, section 6). A sheet carries no shapes: bringing it back never
changes one, and never deletes by default.

On the way out a text is written as text, so a value that begins with = + - or @ is not a formula. Binary columns
are left out."""
import datetime as dt

MAX_ROWS = 1_048_575


def write(out_path, names, rows, id_column="diwan_uid"):
    """``rows``: iterable of (uid, {column: model value}). -> [uid] written. ValueError when a sheet cannot hold
    them."""
    import openpyxl
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

    from .. import model

    book = openpyxl.Workbook(write_only=True)
    sheet = book.create_sheet("data")

    def cell(v):
        if isinstance(v, model.Stamp):
            try:
                if v.kind == "date":
                    return dt.date.fromisoformat(v.text)
                if v.kind == "time":
                    return dt.time.fromisoformat(v.text)
                stamp = dt.datetime.fromisoformat(v.text)
                if stamp.tzinfo is None and stamp.year >= 1900:
                    return stamp
            except ValueError:
                pass
            v = v.text
        if isinstance(v, bytes):
            return None
        if isinstance(v, int) and not isinstance(v, bool) and abs(v) >= 10 ** 15:
            v = str(v)                       # Excel keeps 15 digits: a longer number goes as text
        if isinstance(v, str):
            if len(v) > 32767 or ILLEGAL_CHARACTERS_RE.search(v):
                raise ValueError("a text that an Excel cell cannot hold")
            c = WriteOnlyCell(sheet, value=v)
            c.data_type = "s"
            return c
        return v

    sheet.append([cell(n) for n in list(names) + [id_column]])
    uids = []
    for uid, a in rows:
        if len(uids) >= MAX_ROWS:
            raise ValueError("more rows than an Excel sheet holds")
        sheet.append([cell(a.get(n)) for n in names] + [cell(uid)])
        uids.append(uid)
    book.save(out_path)
    return uids
