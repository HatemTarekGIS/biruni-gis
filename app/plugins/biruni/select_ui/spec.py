"""What the Select window asks for, as plain data (JSON-able): a tree of conditions and an optional location part."""
from dataclasses import dataclass, field as dfield

RELATIONS = ("intersect", "inside", "contain", "touch", "near", "apart")
BEHAVIORS = ("new", "add", "remove", "common")
MODES = ("all", "any")

OPS_BY_KIND = {
    "text": ("is", "is_not", "one_of", "contains", "starts_with", "empty", "not_empty"),
    "int": ("is", "is_not", "gt", "lt", "between", "empty", "not_empty"),
    "float": ("is", "is_not", "gt", "lt", "between", "empty", "not_empty"),
    "date": ("is", "before", "after", "between", "last_days", "empty", "not_empty"),
    "bool": ("is", "empty", "not_empty"),
    "other": ("empty", "not_empty"),
}
NO_VALUE = ("empty", "not_empty")
TWO_VALUES = ("between",)


def ops_for(kind):
    return OPS_BY_KIND.get(kind, OPS_BY_KIND["other"])


def value_count(op):
    return 0 if op in NO_VALUE else 2 if op in TWO_VALUES else 1


@dataclass
class Condition:
    field: str = ""
    op: str = "is"
    values: list = dfield(default_factory=list)      # text, numbers or ISO dates; one_of keeps all of them

    def to_dict(self):
        return {"field": self.field, "op": self.op, "values": list(self.values)}

    @staticmethod
    def from_dict(d):
        return Condition(str(d.get("field", "")), str(d.get("op", "is")), list(d.get("values") or []))

    def complete(self):
        """A condition that says something: it has a field and every value its operator needs."""
        if not self.field:
            return False
        if self.op == "one_of":
            return bool(self.values)
        n = value_count(self.op)
        return len(self.values) >= n and all(str(v) != "" for v in self.values[:n])


@dataclass
class Group:
    mode: str = "all"
    items: list = dfield(default_factory=list)       # Condition or Group (one level of nesting)

    def to_dict(self):
        return {"mode": self.mode, "items": [i.to_dict() if isinstance(i, Condition) else dict(i.to_dict(), group=True)
                                             for i in self.items]}

    @staticmethod
    def from_dict(d, depth=0):
        items = []
        for i in d.get("items", []):
            if i.get("group") and depth < 1:
                items.append(Group.from_dict(i, depth + 1))
            elif not i.get("group"):
                items.append(Condition.from_dict(i))
        return Group("any" if d.get("mode") == "any" else "all", items)

    def complete_items(self):
        out = []
        for i in self.items:
            if isinstance(i, Group):
                if i.complete_items():
                    out.append(i)
            elif i.complete():
                out.append(i)
        return out

    def count(self):
        """How many complete conditions are in the tree."""
        return sum(i.count() if isinstance(i, Group) else 1 for i in self.complete_items())


@dataclass
class Spec:
    target: str = ""
    data: Group = dfield(default_factory=Group)
    expression: str = ""                            # custom text: replaces the tree when it is not empty
    location: bool = False
    relation: str = "intersect"
    reference: str = ""
    only_selected: bool = False
    in_view: bool = False
    distance: float = 50.0
    behavior: str = "new"

    def to_dict(self):
        return {"target": self.target, "data": self.data.to_dict(), "expression": self.expression,
                "location": self.location, "relation": self.relation, "reference": self.reference,
                "only_selected": self.only_selected, "in_view": self.in_view, "distance": self.distance,
                "behavior": self.behavior}

    @staticmethod
    def from_dict(d):
        rel = d.get("relation") if d.get("relation") in RELATIONS else "intersect"
        beh = d.get("behavior") if d.get("behavior") in BEHAVIORS else "new"
        try:
            dist = max(0.0, float(d.get("distance", 50.0)))
        except (TypeError, ValueError):
            dist = 50.0
        return Spec(str(d.get("target", "")), Group.from_dict(d.get("data") or {}), str(d.get("expression", "")),
                    bool(d.get("location")), rel, str(d.get("reference", "")), bool(d.get("only_selected")),
                    bool(d.get("in_view")), dist, beh)

    def has_data(self):
        return bool(self.expression.strip()) or self.data.count() > 0
