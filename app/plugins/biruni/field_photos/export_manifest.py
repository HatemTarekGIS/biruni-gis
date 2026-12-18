"""The set manifest a phone seals into each part of an export file, read when the office imports the file.

Seam only for now (package P0): the page side is page_export.py, the import branch in bundle.import_bundle comes with
the export package. The signatures below are final. A manifest is only ever opened by an import of a file; one posted
over a live link is refused like any other item that is not a photo.
"""


def clean(payload):
    """The checked manifest (a dict) from a sealed payload that starts with b"BXM1", or None when it fails any bound."""
    return None


def take(store, meta, payload, folder):
    """Record one manifest in the store's folder; the result says what was taken ({} when nothing was)."""
    return {}


def status(store, folder, set_ids):
    """For each set id, which parts arrived, which are missing and how many items are at the office: [] for none."""
    return []
