"""One kind of thing that is open or out, for the list "What is shared now".

A source reads its owner's own store or live panel and never imports the owner's module when it is not loaded (see
``loaded``). Listing changes nothing and asks the network nothing."""
import logging
import sys

from .. import words
from ..model import Item

_log = logging.getLogger("biruni.sharing")
_ROOT = __package__.rsplit(".", 2)[0]          # the plugin package


def loaded(module):
    """A module of the plugin when somebody already imported it, else None."""
    return sys.modules.get(f"{_ROOT}.{module}")


class Source:
    name = ""

    def items(self, plugin, ledger):
        """-> [Item]"""
        raise NotImplementedError

    def stop(self, plugin, item, parent=None, action=""):
        """Press the item's button (``action`` "") or one of item.more. -> StopResult, after ``check``."""
        raise NotImplementedError

    def check(self, plugin, item):
        """-> a model.REACH value: what is true now."""
        raise NotImplementedError

    def show(self, plugin, item):
        """Open the old panel on it."""
        raise NotImplementedError


def ask(parent, text):
    """The one question before a stop that cannot be undone, where the owner's own tool would not ask it."""
    from ..ways import confirm

    return confirm(parent, text)


def unreadable(source):
    return Item(key=f"{source.name}:unreadable", source=source.name, kind="unreadable", title=words.unreadable())


def collect(plugin, ledger, sources):
    """Every source's items, the open project's first. A source that fails gives one line saying so; the others still
    show."""
    out = []
    for source in sources:
        try:
            out += list(source.items(plugin, ledger))
        except Exception:  # noqa: BLE001 - one broken part never empties the list
            _log.exception("sharing: the part %s could not be read", source.name)
            out.append(unreadable(source))
    return sorted(out, key=lambda i: not i.here)
