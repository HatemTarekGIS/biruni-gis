"""The picture-quality record a phone sends with a photo (`pq`), checked on the office side.

Seam only for now (package P0): the page module is page_quality.py. The checks and the labels arrive with the quality
package; the signatures below are final so server.clean_meta can call them already.
"""


def clean_pq(v):
    """The checked `pq` record of a photo, or None when it is missing or fails any bound (never half of it)."""
    return None


def label(code, tr):
    """The words for a verdict code, translated with `tr`; "" for a code that is not known."""
    return ""
