"""Photos, vehicles, one code per surveyor, the phone as GPS (lane B)."""
from .base import Source


class PhonesSource(Source):
    name = "phones"

    def items(self, plugin, ledger):
        return []      # lane B


SOURCE = PhonesSource
