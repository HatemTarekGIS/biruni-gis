"""Vetted catalogue of free public WMS / XYZ services that allow commercial use.

Every service listed here has verified public terms allowing commercial use at
zero cost with no API key (NASA GIBS, USGS The National Map, Copernicus / ESA
WorldCover via Terrascope). Licence and attribution are shown before adding and
written directly into the added layer's QGIS metadata.
"""
import urllib.parse
from dataclasses import dataclass

from qgis.core import QgsProject, QgsRasterLayer, QgsSettings
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                                 QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import theme, widgets
from .algorithms import data_rights
from .i18n import tr
from .version import APP_NAME
from .safe_text import bar_text


def _tokens(plugin=None):
    tm = getattr(plugin, "theme", None) if plugin is not None else None
    if tm is not None and hasattr(tm, "tokens"):
        return tm.tokens()
    mode = QgsSettings().value(theme.SETTING, "system")
    return theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]


@dataclass(frozen=True)
class PublicService:
    id: str
    title: str
    group: str             # "NASA GIBS" | "USGS" | "Copernicus"
    protocol: str          # "XYZ" | "WMS"
    url: str               # https:// only
    coverage: str
    description: str
    provider: str
    licence: str
    attribution: str
    terms_url: str
    commercial_ok: bool = True
    layer_name: str = ""
    crs: str = "EPSG:3857"
    fmt: str = "image/png"
    zmin: int = 0
    zmax: int = 16


# Vetted free public services whose official terms permit commercial use with attribution (no API key).
CATALOGUE = (
    PublicService(
        id="nasa_gibs_bluemarble",
        title="NASA GIBS — Blue Marble Shaded Relief",
        group="NASA GIBS",
        protocol="XYZ",
        url="https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg",
        coverage="Global",
        description="Global true-colour terrain and ocean bathymetry basemap from NASA EOSDIS GIBS.",
        provider="NASA EOSDIS GIBS",
        licence="Public Domain (NASA Open Data — commercial use permitted, no implied endorsement)",
        attribution="Imagery provided by NASA's Global Imagery Browse Services (GIBS)",
        terms_url="https://nasa-gibs.github.io/gibs-api-docs/",
        zmin=0,
        zmax=8,
    ),
    PublicService(
        id="nasa_gibs_night",
        title="NASA GIBS — Earth at Night (VIIRS Black Marble)",
        group="NASA GIBS",
        protocol="XYZ",
        url="https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/VIIRS_CityLights_2012/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg",
        coverage="Global",
        description="Global night-time lights mosaic from Suomi NPP VIIRS (NASA GIBS).",
        provider="NASA EOSDIS GIBS",
        licence="Public Domain (NASA Open Data — commercial use permitted, no implied endorsement)",
        attribution="Imagery provided by NASA's Global Imagery Browse Services (GIBS)",
        terms_url="https://nasa-gibs.github.io/gibs-api-docs/",
        zmin=0,
        zmax=8,
    ),
    PublicService(
        id="nasa_gibs_modis_wms",
        title="NASA GIBS — MODIS Terra True Colour (WMS)",
        group="NASA GIBS",
        protocol="WMS",
        url="https://gibs.earthdata.nasa.gov/wms/epsg3857/best/wms.cgi",
        layer_name="MODIS_Terra_CorrectedReflectance_TrueColor",
        crs="EPSG:3857",
        fmt="image/jpeg",
        coverage="Global",
        description="Near-real-time global satellite imagery from NASA Terra MODIS via OGC WMS.",
        provider="NASA EOSDIS GIBS",
        licence="Public Domain (NASA Open Data — commercial use permitted, no implied endorsement)",
        attribution="Imagery provided by NASA's Global Imagery Browse Services (GIBS)",
        terms_url="https://nasa-gibs.github.io/gibs-api-docs/",
    ),
    PublicService(
        id="usgs_imagery",
        title="USGS The National Map — Imagery",
        group="USGS",
        protocol="XYZ",
        url="https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}",
        coverage="Global / US high-res",
        description="Public-domain orthoimagery tiles served by the U.S. Geological Survey National Map.",
        provider="U.S. Geological Survey (USGS)",
        licence="Public Domain (U.S. Federal Government work — commercial use permitted)",
        attribution="Imagery courtesy of the U.S. Geological Survey (USGS) The National Map",
        terms_url="https://apps.nationalmap.gov/services/",
        zmin=0,
        zmax=16,
    ),
    PublicService(
        id="usgs_topo",
        title="USGS The National Map — Topographic Map",
        group="USGS",
        protocol="XYZ",
        url="https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}",
        coverage="Global / US high-res",
        description="Public-domain topographic basemap served by the U.S. Geological Survey National Map.",
        provider="U.S. Geological Survey (USGS)",
        licence="Public Domain (U.S. Federal Government work — commercial use permitted)",
        attribution="Map services and data available from U.S. Geological Survey (USGS) The National Map",
        terms_url="https://apps.nationalmap.gov/services/",
        zmin=0,
        zmax=16,
    ),
    PublicService(
        id="usgs_shaded_relief",
        title="USGS The National Map — Shaded Relief",
        group="USGS",
        protocol="XYZ",
        url="https://basemap.nationalmap.gov/arcgis/rest/services/USGSShadedReliefOnly/MapServer/tile/{z}/{y}/{x}",
        coverage="Global / US high-res",
        description="Public-domain shaded relief terrain tiles from the U.S. Geological Survey National Map.",
        provider="U.S. Geological Survey (USGS)",
        licence="Public Domain (U.S. Federal Government work — commercial use permitted)",
        attribution="Shaded relief available from U.S. Geological Survey (USGS) The National Map",
        terms_url="https://apps.nationalmap.gov/services/",
        zmin=0,
        zmax=16,
    ),
    PublicService(
        id="copernicus_worldcover",
        title="ESA WorldCover 2021 Land Cover (10 m)",
        group="Copernicus",
        protocol="XYZ",
        url="https://mapproxy.terrascope.be/mapproxy/wmts/esa-worldcover-map-10m-2021-v2_map/webmercator/{z}/{x}/{y}.png",
        coverage="Global (10 m)",
        description="Global 10 m land cover map (11 classes) made from Copernicus Sentinel-1 and Sentinel-2 images.",
        provider="ESA WorldCover / Copernicus (Terrascope)",
        licence="CC BY 4.0 (commercial use permitted with attribution)",
        attribution="© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium",
        terms_url="https://esa-worldcover.org/en/data-access",
        zmin=0,
        zmax=14,
    ),
)

