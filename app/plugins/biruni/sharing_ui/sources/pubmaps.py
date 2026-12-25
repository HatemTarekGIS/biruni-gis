"""Published maps and published dashboards (lane B)."""
from .base import Source


class PubMapsSource(Source):
    name = "pubmaps"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = PubMapsSource
