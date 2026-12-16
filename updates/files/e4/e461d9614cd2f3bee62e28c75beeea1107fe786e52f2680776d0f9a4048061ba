"""Immutable descriptions. Subjects must survive the loss of the originating widget."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Row:
    key: str
    text: str = ""
    icon: str = ""
    cid: str = ""
    run: str = ""
    args: tuple = ()
    checked: bool | None = None
    reason: str = ""
    tip: str = ""
    native: str = ""
    submenu: str = ""
    children: tuple = ()


@dataclass(frozen=True)
class Section:
    title: str
    rows: tuple
    icon: str = ""
    folded: bool = False
    problem: bool = False


@dataclass(frozen=True)
class MenuSpec:
    sections: tuple
    header: object = None
    compact: bool = False
