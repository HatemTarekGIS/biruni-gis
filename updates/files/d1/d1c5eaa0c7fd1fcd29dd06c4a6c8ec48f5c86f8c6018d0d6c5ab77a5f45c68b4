"""Defaults for Biruni layers. Leave explicit aliases and layouts alone."""
from qgis.core import QgsAttributeTableConfig, QgsProviderRegistry, QgsVectorLayer

from ..i18n import tr

LABELS = dict(photo_id="Photo number", photo="Photo", taken="Taken at", kind="Kind", note="Note",
              accuracy_m="Accuracy (m)", altitude="Phone height (m), reference uncertain",
              compass="Compass", heading="Heading",
              surveyor="Surveyor", device="Device", job_id="Job", fix_age_s="Fix age (s)",
              level_id="Level", unit_id="Room", seen="Last seen", geoid_sep="Geoid separation (m)",
              ellipsoidal_height="Ellipsoidal height (m)")
# what gps/recorder.py wrote on its points layer
GPS_HEIGHTS = {"phone": "Phone height (m), reference uncertain",
               "receiver": "Height above sea level (m), receiver's geoid",
               "mixed": "Altitude (m), reference differs between tracks"}
TECHNICAL = {"gnss_class", "gnss_sats", "gnss_l5", "gnss_cn0", "gnss_hdop", "acc68_m", "acc95_m", "gnss_flags"}
TABLES = {"field_photos", "field_team_track"}
# set only on layers Biruni creates (not by styling or other work on the user's own layers)
OWN_LAYERS = ("biruni/field-team", "biruni/volatile", "biruni/gps-role", "biruni/gnss-post-points")


def apply(layer):
    if not isinstance(layer, QgsVectorLayer):
        return
    name = layer.name()
    if layer.providerType() != "memory":
        uri = QgsProviderRegistry.instance().decodeUri(layer.providerType(), layer.source())
        name = uri.get("layerName") or uri.get("table") or name
    fields = layer.fields()
    names = fields.names()
    if name not in TABLES and "photo_id" not in names and not set(OWN_LAYERS).intersection(layer.customPropertyKeys()):
        return
    for i, field in enumerate(fields):
        label = LABELS.get(field.name())
        if field.name() == "name" and (name == "field_team_track" or "seen" in names):
            label = "Surveyor"
        if field.name() == "alt" and "biruni/gps-role" in layer.customPropertyKeys():
            label = GPS_HEIGHTS.get(layer.customProperty("biruni/height-kind"), "Altitude (m)")
        if label and not field.alias() and not layer.attributeAlias(i):
            layer.setFieldAlias(i, tr(label))

    if not TECHNICAL.intersection(names) or (name != "field_photos" and "photo_id" not in names):
        return
    config = layer.attributeTableConfig()
    default = QgsAttributeTableConfig()
    default.update(fields)
    if config == default:
        for i, column in enumerate(config.columns()):
            if column.name in TECHNICAL:
                config.setColumnHidden(i, True)
        layer.setAttributeTableConfig(config)
