"""Conditions to expression text, and simple expression text back to conditions. No widgets here."""
from qgis.core import QgsExpression, QgsExpressionNodeBinaryOperator as Bin
from qgis.core import (QgsExpressionNodeColumnRef, QgsExpressionNodeFunction, QgsExpressionNodeInOperator,
                       QgsExpressionNodeLiteral)

from .spec import Condition, Group

_BO = Bin.BinaryOperator


def col(name):
    return QgsExpression.quotedColumnRef(name)


def literal(kind, value):
    """One value as expression text for a field of this kind. Raises ValueError for a value of the wrong shape."""
    if kind in ("int", "float"):
        x = float(value)
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError(value)
        return str(int(x)) if x == int(x) and abs(x) < 1e15 else format(x, ".15g")
    if kind == "date":
        text = str(value)[:10]
        if len(text) != 10 or text[4] != "-" or text[7] != "-":
            raise ValueError(value)
        return f"to_date({QgsExpression.quotedValue(text)})"
    if kind == "bool":
        return "true" if str(value).lower() in ("1", "true", "yes") else "false"
    return QgsExpression.quotedValue(str(value))


def like_pattern(text, before="", after=""):
    """A LIKE pattern that means the text itself: the wildcards and the escape character are escaped."""
    safe = "".join("\\" + c if c in "\\%_" else c for c in text)
    return QgsExpression.quotedValue(before + safe + after)


def condition_expression(c, kind):
    """Expression text of one condition, or "" when it is not complete or its values are not valid for the field."""
    if not c.complete():
        return ""
    f, v, op = col(c.field), c.values, c.op
    try:
        if op == "empty":
            return f"({f} IS NULL OR {f} = '')" if kind == "text" else f"{f} IS NULL"
        if op == "not_empty":
            return f"({f} IS NOT NULL AND {f} <> '')" if kind == "text" else f"{f} IS NOT NULL"
        if op == "one_of":
            return f"{f} IN ({', '.join(literal(kind, x) for x in v)})"
        if op == "contains":
            return f"{f} ILIKE {like_pattern(str(v[0]), '%', '%')}"
        if op == "starts_with":
            return f"{f} ILIKE {like_pattern(str(v[0]), '', '%')}"
        if op == "last_days":
            n = max(0, int(float(v[0])))
            return f"({f} >= now() - to_interval('{n} days') AND {f} <= now())"
        if op == "between":
            a, b = (literal(kind, x) for x in v[:2])
            if kind == "date":
                lo, hi = sorted(str(x)[:10] for x in v[:2])
                return (f"({f} >= {literal(kind, lo)} AND {f} < {literal(kind, hi)} + to_interval('1 day'))")
            if float(v[0]) > float(v[1]):
                a, b = b, a
            return f"({f} >= {a} AND {f} <= {b})"
        x = literal(kind, v[0])
        if op == "is":
            return f"to_date({f}) = {x}" if kind == "date" else f"{f} = {x}"
        if op == "is_not":
            return f"({f} IS NULL OR {f} <> {x})"
        if op == "after":               # a field with the time too: the hours of the day itself are not after it
            return f"to_date({f}) > {x}"
        if op == "gt":
            return f"{f} > {x}"
        if op in ("lt", "before"):
            return f"{f} < {x}"
    except (ValueError, TypeError):
        return ""
    return ""


def to_expression(group, kind_of):
    """Expression text of a whole tree ("" when no condition is complete). ``kind_of(field)`` gives the field's kind."""
    parts = []
    for item in group.items:
        if isinstance(item, Group):
            text = to_expression(item, kind_of)
            if text:
                parts.append(f"({text})" if len(item.complete_items()) > 1 else text)
        else:
            text = condition_expression(item, kind_of(item.field))
            if text:
                parts.append(text)
    return (" AND " if group.mode == "all" else " OR ").join(parts)


# ---- the way back ------------------------------------------------------------------------------------------------
class _No(Exception):
    pass


def _field(node, kind_of):
    if not isinstance(node, QgsExpressionNodeColumnRef):
        raise _No
    name = node.name()
    kind = kind_of(name)
    if kind is None:
        raise _No
    return name, kind


def _value(node, kind):
    if isinstance(node, QgsExpressionNodeLiteral):
        v = node.value()
        if v is None or v is False and kind != "bool":
            raise _No
        return v
    if isinstance(node, QgsExpressionNodeFunction) and _is_to_date(node):
        args = node.args().list() if node.args() else []
        if (args and isinstance(args[0], QgsExpressionNodeLiteral) and isinstance(args[0].value(), str)
                and all(_is_null(a) for a in args[1:])):      # the engine fills the unused parameters with NULL
            return args[0].value()
    raise _No


def _is_to_date(node):
    return isinstance(node, QgsExpressionNodeFunction) and QgsExpression.Functions()[node.fnIndex()].name() == "to_date"


def _is_null(node):
    return isinstance(node, QgsExpressionNodeLiteral) and node.value() is None


def _binary(node, op):
    return isinstance(node, Bin) and node.op() == op


def _unlike(pattern):
    """The text a LIKE pattern means, and whether it started and ended with %, undoing the escapes."""
    out, i = [], 0
    lead = pattern.startswith("%")
    trail = pattern.endswith("%") and not pattern.endswith("\\%")
    body = pattern[1 if lead else 0:len(pattern) - 1 if trail else len(pattern)]
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            out.append(body[i + 1])
            i += 2
        elif c in "%_":
            raise _No
        else:
            out.append(c)
            i += 1
    return "".join(out), lead, trail


