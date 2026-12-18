"""The camera direction a phone sends with a photo (`hd`), checked and turned into record fields on the office side.

Seam only for now (package P0): the page module is page_heading.py. The checks and the true-north fields arrive with
the heading package; the signatures below are final so server.clean_meta can call them already.
"""

# the record fields fields() may return, so clean_meta takes nothing else from it
AZ_KEYS = ("az_mag", "az_decl", "az_true", "az_method", "az_tilt", "az_acc", "az_lag", "az_model")


def clean_hd(v):
    """The checked `hd` record of a photo, or None when it is missing or fails any bound (never half of it)."""
    return None


def fields(hd, lat, lon, alt, t_ms):
    """The az_* record fields for a checked `hd`: {} when there is nothing to add. `alt` is metres or None, `t_ms` the
    time the photo was taken, in milliseconds."""
    return {}