BY_ID = {s.id: s for s in CATALOGUE}


def build_layer_uri(service):
    """Build the QGIS 'wms' provider URI for a vetted PublicService (https:// only)."""
    if urllib.parse.urlparse(service.url).scheme.lower() != "https":
        raise ValueError(tr("Only https:// services are permitted."))
    if not service.commercial_ok:
        raise ValueError(tr("Only services that allow commercial use are permitted."))
    if service.protocol == "XYZ":
        enc = urllib.parse.quote(service.url, safe="")
        return f"type=xyz&url={enc}&zmin={service.zmin}&zmax={service.zmax}"
    if service.protocol == "WMS":
        return (f"contextualWMSLegend=0&crs={service.crs}&dpiMode=7&featureCount=10&format={service.fmt}"
                f"&layers={service.layer_name}&styles=&url={service.url}")
    raise ValueError(tr("Unsupported service protocol: {p}").format(p=service.protocol))


def create_service_layer(service):
    """Create a QgsRasterLayer for ``service`` with licence, attribution and terms stamped into its metadata."""
    uri = build_layer_uri(service)
    layer = QgsRasterLayer(uri, tr(service.title), "wms")
    data_rights.stamp(layer, service.attribution, service.licence, service.terms_url, service.provider)
    layer.setCustomProperty("biruni/public_service_id", service.id)
    layer.setCustomProperty("biruni/licence", service.licence)
    layer.setCustomProperty("biruni/attribution", service.attribution)
    return layer


def add_service(service, project=None):
    """Create and add ``service`` to ``project`` (returns the layer; does not add if invalid)."""
    project = project or QgsProject.instance()
    layer = create_service_layer(service)
    if layer.isValid():
        project.addMapLayer(layer)
    return layer