def _compare(node, kind_of):
    """A comparison of a column with a value: one Condition, or raises _No."""
    if not isinstance(node, Bin):
        raise _No
    op, left, right = node.op(), node.opLeft(), node.opRight()
    if op in (_BO.boIs, _BO.boIsNot) and _is_null(right):
        name, kind = _field(left, kind_of)
        return Condition(name, "empty" if op == _BO.boIs else "not_empty", [])
    if op in (_BO.boEQ, _BO.boGT) and isinstance(left, QgsExpressionNodeFunction) and _is_to_date(left):
        args = left.args().list()
        name, kind = _field(args[0], kind_of)
        return Condition(name, "is" if op == _BO.boEQ else "after", [_value(right, "date")])
    name, kind = _field(left, kind_of)
    if op in (_BO.boILike, _BO.boLike) and kind == "text":
        text, lead, trail = _unlike(str(_value(right, kind)))
        if lead and trail:
            return Condition(name, "contains", [text])
        if trail and not lead:
            return Condition(name, "starts_with", [text])
        raise _No
    v = _value(right, kind)
    if kind == "date" and isinstance(right, QgsExpressionNodeFunction):
        table = {_BO.boLT: "before", _BO.boGT: "after"}
    else:
        table = {_BO.boEQ: "is", _BO.boLT: "lt", _BO.boGT: "gt"} if kind != "date" else {}
    if op not in table or (kind in ("text", "bool") and table[op] in ("lt", "gt")):
        raise _No
    return Condition(name, table[op], [v])


def _condition(node, kind_of):
    """A Condition for a node that is one of our own patterns, else raises _No."""
    if isinstance(node, QgsExpressionNodeInOperator):
        if node.isNotIn():
            raise _No
        name, kind = _field(node.node(), kind_of)
        return Condition(name, "one_of", [_value(n, kind) for n in node.list().list()])
    if _binary(node, _BO.boOr):
        a, b = node.opLeft(), node.opRight()
        if _binary(a, _BO.boIs) and _is_null(a.opRight()) and isinstance(b, Bin):
            name, kind = _field(a.opLeft(), kind_of)
            if b.op() == _BO.boNE:
                if _field(b.opLeft(), kind_of)[0] != name:
                    raise _No
                return Condition(name, "is_not", [_value(b.opRight(), kind)])
            if b.op() == _BO.boEQ and kind == "text" and _field(b.opLeft(), kind_of)[0] == name:
                if _value(b.opRight(), kind) == "":
                    return Condition(name, "empty", [])
        raise _No
    if _binary(node, _BO.boAnd):
        a, b = node.opLeft(), node.opRight()
        if (_binary(a, _BO.boGE) and _binary(b, _BO.boLE)) or (_binary(a, _BO.boGE) and _binary(b, _BO.boLT)):
            name, kind = _field(a.opLeft(), kind_of)
            if _field(b.opLeft(), kind_of)[0] != name:
                raise _No
            if kind == "date":
                hi = b.opRight()
                if not (isinstance(hi, Bin) and hi.op() == _BO.boPlus):
                    raise _No
                return Condition(name, "between", [_value(a.opRight(), kind), _value(hi.opLeft(), kind)])
            if kind in ("int", "float") and _binary(b, _BO.boLE):
                return Condition(name, "between", [_value(a.opRight(), kind), _value(b.opRight(), kind)])
            raise _No
        if _binary(a, _BO.boIsNot) and _is_null(a.opRight()) and _binary(b, _BO.boNE):
            name, kind = _field(a.opLeft(), kind_of)
            if kind == "text" and _field(b.opLeft(), kind_of)[0] == name and _value(b.opRight(), kind) == "":
                return Condition(name, "not_empty", [])
        raise _No
    return _compare(node, kind_of)


def _tree(node, kind_of, depth):
    for op, mode in ((_BO.boAnd, "all"), (_BO.boOr, "any")):
        if _binary(node, op):
            items = []
            for part in _flatten(node, op, kind_of):
                try:
                    items.append(_condition(part, kind_of))
                except _No:
                    if depth or not (_binary(part, _BO.boAnd) or _binary(part, _BO.boOr)):
                        raise
                    items.append(_tree(part, kind_of, depth + 1))
            return Group(mode, items)
    return Group("all", [_condition(node, kind_of)])


def _flatten(node, op, kind_of):
    if not _binary(node, op):
        return [node]
    try:
        _condition(node, kind_of)       # a pattern that is one condition (between, empty...) stays whole
        return [node]
    except _No:
        return _flatten(node.opLeft(), op, kind_of) + _flatten(node.opRight(), op, kind_of)


def parse(text, kind_of):
    """A Group for expression text made of simple conditions (what ``to_expression`` writes), else None.
    ``kind_of(field)`` gives the kind of a field, or None when it does not exist."""
    e = QgsExpression(text)
    if not text.strip() or e.hasParserError() or e.rootNode() is None:
        return None
    try:
        return _tree(e.rootNode(), kind_of, 0)
    except (_No, AttributeError, IndexError, TypeError):
        return None
