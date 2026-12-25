"""Team rooms (lane B)."""
from .base import Source


class RoomsSource(Source):
    name = "rooms"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = RoomsSource
