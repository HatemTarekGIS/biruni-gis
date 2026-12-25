"""The panel "Share" (lane A). Object name "BiruniSharing"; pages home, door, plan, receipt, shared."""


class SharingDock:
    """A ui_kit.KitDock (lane A)."""


def open_dock(plugin, door="", purpose=""):
    """Open the panel: home, a door's page, a purpose's plan card, or with door "shared" the list. -> the dock."""
    raise NotImplementedError


def close_dock(plugin):
    raise NotImplementedError
