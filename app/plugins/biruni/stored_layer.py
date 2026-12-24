"""A layer as it is stored, not as it is shown (review 12-24, L12-01, L12-02).

A filter hides features; it does not remove them. A tool that rewrites a table takes every stored row
(``unfiltered``); a tool that makes a copy to hand over asks which rows. Both stop at unsaved edits."""
import contextlib

from qgis.core import QgsDataProvider, QgsDataSourceUri, QgsProviderRegistry
from qgis.PyQt.QtCore import QUrl, QUrlQuery

from .i18n import tr


class UnsavedEdits(RuntimeError):
    """The layer has edits that are not saved yet: they are the user's to keep or drop, never the tool's."""


def has_filter(layer):
    return bool(hasattr(layer, "subsetString") and layer.subsetString())


def has_unsaved(layer):
    return bool(layer.isEditable() and layer.isModified())


def guard_rewrite(layer):
    if has_unsaved(layer):
        raise UnsavedEdits(tr("{name} has unsaved edits. Save or discard them first. Nothing was changed.").format(
            name=layer.name()))


def unfiltered_source(layer):
    """The layer's address without its filter ("" when this provider has no such address)."""
    provider = layer.providerType()
    if provider == "delimitedtext":
        url = QUrl.fromEncoded(layer.source().encode("utf-8"))
        query = QUrlQuery(url)
        query.removeAllQueryItems("subset")
        url.setQuery(query)
        return bytes(url.toEncoded()).decode("ascii")
    if provider == "ogr":
        reg = QgsProviderRegistry.instance()
        parts = dict(reg.decodeUri(provider, layer.source()) or {})
        parts.pop("subset", None)
        return reg.encodeUri(provider, parts)
    if provider in ("postgres", "spatialite", "mssql", "oracle", "hana"):
        uri = QgsDataSourceUri(layer.source())
        uri.setSql("")
        return uri.uri(False)
    return ""


@contextlib.contextmanager
def unfiltered(layer):
    """A second layer on the same data without the filter (``layer`` itself, when it has none), with its joins,
    virtual fields and names. The layer in the map keeps its filter, its selection and its edits.

    The twin gets a new address instead of ``setSubsetString("")``: on a GeoPackage that call reopens the shared
    connection, and the layer in the map then counts -1 features."""
    if not has_filter(layer):
        yield layer
        return
    twin = layer.clone()
    source = unfiltered_source(layer)
    if source:
        twin.setDataSource(source, layer.name(), layer.providerType(), QgsDataProvider.ProviderOptions())
    elif layer.providerType() == "memory":
        twin.setSubsetString("")          # a memory layer's clone owns its features
    if not twin.isValid() or twin.subsetString():
        raise RuntimeError(tr("The filter of {name} could not be lifted. Clear the filter and try again. Nothing was "
                              "changed.").format(name=layer.name()))
    try:
        yield twin
    finally:
        del twin


def stored_count(layer):
    """How many features are stored, whatever the filter shows."""
    with unfiltered(layer) as all_:
        return all_.featureCount()
