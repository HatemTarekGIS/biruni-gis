"""Invisible left-to-right marks that keep an expression in reading order.

Two Arabic words with only signs between them, as in ``'شارع' || "اسم"``, are one right-to-left run for the Unicode
rules, so a text box draws them swapped with their quotes on the wrong sides. A mark after the closing quote ends the
run there. The marks are in the box only: they never reach the expression, a copy or a search.
"""
from . import text as tx

MARK = "‎"
LIMIT = 8000        # longer expressions are shown without marks: they are placed again at every key


def usable(plain):
    """False when the expression has such marks of its own: they could not be told apart."""
    return MARK not in plain and len(plain) <= LIMIT


def spots(plain):
    """Indexes in ``plain`` before which a mark belongs."""
    out, state, at = [], tx.NORMAL, 0
    for line in plain.split("\n"):
        found, state = tx.tokens(line, state)
        for k, (a, b, kind) in enumerate(found):
            closed = k < len(found) - 1 or state == tx.NORMAL
            if kind not in (tx.STRING, tx.FIELD) or not closed or b >= len(line) or not tx.has_rtl(line[a:b]):
                continue
            if line[b] != line[b - 1]:               # 'it''s' is one text, not two
                out.append(at + b)
        at += len(line) + 1
    return out


def strip(raw):
    return raw.replace(MARK, "")


def to_plain(raw, pos):
    """A position in the box (UTF-16) -> the position without the marks."""
    return pos - sum(1 for i in _marks16(raw) if i < pos)


def to_raw(raw, pos):
    """The other way; behind a mark that stands at the position."""
    for i in _marks16(raw):
        if i <= pos:
            pos += 1
        else:
            break
    return pos


def _marks16(raw):
    if MARK not in raw:
        return []
    out, at = [], 0
    for ch in raw:
        if ch == MARK:
            out.append(at)
        at += 2 if ord(ch) > 0xFFFF else 1
    return out
