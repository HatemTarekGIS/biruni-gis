"""Office / custom cadastre and parcel services (ArcGIS REST feature layer or WFS).

Ships NO URL or service address. Offices save their own HTTPS ArcGIS REST
feature layer or WFS endpoint together with its parcel-reference field, then
look up parcels by reference or clicked point inside CadastreLookup.

Security:
* https:// only (http://, file://, credentials in URLs are rejected)
* strict response size cap (10 MB), feature cap (50), and timeout (30 s)
* authentication only via existing ArcGIS saved connections (DPAPI) or QGIS
  Authentication Manager (authcfg) — never a password in the project or settings
"""
import json
import re
import urllib.parse
from dataclasses import asdict, dataclass
from xml.sax.saxutils import escape as xml_escape

from qgis.core import QgsApplication, QgsBlockingNetworkRequest, QgsGeometry, QgsPointXY, QgsSettings
from qgis.PyQt.QtCore import Qt, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest
from qgis.PyQt.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                                 QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from .. import background, safe_files, theme, widgets
from ..i18n import tr
from ..version import APP_NAME

SETTINGS_KEY = "biruni/cadastre/custom-services"
KIND_ARCGIS = "arcgis"
KIND_WFS = "wfs"
TIMEOUT = 30
MAX_RESPONSE_BYTES = 10 * 1024 * 1024   # 10 MB per response
MAX_FEATURES = 50
_FIELD_RE = re.compile(r"^[\w.\-:]{1,128}$", re.UNICODE)
_SLUG_RE = re.compile(r"[^a-z0-9_]+")


def _tokens(plugin=None):
    tm = getattr(plugin, "theme", None) if plugin is not None else None
    if tm is not None and hasattr(tm, "tokens"):
        return tm.tokens()
    mode = QgsSettings().value(theme.SETTING, "system")
    return theme.TOKENS["dark" if (mode == "dark" or (mode == "system" and theme.system_is_dark())) else "light"]


@dataclass
class CustomService:
    id: str
    name: str
    kind: str               # "arcgis" | "wfs"
    url: str                # https:// only
    ref_field: str
    typename: str = ""      # WFS typeName / layer name
    label_field: str = ""
    area_field: str = ""
    arcgis_conn: str = ""   # name in arcgis_services.connections (DPAPI-protected)
    authcfg: str = ""       # QGIS AuthManager config id


def validate_https_url(url):
    """Validate that ``url`` is an https:// URL with a host and no embedded password/token."""
    u = (url or "").strip()
    if not u:
        raise ValueError(tr("Enter the service address (https://…)."))
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme.lower() != "https":
        raise ValueError(tr("Only https:// service addresses are allowed."))
    if not parsed.hostname:
        raise ValueError(tr("The service address must include a host name."))
    if parsed.username or parsed.password:
        raise ValueError(tr("Never put a username or password in the address. Use saved sign-in settings instead."))
    qs = urllib.parse.parse_qs(parsed.query)
    for bad in ("token", "password", "pwd", "apikey", "api_key"):
        if any(k.lower() == bad for k in qs):
            raise ValueError(tr("Do not put tokens or passwords in the address. Use saved sign-in settings instead."))
    return u.rstrip("/")


def validate_field_name(name, label="reference field"):
    n = (name or "").strip()
    if not n or not _FIELD_RE.fullmatch(n):
        raise ValueError(tr("Enter a valid {what} name (letters, digits, underscore).").format(what=label))
    return n


