"""Heights: what they are measured from, the geoid grids, and the difference at a place."""

ELLIPSOID, EGM96, EGM2008, RECEIVER, PHONE, NATIONAL, AS_GIVEN = (
    "ellipsoid", "egm96", "egm2008", "receiver", "phone", "national", "as given")


def undulation(lat, lon, model=EGM96):
    """Metres from the ellipsoid up to the geoid, or None when the grid is not on this computer."""
    raise NotImplementedError


def ensure_bundled():
    """Puts the EGM96 grid where the engine looks for grids. -> True when it is there"""
    raise NotImplementedError


def grids():
    """-> [{"model", "name", "size", "here", "url", "note"}]"""
    raise NotImplementedError


def kind_of(layer):
    """-> (one of the kinds above, a short text for the user)"""
    raise NotImplementedError


def install(plugin):
    """-> undo"""
    return None
