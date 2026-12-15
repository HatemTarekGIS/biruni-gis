"""Attribution and licence text kept inside the layers that the open data tools download.

The text is written into the layer metadata (rights, licences, link) so it travels with the layer in the
project and, for files, in the GeoPackage or the .qmd next to the file. ODbL and CC BY ask the user of the data to
credit the source: with the credit in the layer, a map or a report can read it from there.
"""
import json

from qgis.core import QgsAbstractMetadataBase, QgsLayerMetadata, QgsProcessingUtils, QgsVectorLayer

OSM = {"attribution": "© OpenStreetMap contributors", "licence": "Open Database License (ODbL) 1.0",
       "url": "https://www.openstreetmap.org/copyright", "source": "OpenStreetMap (Overpass API)"}
OVERTURE = {"attribution": "© Overture Maps Foundation and its sources",
            "licence": "ODbL 1.0 or CDLA Permissive 2.0 - see the source field of each feature",
            "url": "https://docs.overturemaps.org/attribution/", "source": "Overture Maps"}
COPERNICUS_DEM = {"attribution": "© DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018, provided "
                                 "under COPERNICUS by the European Union and ESA; all rights reserved",
                  "licence": "Copernicus DEM GLO-30 licence (free, with attribution)",
                  "url": "https://spacedata.copernicus.eu/collections/copernicus-digital-elevation-model",
                  "source": "Copernicus DEM GLO-30"}
SENTINEL2 = {"attribution": "Contains modified Copernicus Sentinel data", "licence": "Copernicus Sentinel data terms "
             "(free, with attribution)", "url": "https://sentinels.copernicus.eu/web/sentinel/terms-and-conditions",
             "source": "Sentinel-2 L2A (Earth Search by Element 84)"}
WORLDCOVER = {"attribution": "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data",
              "licence": "CC BY 4.0", "url": "https://esa-worldcover.org/en/data-access",
              "source": "ESA WorldCover 10 m 2021 v200"}


def boundaries_rights(info, iso=""):
    """Rights of a geoBoundaries layer from what the API returned (the licence differs per country and level)."""
    licence = (info.get("boundaryLicense") or "").strip()
    detail = (info.get("licenseDetail") or "").strip()
    source = (info.get("boundarySource") or "").strip()
    name = f"geoBoundaries {info.get('boundaryISO') or iso} {info.get('boundaryType') or ''}".strip()
    return {"attribution": ("© " + source + " via geoBoundaries").strip() if source else "geoBoundaries",
            "licence": (licence + (f" ({detail})" if detail and detail.lower() not in licence.lower() else "")).strip()
            or "see geoboundaries.org",
            "url": info.get("licenseSource") or info.get("boundarySourceURL") or "https://www.geoboundaries.org",
            "source": name}


def stamp(layer, attribution, licence, url="", source=""):
    """Write the credit into a layer's metadata (keeps what is already there)."""
    md = QgsLayerMetadata(layer.metadata())
    md.setRights([attribution] if attribution else [])
    md.setLicenses([licence] if licence else [])
    if url:
        md.setLinks([QgsAbstractMetadataBase.Link(source or "Source", "WWW:LINK", url)])
    layer.setMetadata(md)
    return layer


def save_default(layer):
    """Keep the layer's metadata with its file (inside a GeoPackage, or in a .qmd next to the file), so that the
    layer carries its credit when it is opened later. A GeoPackage layer opened without a table name is saved
    under the name of its first table."""
    src = layer.source()
    provider = layer.dataProvider()
    if layer.providerType() == "ogr" and "|" not in src and provider is not None:
        subs = provider.subLayers()
        parts = subs[0].split("!!::!!") if subs else []
        if len(parts) > 1 and parts[1]:
            named = QgsVectorLayer(f"{src}|layername={parts[1]}", "metadata", "ogr")
            if named.isValid():
                named.setMetadata(layer.metadata())
                return named.saveDefaultMetadata()
    return layer.saveDefaultMetadata()


def rights_of(layer):
    """(attribution, licence) written by stamp(), or ("", "")."""
    md = layer.metadata()
    rights, lic = md.rights(), md.licenses()
    return (rights[0] if rights else ""), (lic[0] if lic else "")


def overture_sources(value):
    """The per-feature 'sources' cell of an Overture file -> 'dataset; dataset' (None when not given)."""
    if value in (None, ""):
        return None
    data = value
    if isinstance(value, str):
        try:
            data = json.loads(value)
        except ValueError:
            return value[:200]
    if isinstance(data, dict):
        data = [data]
    names = []
    for s in data if isinstance(data, (list, tuple)) else []:
        n = (s.get("dataset") if isinstance(s, dict) else str(s)) or ""
        if n and n not in names:
            names.append(n)
    return "; ".join(names) or None


class RightsMixin:
    """Put before BiruniAlgorithm: `self.credit(dest, OSM)` in processAlgorithm, the layers get their credit when
    the algorithm finishes (also for temporary layers and for files)."""

    def credit(self, dest, rights):
        if not hasattr(self, "_credits"):
            self._credits = {}
        if isinstance(dest, str) and dest:
            self._credits[dest] = dict(rights)

    def postProcessAlgorithm(self, context, feedback):  # noqa: N802
        for dest, info in getattr(self, "_credits", {}).items():
            try:
                layer = QgsProcessingUtils.mapLayerFromString(dest, context)
                if layer is None:
                    continue
                stamp(layer, info.get("attribution", ""), info.get("licence", ""), info.get("url", ""),
                      info.get("source", ""))
                save_default(layer)  # files: kept in the GeoPackage / next to the file
            except Exception as e:  # noqa: BLE001 - the credit must never break a finished download
                if feedback is not None:
                    feedback.pushDebugInfo(str(e))
        return {}