def validate_service(svc):
    """Validate a CustomService and return a clean copy (never ships or stores passwords)."""
    name = (svc.name or "").strip()
    if not name:
        raise ValueError(tr("Enter a name for this cadastre service."))
    kind = (svc.kind or "").strip().lower()
    if kind not in (KIND_ARCGIS, KIND_WFS):
        raise ValueError(tr("Service type must be ArcGIS REST feature layer or WFS."))
    url = validate_https_url(svc.url)
    ref_field = validate_field_name(svc.ref_field, tr("reference field"))
    typename = (svc.typename or "").strip()
    if kind == KIND_WFS:
        typename = validate_field_name(typename, tr("WFS layer name"))
    label_field = validate_field_name(svc.label_field, tr("label field")) if (svc.label_field or "").strip() else ""
    area_field = validate_field_name(svc.area_field, tr("area field")) if (svc.area_field or "").strip() else ""
    sid = (svc.id or "").strip()
    if not sid:
        slug = _SLUG_RE.sub("_", name.lower()).strip("_")[:40] or "service"
        sid = f"custom_{slug}"
    return CustomService(
        id=sid, name=name, kind=kind, url=url, ref_field=ref_field, typename=typename,
        label_field=label_field, area_field=area_field,
        arcgis_conn=(svc.arcgis_conn or "").strip(),
        authcfg=(svc.authcfg or "").strip(),
    )


# ---- persistence (QgsSettings only; never passwords, never in project) -----------------------------------
def load_services():
    """Saved custom office cadastre services ([] by default — no address is shipped)."""
    raw = QgsSettings().value(SETTINGS_KEY, "")
    if not raw:
        return []
    try:
        items = json.loads(raw)
    except ValueError:
        return []
    out = []
    for d in items if isinstance(items, list) else []:
        if not isinstance(d, dict):
            continue
        try:
            out.append(validate_service(CustomService(
                id=d.get("id", ""), name=d.get("name", ""), kind=d.get("kind", ""), url=d.get("url", ""),
                ref_field=d.get("ref_field", ""), typename=d.get("typename", ""),
                label_field=d.get("label_field", ""), area_field=d.get("area_field", ""),
                arcgis_conn=d.get("arcgis_conn", ""), authcfg=d.get("authcfg", ""),
            )))
        except ValueError:
            continue
    return out


def save_services(services):
    clean = [asdict(validate_service(s)) for s in services]
    QgsSettings().setValue(SETTINGS_KEY, json.dumps(clean, ensure_ascii=False))
    return len(clean)


def upsert_service(svc):
    clean = validate_service(svc)
    items = load_services()
    used_ids = {s.id for s in items}
    if not any(s.id == clean.id for s in items):
        base, k = clean.id, 2
        while clean.id in used_ids:
            clean.id, k = f"{base}_{k}", k + 1
        items.append(clean)
    else:
        items = [clean if s.id == clean.id else s for s in items]
    save_services(items)
    return clean


def delete_service(service_id):
    items = [s for s in load_services() if s.id != service_id]
    save_services(items)


