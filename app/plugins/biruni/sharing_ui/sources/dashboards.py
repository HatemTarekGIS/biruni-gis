"""The live dashboard and its cards (lane B)."""
from .base import Source


class DashboardsSource(Source):
    name = "dashboards"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = DashboardsSource
