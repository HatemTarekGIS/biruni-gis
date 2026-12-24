"""Which data credits a set of layers asks for, shared by Map Studio and the map doctor.

A provider is known by the host of its web address, never by a word in a file or layer name: «cartografia_lotes» is
not CARTO and a folder «Google Drive» is not Google. Local files are credited from their rights metadata (Biruni's
downloads carry it)."""
import re
from urllib.parse import unquote

# (pattern on the host of a web address, the credit)
_HOSTS = [
    (r"(^|\.)(openstreetmap\.(org|fr|de)|osm\.org|osm\.ch)$|overpass", "© OpenStreetMap contributors"),
    (r"(^|\.)opentopomap\.org$", "© OpenTopoMap (CC-BY-SA)"),
    (r"(^|\.)(arcgisonline\.com|arcgis\.com|esri\.com)$", "Esri, Maxar, Earthstar Geographics"),
    (r"^(mts?\d*|khms?\d*|maps)\.google(apis)?\.|(^|\.)maps\.googleapis\.com$", "Map data © Google"),
    (r"(^|\.)eox\.at$|sentinel|dataspace\.copernicus", "Contains modified Copernicus Sentinel data"),
    (r"(^|\.)mapbox\.com$", "© Mapbox © OpenStreetMap"),
    (r"(^|\.)(cartocdn\.com|carto\.com)$", "© CARTO © OpenStreetMap contributors"),
    (r"overturemaps", "Overture Maps Foundation"),
    (r"worldcover", "ESA WorldCover"),
    (r"(^|\.)geoboundaries\.org$", "geoBoundaries (CC BY 4.0)"),
    (r"opentopography|copernicus-dem", "Copernicus DEM / OpenTopography"),
    (r"naturalearth", "Natural Earth"),
]
# names that nobody writes by accident, and the world map Biruni carries
_LOCAL = [
    (r"(?<![a-z])openstreetmap(?![a-z])", "© OpenStreetMap contributors"),
    (r"(?<![a-z])natural[_ ]?earth(?![a-z])|resources[/\\]data[/\\]world\.gpkg", "Natural Earth"),
]
BRANDS = ("openstreetmap", "opentopomap", "esri", "google", "copernicus", "mapbox", "carto", "overture",
          "worldcover", "geoboundaries", "natural earth", "airbus")


def brands(text):
    """The providers a text names, as whole words (OSM counts as OpenStreetMap)."""
    low = re.sub(r"(?<![a-z])osm(?![a-z])", "openstreetmap", str(text or "").lower())
    return {b for b in BRANDS if re.search(rf"(?<![a-z]){b}(?![a-z])", low)}


def _from_source(layer):
    source = unquote(layer.source())
    hosts = [h.lower() for h in re.findall(r"https?://([^/\s'\"?#&:|]+)", source)]
    out = [credit for pattern, credit in _HOSTS if any(re.search(pattern, h) for h in hosts)]
    if not hosts:
        hay = f"{source} {layer.name()}".lower()
        out += [credit for pattern, credit in _LOCAL if re.search(pattern, hay)]
    return out


def credits(layers):
    """Data credits found in the layers, in order, unique."""
    out = []

    def add(text):
        text = (text or "").strip()
        if not text or text in out:
            return
        # the same source said twice (our rule and the provider's own attribution) is credited once
        named = brands(text)
        if named and any(named <= brands(o) for o in out):
            return
        out.append(text)

    for lyr in layers:
        for credit in _from_source(lyr):
            add(credit)
        try:
            add(lyr.serverProperties().attribution())
        except Exception:  # noqa: BLE001
            pass
        for r in lyr.metadata().rights() or []:
            add(r)
    return out


def missing(credit_list, written):
    """The credits the text ``written`` (all labels of the page) does not give. A credit is given when its own words
    are there, or every provider it names; any other «©» on the page does not count."""
    low, named = written.lower(), brands(written)
    return [c for c in credit_list if c.lower() not in low and not (brands(c) and brands(c) <= named)]