# ---- UI dialog -------------------------------------------------------------------------------------------
class PublicServicesDialog(QDialog):
    """Browse vetted free WMS/XYZ services, see licence & attribution, and add to the map."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.added_layer = None
        self.setObjectName("BiruniPublicServices")
        self.setWindowTitle(tr("Public Map Services (Free & Commercial-OK)"))
        self.resize(780, 540)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)
        root.addWidget(widgets.title(tr("Public Map Services")))
        root.addWidget(widgets.hint(tr(
            "Vetted free WMS and XYZ services (NASA GIBS, USGS, Copernicus) whose terms allow commercial use. "
            "Licence and attribution are written into every added layer's metadata.")))

        frow = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText(tr("Filter services…"))
        self.filter_edit.textChanged.connect(self._fill_tree)
        self.group_combo = QComboBox()
        self.group_combo.addItem(tr("All providers"), "")
        for g in ("NASA GIBS", "USGS", "Copernicus"):
            self.group_combo.addItem(g, g)
        self.group_combo.currentIndexChanged.connect(self._fill_tree)
        frow.addWidget(self.filter_edit, 1)
        frow.addWidget(self.group_combo)
        root.addLayout(frow)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Service"), tr("Provider"), tr("Type"), tr("Coverage")])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.currentItemChanged.connect(self._on_selected)
        root.addWidget(self.tree, 1)

        card, cl = widgets.card(root)
        self.desc_lbl = QLabel()
        self.desc_lbl.setWordWrap(True)
        self.lic_lbl = QLabel()
        self.lic_lbl.setWordWrap(True)
        self.lic_lbl.setObjectName("Value")
        self.attr_lbl = QLabel()
        self.attr_lbl.setWordWrap(True)
        self.attr_lbl.setObjectName("Hint")
        self.terms_lbl = QLabel()
        self.terms_lbl.setWordWrap(True)
        self.terms_lbl.setObjectName("Hint")
        for lab in (self.desc_lbl, self.lic_lbl, self.attr_lbl, self.terms_lbl):
            cl.addWidget(lab)

        bb = QDialogButtonBox()
        self.add_btn = bb.addButton(tr("Add to Map"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.add_btn.setObjectName("Primary")
        bb.addButton(tr("Close"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.accepted.connect(self._add)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self._fill_tree()
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniPublicServices"))
        widgets.rtl_labels(self)

    def _fill_tree(self):
        q = self.filter_edit.text().strip().lower()
        grp = self.group_combo.currentData() or ""
        self.tree.clear()
        for svc in CATALOGUE:
            if grp and svc.group != grp:
                continue
            hay = f"{svc.title} {svc.provider} {svc.protocol} {svc.description} {svc.licence}".lower()
            if q and q not in hay:
                continue
            it = QTreeWidgetItem([tr(svc.title), svc.provider, svc.protocol, tr(svc.coverage)])
            it.setData(0, Qt.ItemDataRole.UserRole, svc)
            self.tree.addTopLevelItem(it)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        else:
            self._on_selected(None)

    def current_service(self):
        it = self.tree.currentItem()
        return it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None

    def _on_selected(self, item, _prev=None):
        svc = item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None
        self.add_btn.setEnabled(svc is not None)
        if svc is None:
            self.desc_lbl.setText(tr("No matching service."))
            self.lic_lbl.setText("")
            self.attr_lbl.setText("")
            self.terms_lbl.setText("")
            return
        self.desc_lbl.setText(tr(svc.description))
        self.lic_lbl.setText(tr("Licence: {lic}").format(lic=tr(svc.licence)))
        self.attr_lbl.setText(tr("Attribution (saved in layer): {a}").format(a=svc.attribution))
        self.terms_lbl.setText(tr("Terms: {u}").format(u=svc.terms_url))

    def _add(self):
        svc = self.current_service()
        if svc is None:
            return
        layer = add_service(svc)
        if not layer.isValid():
            msg = tr("Could not connect to {name}. Check your internet connection and try again.").format(
                name=tr(svc.title))
            QMessageBox.warning(self, APP_NAME, msg)
            return
        self.added_layer = layer
        if self.plugin and getattr(self.plugin, "iface", None):
            self.plugin.iface.messageBar().pushSuccess(
                APP_NAME, bar_text(tr("Added “{n}” (licence and attribution saved in layer metadata).").format(n=layer.name())))
        self.accept()


def open_public_services_dialog(plugin, parent=None):
    dlg = PublicServicesDialog(plugin, parent=parent)
    dlg.exec()
    return dlg
