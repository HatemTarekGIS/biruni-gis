"""Files that left (the ledger) (lane B)."""
from .base import Source


class FilesSource(Source):
    name = "files"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = FilesSource
