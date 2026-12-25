"""See My Map (lane B)."""
from .base import Source


class LiveSource(Source):
    name = "live"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = LiveSource
