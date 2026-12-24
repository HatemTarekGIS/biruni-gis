"""Windows about coordinate systems. ``choose`` and ``field`` are the only way Biruni asks for a system."""


def choose(parent=None, current=None, purpose="pick", layer=None, extent=None, extent_crs=None, filters=None):
    """Asks for a system. ``purpose``: "pick", "project", "define" or "convert". -> QgsCoordinateReferenceSystem, or None
    when it was cancelled"""
    raise NotImplementedError


def field(parent=None, current=None, **kw):
    """A small widget with a system and a button: ``crs()``, ``setCrs(crs)`` and the signal ``crsChanged(crs)``."""
    raise NotImplementedError
