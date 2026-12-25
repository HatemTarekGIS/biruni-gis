"""How many features a layer has, when the engine's own number cannot be trusted.

What was proved (QGIS 4.2.3, both engines): a GeoPackage table of 100,000 rows or more with a filter that is a plain
condition answers ``featureCount()`` with the whole table's stored number, whatever the filter leaves; unsaved edits
are added to that guess. A filter written as a whole SELECT, views, Shapefiles, SQLite, SpatiaLite, FlatGeobuf, file
geodatabases and tables of 99,999 rows or fewer are counted right.

``shown`` and ``certain`` read nothing and may be used on the window thread. ``exact``, ``count``, ``more_than`` and
``is_empty`` read features (about 1.5 seconds for a million, on a local file): for a task, a tool that reads the layer
anyway, or with a ``limit``.

Limits of both: a file that another program changed after the layer read it keeps its old stored number until the
layer is reloaded, and ``certain`` cannot know that without reading; ``exact`` counts what is there."""
from qgis.core import Qgis, QgsDataSourceUri, QgsFeatureRequest, QgsVectorLayer

GUESS_FROM = 100000          # the engine's own line: from here on it does not count a filtered GeoPackage
_CHECK = 5000


def shown(layer):
    """The number that may be shown without reading anything: ``layer.featureCount()``, or None for what is not a
    vector layer, an unknown number, a large filtered GeoPackage, and counts a server only estimates."""
    if not isinstance(layer, QgsVectorLayer) or not layer.isValid():
        return None
    n = layer.featureCount()                 # asked once: on a database this is the engine's whole work
    if n < 0:
        return None
    kind = layer.providerType()
    if kind == "ogr":
        subset = layer.subsetString().lstrip()
        if not subset or subset[:6].upper() == "SELECT":
            return n
        data = layer.dataProvider()
        # the provider's own number leaves unsaved edits out: it is the one the engine drew its line with
        return n if data.storageType() != "GPKG" or data.featureCount() < GUESS_FROM else None
    if kind in ("wfs", "oapif"):
        return None
    if kind == "postgres" and QgsDataSourceUri(layer.source()).useEstimatedMetadata():
        return None
    return n


def certain(layer):
    """Whether ``layer.featureCount()`` is the number of features the layer gives. Reads nothing."""
    return shown(layer) is not None


def _request():
    request = QgsFeatureRequest()
    request.setNoAttributes()
    request.setFlags(Qgis.FeatureRequestFlag.NoGeometry)
    return request


def of_source(source, feedback=None, limit=None):
    """Counted by reading a layer or a feature source (thread-safe for a source). ``limit``: stop there. None when
    ``feedback`` was cancelled."""
    request = _request()
    if limit is not None:
        request.setLimit(int(limit))
    n = 0
    for _feature in source.getFeatures(request):
        n += 1
        if feedback is not None and n % _CHECK == 0 and feedback.isCanceled():
            return None
    return n


def exact(layer, feedback=None, limit=None):
    """The features the layer gives now (filter and unsaved edits in), counted by reading them."""
    return of_source(layer, feedback, limit)


def count(layer, feedback=None):
    """The engine's number when it is certain, otherwise the features are read. Where reading is allowed."""
    n = shown(layer)
    return exact(layer, feedback) if n is None else n


def more_than(layer, n):
    """Whether the layer gives more than ``n`` features. Reads at most n + 1 of them, and only when the engine's
    number is not certain (a filter that leaves few rows of a very large table makes the file look through it)."""
    known = shown(layer)
    return (exact(layer, limit=n + 1) if known is None else known) > n


def is_empty(source):
    """Whether a layer or a processing source gives no feature at all. Reads at most one."""
    return of_source(source, limit=1) == 0
