"""Copies that are out (merge3) (lane B)."""
from .base import Source


class CopiesSource(Source):
    name = "copies"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = CopiesSource