# ---- authenticated HTTPS fetch with size limit -----------------------------------------------------------
def _fetch_qgis(url, authcfg="", timeout=TIMEOUT, feedback=None):
    """Fetch HTTPS URL through QGIS's network stack (applies proxy, certificates, and optional authcfg)."""
    validate_https_url(url)
    req = QNetworkRequest(QUrl(url))
    req.setRawHeader(b"User-Agent", b"BiruniGIS (desktop GIS)")
    req.setTransferTimeout(int(timeout * 1000))
    if authcfg:
        mgr = QgsApplication.authManager()
        if mgr is not None:
            mgr.updateNetworkRequest(req, authcfg)
    br = QgsBlockingNetworkRequest()
    err = br.get(req, True, feedback)
    if err != QgsBlockingNetworkRequest.ErrorCode.NoError:
        host = urllib.parse.urlparse(url).netloc
        raise RuntimeError(tr("The service {h} did not answer ({e}).").format(h=host, e=br.errorMessage()))
    body = bytes(br.reply().content())
    if len(body) > MAX_RESPONSE_BYTES:
        raise RuntimeError(tr("The service response exceeded the {m} MB size limit.").format(
            m=MAX_RESPONSE_BYTES // (1024 * 1024)))
    return body


def _arcgis_connection(svc):
    """Resolve an existing saved ArcGIS connection (DPAPI-protected) for ``svc``, or None."""
    try:
        from ..arcgis_services import connections as arc_conns

        if svc.arcgis_conn:
            return arc_conns.load(svc.arcgis_conn)
        return arc_conns.find_for_url(svc.url)
    except Exception:  # noqa: BLE001
        return None


def _esri_geom_to_qgs(g):
    """Convert an Esri JSON geometry (rings/paths/x,y) to a QgsGeometry."""
    if not isinstance(g, dict):
        return QgsGeometry()
    if "rings" in g and g["rings"]:
        rings = []
        for ring in g["rings"]:
            pts = ",".join(f"{p[0]} {p[1]}" for p in ring)
            rings.append(f"({pts})")
        return QgsGeometry.fromWkt(f"POLYGON({','.join(rings)})")
    if "x" in g and "y" in g:
        return QgsGeometry.fromPointXY(QgsPointXY(float(g["x"]), float(g["y"])))
    if "paths" in g and g["paths"]:
        paths = []
        for path in g["paths"]:
            pts = ",".join(f"{p[0]} {p[1]}" for p in path)
            paths.append(f"({pts})")
        return QgsGeometry.fromWkt(f"MULTILINESTRING({','.join(paths)})")
    return QgsGeometry()


def parse_arcgis_response(body):
    """Parse an ArcGIS REST query response (GeoJSON or Esri JSON) -> [(QgsGeometry, dict)]."""
    if isinstance(body, (bytes, bytearray)):
        if len(body) > MAX_RESPONSE_BYTES:
            raise ValueError(tr("The service response exceeded the size limit."))
        data = json.loads(body.decode("utf-8-sig"))
    elif isinstance(body, str):
        data = json.loads(body)
    else:
        data = body
    if not isinstance(data, dict):
        return []
    if isinstance(data.get("error"), dict):
        raise ValueError(data["error"].get("message") or tr("Service error"))
    # Standard GeoJSON FeatureCollection
    if data.get("type") == "FeatureCollection":
        from ..algorithms.cadastre_lookup import parse_geojson

        return parse_geojson(data)
    # Esri JSON FeatureSet
    out = []
    for feat in (data.get("features") or [])[:MAX_FEATURES]:
        geom = _esri_geom_to_qgs(feat.get("geometry"))
        if geom.isNull():
            continue
        out.append((geom, feat.get("attributes") or {}))
    return out


# ---- connector -------------------------------------------------------------------------------------------
def make_connector(svc):
    """Build a cadastre_lookup.Connector backed by a saved CustomService."""
    from ..algorithms.cadastre_lookup import CadastreError, Connector, Parcel, _contains, _number, parse_geojson, parse_gml

    class CustomCadastreConnector(Connector):
        id = svc.id
        cc = "CUSTOM"
        available = True
        crs = "EPSG:4326"
        by_reference = True
        by_point = True
        example = svc.ref_field
        note = f"{svc.kind.upper()} ({urllib.parse.urlparse(svc.url).hostname})"
        service = svc

        def name(self):
            return f"{svc.name} ({tr('Custom')})"

        def _query_arcgis(self, params, get=None, feedback=None):
            query_url = svc.url.rstrip("/") + "/query"
            if get is not None:
                body = get(query_url + "?" + urllib.parse.urlencode(params))
                if isinstance(body, (bytes, bytearray)) and len(body) > MAX_RESPONSE_BYTES:
                    raise CadastreError(tr("The service response exceeded the {m} MB size limit.").format(
                        m=MAX_RESPONSE_BYTES // (1024 * 1024)))
                return parse_arcgis_response(body)
            conn = _arcgis_connection(svc)
            if conn is not None:
                from ..arcgis_services.rest import Client, RestError

                client = Client(conn, timeout=TIMEOUT)
                p = dict(params)
                p["f"] = "json"   # Client.request parses JSON (works on every ArcGIS Server/Portal version)
                try:
                    data = client.request(query_url, p, post=True)
                except RestError as e:     # also: the sign-in is not sent to a server other than the connection's
                    raise CadastreError(tr(str(e))) from e
                return parse_arcgis_response(data)
            try:
                body = _fetch_qgis(query_url + "?" + urllib.parse.urlencode(params), authcfg=svc.authcfg,
                                   timeout=TIMEOUT, feedback=feedback)
            except (RuntimeError, ValueError) as e:
                raise CadastreError(str(e)) from e
            try:
                return parse_arcgis_response(body)
            except ValueError as e:
                raise CadastreError(str(e)) from e

        def _query_wfs(self, params, get=None, feedback=None):
            sep = "&" if "?" in svc.url else "?"
            full_url = svc.url + sep + urllib.parse.urlencode(params)
            try:
                if get is not None:
                    body = get(full_url)
                    if isinstance(body, (bytes, bytearray)) and len(body) > MAX_RESPONSE_BYTES:
                        raise CadastreError(tr("The service response exceeded the {m} MB size limit.").format(
                            m=MAX_RESPONSE_BYTES // (1024 * 1024)))
                else:
                    body = _fetch_qgis(full_url, authcfg=svc.authcfg, timeout=TIMEOUT, feedback=feedback)
            except (RuntimeError, ValueError) as e:
                raise CadastreError(str(e)) from e
            raw = body.encode("utf-8") if isinstance(body, str) else bytes(body)
            stripped = raw.lstrip()
            if stripped.startswith(b"{"):
                try:
                    return parse_geojson(raw), "EPSG:4326"
                except ValueError as e:
                    raise CadastreError(str(e)) from e
            try:
                safe_files.safe_xml_bytes(raw, max_bytes=MAX_RESPONSE_BYTES)
            except (safe_files.UnsafeFile, Exception) as e:
                if isinstance(e, safe_files.UnsafeFile):
                    raise CadastreError(tr("Unsafe XML response refused: {e}").format(e=e)) from e
            feats, authid = parse_gml(raw)
            return feats, authid or "EPSG:4326"

        def _to_parcels(self, feats, crs="EPSG:4326"):
            out = []
            for geom, attrs in feats[:MAX_FEATURES]:
                ref = str(attrs.get(svc.ref_field) or "")
                lbl = str(attrs.get(svc.label_field) or ref) if svc.label_field else ref
                area = _number(attrs.get(svc.area_field)) if svc.area_field else None
                out.append(Parcel(geom, crs, ref, lbl, area, attrs))
            return out

        def lookup_reference(self, ref, get=None, feedback=None):
            val = (ref or "").strip()
            if not val:
                raise CadastreError(tr("Type a parcel reference."))
            if any(ord(c) < 32 for c in val):
                raise CadastreError(tr("The parcel reference contains invalid control characters."))
            if svc.kind == KIND_ARCGIS:
                esc = val.replace("'", "''")
                params = {
                    "where": f"{svc.ref_field} = '{esc}'",
                    "outFields": "*",
                    "returnGeometry": "true",
                    "outSR": "4326",
                    "resultRecordCount": str(MAX_FEATURES),
                    "f": "geojson",
                }
                return self._to_parcels(self._query_arcgis(params, get=get, feedback=feedback))
            flt = (
                '<ogc:Filter xmlns:ogc="http://www.opengis.net/ogc">'
                "<ogc:PropertyIsEqualTo>"
                f"<ogc:PropertyName>{xml_escape(svc.ref_field)}</ogc:PropertyName>"
                f"<ogc:Literal>{xml_escape(val)}</ogc:Literal>"
                "</ogc:PropertyIsEqualTo>"
                "</ogc:Filter>"
            )
            params = {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": svc.typename,
                "count": str(MAX_FEATURES),
                "srsName": "EPSG:4326",
                "filter": flt,
            }
            feats, authid = self._query_wfs(params, get=get, feedback=feedback)
            return self._to_parcels(feats, authid)

        def lookup_point(self, lon, lat, get=None, feedback=None):
            if svc.kind == KIND_ARCGIS:
                params = {
                    "geometry": json.dumps({"x": lon, "y": lat, "spatialReference": {"wkid": 4326}}),
                    "geometryType": "esriGeometryPoint",
                    "inSR": "4326",
                    "spatialRel": "esriSpatialRelIntersects",
                    "outFields": "*",
                    "returnGeometry": "true",
                    "outSR": "4326",
                    "resultRecordCount": str(MAX_FEATURES),
                    "f": "geojson",
                }
                return _contains(self._to_parcels(self._query_arcgis(params, get=get, feedback=feedback)), lon, lat)
            d = 2e-5
            params = {
                "service": "WFS",
                "version": "2.0.0",
                "request": "GetFeature",
                "typeNames": svc.typename,
                "count": str(MAX_FEATURES),
                "srsName": "EPSG:4326",
                "bbox": f"{lon - d},{lat - d},{lon + d},{lat + d},EPSG:4326",
            }
            feats, authid = self._query_wfs(params, get=get, feedback=feedback)
            return _contains(self._to_parcels(feats, authid), lon, lat)

    return CustomCadastreConnector()


def custom_connectors():
    return [make_connector(s) for s in load_services()]


def inspect_fields(url, kind, typename="", arcgis_conn="", authcfg="", get=None):
    """Discover field names of an ArcGIS REST feature layer or WFS layer (user-triggered, https only)."""
    url = validate_https_url(url)
    if kind == KIND_ARCGIS:
        if get is not None:
            body = get(url + "?f=json")
            data = json.loads(body.decode("utf-8-sig") if isinstance(body, (bytes, bytearray)) else body)
        else:
            svc = CustomService("tmp", "tmp", KIND_ARCGIS, url, "x", arcgis_conn=arcgis_conn, authcfg=authcfg)
            conn = _arcgis_connection(svc)
            if conn is not None:
                from ..arcgis_services.rest import Client

                data = Client(conn, timeout=TIMEOUT).request(url, {"f": "json"})
            else:
                body = _fetch_qgis(url + "?f=json", authcfg=authcfg, timeout=TIMEOUT)
                data = json.loads(body.decode("utf-8-sig"))
        return [f.get("name") for f in (data.get("fields") or []) if isinstance(f, dict) and f.get("name")]

    # WFS DescribeFeatureType
    sep = "&" if "?" in url else "?"
    params = {"service": "WFS", "version": "2.0.0", "request": "DescribeFeatureType"}
    if typename:
        params["typeNames"] = typename
    full = url + sep + urllib.parse.urlencode(params)
    raw = get(full) if get is not None else _fetch_qgis(full, authcfg=authcfg, timeout=TIMEOUT)
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    root = safe_files.safe_xml_bytes(raw, max_bytes=MAX_RESPONSE_BYTES)
    names = []
    for el in root.iter():
        if el.tag.endswith("}element") or el.tag == "element":
            n = el.get("name")
            t = (el.get("type") or "").lower()
            if n and "gml:" not in t and "geometry" not in t and n != typename.split(":")[-1] and n not in names:
                names.append(n)
    return names


# ---- UI dialog -------------------------------------------------------------------------------------------
class CustomCadastreDialog(QDialog):
    """Save and manage office cadastre/parcel services (ArcGIS REST feature layer or WFS, https only)."""

    def __init__(self, plugin=None, parent=None):
        win = parent or (plugin.iface.mainWindow() if plugin and getattr(plugin, "iface", None) else None)
        super().__init__(win)
        self.plugin = plugin
        self.setObjectName("BiruniCustomCadastre")
        self.setWindowTitle(tr("Office Cadastre / Parcel Services"))
        self.resize(760, 520)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)
        root.addWidget(widgets.title(tr("Office Cadastre / Parcel Services")))
        root.addWidget(widgets.hint(tr(
            "Save an ArcGIS REST feature layer or WFS address that your office is authorised to use, together with "
            "its parcel-reference field. Only https:// addresses are accepted. Sign-in uses your existing ArcGIS "
            "connections or a saved sign-in — passwords are never stored in the project.")))

        body = QHBoxLayout()
        # Left list of saved services
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._on_select)
        left.addWidget(self.list, 1)
        lbtns = QHBoxLayout()
        new_btn = QPushButton(tr("New"))
        new_btn.clicked.connect(self._new)
        self.del_btn = QPushButton(tr("Remove"))
        self.del_btn.clicked.connect(self._delete)
        lbtns.addWidget(new_btn)
        lbtns.addWidget(self.del_btn)
        left.addLayout(lbtns)
        body.addLayout(left, 1)

        # Right form card
        card, cl = widgets.card()
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText(tr("e.g. Municipality Parcels"))
        form.addRow(tr("Service name"), self.name_edit)

        self.kind_combo = QComboBox()
        self.kind_combo.addItem(tr("ArcGIS REST Feature Layer"), KIND_ARCGIS)
        self.kind_combo.addItem(tr("OGC WFS Layer"), KIND_WFS)
        self.kind_combo.currentIndexChanged.connect(self._sync_kind)
        form.addRow(tr("Service type"), self.kind_combo)

        self.url_edit = QLineEdit()
        self.url_edit.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.url_edit.setPlaceholderText("https://…/FeatureServer/0")
        form.addRow(tr("HTTPS address"), self.url_edit)

        self.typename_label = QLabel(tr("WFS layer name"))
        self.typename_edit = QLineEdit()
        self.typename_edit.setPlaceholderText("parcels")
        form.addRow(self.typename_label, self.typename_edit)

        ref_row = QHBoxLayout()
        self.ref_edit = QComboBox()
        self.ref_edit.setEditable(True)
        self.inspect_btn = QPushButton(tr("Load fields"))
        self.inspect_btn.clicked.connect(self._inspect)
        ref_row.addWidget(self.ref_edit, 1)
        ref_row.addWidget(self.inspect_btn)
        form.addRow(tr("Reference field"), ref_row)

        self.label_edit = QLineEdit()
        self.label_edit.setPlaceholderText(tr("Optional"))
        form.addRow(tr("Label field"), self.label_edit)

        self.area_edit = QLineEdit()
        self.area_edit.setPlaceholderText(tr("Optional"))
        form.addRow(tr("Official area field"), self.area_edit)

        self.arc_conn_label = QLabel(tr("ArcGIS sign-in"))
        self.arc_conn_combo = QComboBox()
        self._fill_arcgis_conns()
        form.addRow(self.arc_conn_label, self.arc_conn_combo)

        self.authcfg_label = QLabel(tr("Saved sign-in"))
        self.authcfg_combo = QComboBox()
        self._fill_authcfgs()
        form.addRow(self.authcfg_label, self.authcfg_combo)

        cl.addLayout(form)
        self.status = QLabel()
        self.status.setObjectName("Hint")
        self.status.setWordWrap(True)
        cl.addWidget(self.status)

        save_row = QHBoxLayout()
        save_row.addStretch(1)
        self.save_btn = QPushButton(tr("Save service"))
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(self._save)
        save_row.addWidget(self.save_btn)
        cl.addLayout(save_row)
        cl.addStretch(1)
        body.addWidget(card, 2)
        root.addLayout(body, 1)

        bb = QDialogButtonBox()
        bb.addButton(tr("Close"), QDialogButtonBox.ButtonRole.RejectRole)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

        self._current_id = ""
        self._reload_list()
        self._sync_kind()
        self.refresh_theme()

    def refresh_theme(self):
        self.setStyleSheet(widgets.panel_qss(_tokens(self.plugin), "BiruniCustomCadastre"))
        widgets.rtl_labels(self)

    def _fill_arcgis_conns(self):
        self.arc_conn_combo.clear()
        self.arc_conn_combo.addItem(tr("(none / automatic match)"), "")
        try:
            from ..arcgis_services import connections as arc_conns

            for n in arc_conns.names():
                self.arc_conn_combo.addItem(n, n)
        except Exception:  # noqa: BLE001
            pass

    def _fill_authcfgs(self):
        self.authcfg_combo.clear()
        self.authcfg_combo.addItem(tr("(none)"), "")
        try:
            mgr = QgsApplication.authManager()
            if mgr is not None and not mgr.isDisabled():
                for cid, cfg in (mgr.availableAuthMethodConfigs() or {}).items():
                    self.authcfg_combo.addItem(f"{cfg.name()} ({cid})", cid)
        except Exception:  # noqa: BLE001
            pass

    def _sync_kind(self):
        is_wfs = self.kind_combo.currentData() == KIND_WFS
        self.typename_label.setVisible(is_wfs)
        self.typename_edit.setVisible(is_wfs)
        self.arc_conn_label.setVisible(not is_wfs)
        self.arc_conn_combo.setVisible(not is_wfs)
        self.url_edit.setPlaceholderText("https://…/wfs" if is_wfs else "https://…/FeatureServer/0")

    def _reload_list(self, select_id=None):
        self.list.blockSignals(True)
        self.list.clear()
        services = load_services()
        sel_row = -1
        for i, s in enumerate(services):
            it = QListWidgetItem(f"{s.name} ({s.kind.upper()})")
            it.setData(Qt.ItemDataRole.UserRole, s)
            self.list.addItem(it)
            if select_id and s.id == select_id:
                sel_row = i
        self.list.blockSignals(False)
        if sel_row >= 0:
            self.list.setCurrentRow(sel_row)
        elif services:
            self.list.setCurrentRow(0)
        else:
            self._new()
        self.del_btn.setEnabled(bool(services))

    def _on_select(self, row):
        it = self.list.item(row)
        if it is None:
            return
        s = it.data(Qt.ItemDataRole.UserRole)
        self._current_id = s.id
        self.name_edit.setText(s.name)
        self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(s.kind)))
        self.url_edit.setText(s.url)
        self.typename_edit.setText(s.typename)
        self.ref_edit.setEditText(s.ref_field)
        self.label_edit.setText(s.label_field)
        self.area_edit.setText(s.area_field)
        ai = self.arc_conn_combo.findData(s.arcgis_conn)
        self.arc_conn_combo.setCurrentIndex(ai if ai >= 0 else 0)
        qi = self.authcfg_combo.findData(s.authcfg)
        self.authcfg_combo.setCurrentIndex(qi if qi >= 0 else 0)
        self._sync_kind()
        self.status.setText("")

    def _new(self):
        self._current_id = ""
        self.name_edit.clear()
        self.url_edit.clear()
        self.typename_edit.clear()
        self.ref_edit.clear()
        self.ref_edit.setEditText("")
        self.label_edit.clear()
        self.area_edit.clear()
        self.arc_conn_combo.setCurrentIndex(0)
        self.authcfg_combo.setCurrentIndex(0)
        self.status.setText("")

    def _save(self):
        svc = CustomService(
            id=self._current_id,
            name=self.name_edit.text().strip(),
            kind=self.kind_combo.currentData(),
            url=self.url_edit.text().strip(),
            ref_field=self.ref_edit.currentText().strip(),
            typename=self.typename_edit.text().strip(),
            label_field=self.label_edit.text().strip(),
            area_field=self.area_edit.text().strip(),
            arcgis_conn=self.arc_conn_combo.currentData() or "",
            authcfg=self.authcfg_combo.currentData() or "",
        )
        try:
            saved = upsert_service(svc)
        except ValueError as e:
            self.status.setText(str(e))
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self._reload_list(select_id=saved.id)
        self.status.setText(tr("Saved “{n}”. It is now available in Find Parcel in Cadastre.").format(n=saved.name))

    def _delete(self):
        if not self._current_id:
            return
        delete_service(self._current_id)
        self._reload_list()
        self.status.setText(tr("Service removed."))

    def _inspect(self):
        url = self.url_edit.text().strip()
        kind = self.kind_combo.currentData()
        typename = self.typename_edit.text().strip()
        arc = self.arc_conn_combo.currentData() or ""
        authcfg = self.authcfg_combo.currentData() or ""
        try:
            validate_https_url(url)
        except ValueError as e:
            self.status.setText(str(e))
            return
        self.inspect_btn.setEnabled(False)
        self.status.setText(tr("Reading fields from the service…"))

        def work():
            return inspect_fields(url, kind, typename=typename, arcgis_conn=arc, authcfg=authcfg)

        def done(fields, error):
            self.inspect_btn.setEnabled(True)
            if error is not None:
                self.status.setText(tr("Could not read fields: {e}").format(e=tr(str(error))))
                return
            cur = self.ref_edit.currentText()
            self.ref_edit.clear()
            self.ref_edit.addItems(fields or [])
            if cur:
                self.ref_edit.setEditText(cur)
            self.status.setText(tr("{n} fields loaded.").format(n=len(fields or [])))

        background.run(work, done)


def open_custom_cadastre_dialog(plugin, parent=None):
    dlg = CustomCadastreDialog(plugin, parent=parent)
    dlg.exec()
    return dlg
