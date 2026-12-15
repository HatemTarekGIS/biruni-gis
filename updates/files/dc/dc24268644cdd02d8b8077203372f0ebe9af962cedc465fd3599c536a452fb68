"""One-sentence tooltips for ribbon buttons that have no ``tip`` of their own in the command catalogue.

The ribbon shows ``Command.tip`` when a command has one, otherwise the sentence here (English; translated by tr()).
Keep each one short: what the button does, and what leaves the computer when that matters."""

TIPS = {
    "add_data": "Drop files, folders or web addresses; each is recognised and shown as a card before you add it.",
    "smart_table": "Finds the coordinate columns by itself (degrees, DMS, UTM, map links, WKT) and makes a point layer.",
    "open_arcgis": "Opens .aprx, .mapx, .lyrx, .pagx, .mxd and map packages; shows what could not be converted.",
    "import_kml": "Opens a KML or KMZ file with its colours; nothing is added when the file has no features.",
    "migrate_scan": "Checks your ArcGIS folders and reports what opens fully, what changes and what is missing.",
    "run_arcpy": "Runs an arcpy script here without ArcGIS. Only run scripts you trust: they run with your rights.",
    "arcgis_services": "Browse ArcGIS Server, Portal or ArcGIS Online, add layers to the map or take them offline.",
    "arcgis_sync": "Sends the edits you made on an offline copy back to the service and brings in others' changes.",
    "arcgis_signin": "Signs the service layers of this project in again; accounts that need it open the browser.",
    "osm_download": "OpenStreetMap data (ODbL licence). The area you draw is sent to a public server.",
    "overture": "Overture Maps data (ODbL or CDLA licence). The area you draw is sent to a public server.",
    "s2_download": "The clearest recent Sentinel-2 image of the area (free Copernicus data), true colour, false colour "
                   "or NDVI.",
    "dem_download": "Copernicus 30 m surface elevation (free, with attribution), cut to your area; trees and buildings "
                    "are included.",
    "landcover_download": "ESA WorldCover 10 m land cover of the area with the area of each class (CC BY 4.0).",
    "boundaries_download": "Administrative boundaries of a country from geoBoundaries; the licence of each level is "
                           "stored in the layer.",
    "cadastre_lookup": "Official cadastre services of France, the Netherlands, Spain, Italy and Poland only.",
}


def tip_for(cmd):
    """The tooltip sentence of a command (English), or ''."""
    return getattr(cmd, "tip", None) or TIPS.get(getattr(cmd, "id", ""), "")
