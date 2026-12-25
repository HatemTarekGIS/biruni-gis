"""Windows for ArcGIS services: the services browser (connections, folders, services, layers -> map or
offline copy), the connection editor and the sync window."""
import os
import webbrowser

from qgis.core import Qgis, QgsProject, QgsVectorLayer
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                                 QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                                 QRadioButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..i18n import tr
from ..ui_kit.dialogs import run_dialog
from . import connections, layers, offline
from .busy import Cancelled, run_in_thread
from .rest import (AUTH_APIKEY, AUTH_NONE, AUTH_OAUTH, AUTH_TOKEN, Client, Connection, NeedsConfirmation, RestError,
                   edit_rights, split_service_url)
from ..safe_text import bar_text
from ..safe_text import shown as safe_shown

ROLE_KIND, ROLE_URL, ROLE_LOADED, ROLE_ROOT = (Qt.ItemDataRole.UserRole, Qt.ItemDataRole.UserRole + 1,
                                              Qt.ItemDataRole.UserRole + 2, Qt.ItemDataRole.UserRole + 3)
PROP_OFFLINE = "biruni/arcgis-offline-of"
_AUTH = ((AUTH_NONE, "Anonymous (no sign-in)"), (AUTH_TOKEN, "User name and password"),
         (AUTH_APIKEY, "API key"), (AUTH_OAUTH, "Sign in with an ArcGIS account (Portal / ArcGIS Online)"))


def _confirm_token_url(parent, e):
    """Ask whether the password may go to a sign-in address that is not https, or on another server - or the key or
    token to a server the connection is not for."""
    if "credentials" in e.problems:
        box = QMessageBox(QMessageBox.Icon.Warning, tr("Confirm the server"),
                          tr("This address is on the server {host}, which is not the server of this connection. It may "
                             "come from a file or a project made by somebody else.").format(host=e.host) + "\n" +
                          e.url + "\n\n" + tr("Send your sign-in (key or token) to {host}?").format(host=e.host),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes
    reasons = []
    if "insecure" in e.problems:
        reasons.append(tr("The address does not use https, so the password would travel unencrypted."))
    if "host" in e.problems:
        reasons.append(tr("The address is on a different server than this connection."))
    if "certificate" in e.problems:
        reasons.append(tr("The server's security certificate is not being checked."))
    box = QMessageBox(QMessageBox.Icon.Warning, tr("Confirm the sign-in"),
                      tr("Your password would be sent to:") + "\n" + e.url + "\n\n" + "\n".join(reasons) + "\n\n" +
                      tr("Send it anyway?"),
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, parent)
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


def with_approval(parent, client, call):
    """Run call(); when the sign-in needs the user's say (see rest.NeedsConfirmation) ask, then repeat once."""
    try:
        return call()
    except NeedsConfirmation as e:
        if not _confirm_token_url(parent, e):
            raise RestError("The saved sign-in was not sent, and nothing was done." if "credentials" in e.problems
                            else "The sign-in was cancelled: the password was not sent.") from e
        if "credentials" in e.problems:
            client.approve_host(e.url)
        else:
            client.approve_token_url(e.url)
        return with_approval(parent, client, call)


# ---- a connection ---------------------------------------------------------------------------------------------------
class ConnectionDialog(QDialog):
    def __init__(self, parent=None, conn=None):
        super().__init__(parent)
        self.setWindowTitle(tr("ArcGIS server connection"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://gis.company.com/arcgis   ·   https://www.arcgis.com")
        self.auth = QComboBox()
        for key, text in _AUTH:
            self.auth.addItem(tr(text), key)
        self.user = QLineEdit()
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.remember = QCheckBox(tr("Remember the password (kept encrypted for your Windows account)"))
        self.remember.setChecked(connections.can_store_secrets())
        self.remember.setEnabled(connections.can_store_secrets())
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.client_id = QLineEdit()
        self.client_id.setPlaceholderText(tr("Application id registered on your portal"))
        self.referer = QLineEdit()
        self.verify = QCheckBox(tr("Check the server's security certificate"))
        self.verify.setChecked(True)
        form.addRow(tr("Name"), self.name)
        form.addRow(tr("Address"), self.url)
        form.addRow(tr("Sign-in"), self.auth)
        self._rows = {}
        for key, label, w in ((AUTH_TOKEN, tr("User name"), self.user), (AUTH_TOKEN, tr("Password"), self.password),
                              (AUTH_TOKEN, "", self.remember), (AUTH_APIKEY, tr("API key"), self.api_key),
                              (AUTH_OAUTH, tr("Application id"), self.client_id)):
            form.addRow(label, w)
            self._rows.setdefault(key, []).append((form.labelForField(w), w))
        form.addRow(tr("Referer (optional)"), self.referer)
        form.addRow("", self.verify)
        lay.addLayout(form)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        row = QHBoxLayout()
        self.test = QPushButton(tr("Test connection"))
        self.test.clicked.connect(self.run_test)
        self.signin = QPushButton(tr("Sign in…"))
        self.signin.clicked.connect(self.run_signin)
        row.addWidget(self.test)
        row.addWidget(self.signin)
        row.addStretch(1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.auth.currentIndexChanged.connect(self._auth_changed)
        if conn is not None:
            self.name.setText(conn.name)
            self.url.setText(conn.url)
            self.auth.setCurrentIndex(max(0, self.auth.findData(conn.auth)))
            self.user.setText(conn.username)
            self.password.setText(conn.password)
            self.api_key.setText(conn.api_key)
            self.client_id.setText(conn.client_id)
            self.referer.setText(conn.referer)
            self.verify.setChecked(conn.verify_ssl)
            self._token = (conn.token, conn.token_expires, conn.refresh_token)
        else:
            self._token = ("", 0.0, "")
        self._auth_changed()

    def _auth_changed(self):
        cur = self.auth.currentData()
        for key, rows in self._rows.items():
            for label, w in rows:
                for x in (label, w):
                    if x is not None:
                        x.setVisible(key == cur)
        self.signin.setVisible(cur == AUTH_OAUTH)

    def connection(self):
        c = Connection(name=self.name.text().strip() or self.url.text().strip(), url=self.url.text().strip(),
                       auth=self.auth.currentData(), username=self.user.text().strip(),
                       password=self.password.text(), api_key=self.api_key.text().strip(),
                       client_id=self.client_id.text().strip(), referer=self.referer.text().strip(),
                       verify_ssl=self.verify.isChecked())
        c.token, c.token_expires, c.refresh_token = self._token
        return c

    def run_test(self):
        c = self.connection()
        client = Client(c)

        def job(ctl):
            if c.is_portal:
                return len(client.portal_servers())
            cat = client.catalog()
            return len(cat["folders"]), len(cat["services"])

        try:
            found = with_approval(self, client, lambda: run_in_thread(self, tr("Contacting the server…"), job))
        except Cancelled:
            self.status.setText(tr("Cancelled."))
            return False
        except RestError as e:
            self.status.setText(tr("Not connected: {e}").format(e=tr(str(e))))
            return False
        if c.is_portal:
            text = tr("Connected. {n} servers found on the portal.").format(n=found)
        else:
            text = tr("Connected: {f} folders and {s} services.").format(f=found[0], s=found[1])
        self._token = (c.token, c.token_expires, c.refresh_token)
        self.status.setText(text)
        return True

    def run_signin(self):
        c = self.connection()
        try:
            run_in_thread(self, tr("Waiting for the sign-in in your browser. Finish it there, or press Cancel."),
                          lambda ctl: Client(c).oauth_login(webbrowser.open, cancelled=ctl.cancelled),
                          title=tr("Sign in with an ArcGIS account"))
            self._token = (c.token, c.token_expires, c.refresh_token)
            self.status.setText(safe_shown(tr("Signed in as {user}.").format(user=c.username or "?")))
        except Cancelled:
            self.status.setText(tr("Cancelled."))
        except RestError as e:
            self.status.setText(tr("Not signed in: {e}").format(e=tr(str(e))))

    def _accept(self):
        if not self.url.text().strip():
            self.status.setText(tr("Enter the address of the server or portal."))
            return
        connections.save(self.connection(), keep_password=self.remember.isChecked())
        self.accept()


# ---- the browser ----------------------------------------------------------------------------------------------------
class ServicesBrowser(QDialog):
    """Saved connections -> folders -> services -> layers; Add to Map, Take Offline."""

    def __init__(self, parent=None, project=None, notify=None):
        super().__init__(parent)
        self.setWindowTitle(tr("ArcGIS Server and Portal"))
        self.resize(620, 560)
        self.project = project or QgsProject.instance()
        self.notify = notify
        self.client = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.conns = QComboBox()
        self.conns.currentIndexChanged.connect(self.load_connection)
        top.addWidget(QLabel(tr("Connection")))
        top.addWidget(self.conns, 1)
        for text, fn in ((tr("New…"), self.new_connection), (tr("Edit…"), self.edit_connection),
                         (tr("Remove"), self.remove_connection)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            top.addWidget(b)
        lay.addLayout(top)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Name"), tr("Type")])
        self.tree.setColumnWidth(0, 360)
        self.tree.itemExpanded.connect(self.expand)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.add_selected())
        self.tree.currentItemChanged.connect(self.selected)
        lay.addWidget(self.tree, 1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        row = QHBoxLayout()
        self.add_btn = QPushButton(tr("Add to Map"))
        self.add_btn.clicked.connect(self.add_selected)
        self.offline_btn = QPushButton(tr("Take Offline…"))
        self.offline_btn.clicked.connect(self.take_offline)
        close = QPushButton(tr("Close"))
        close.clicked.connect(self.reject)
        row.addWidget(self.add_btn)
        row.addWidget(self.offline_btn)
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.fill_connections()

    # -- connections --
    def fill_connections(self, select=None):
        self.conns.blockSignals(True)
        self.conns.clear()
        for n in connections.names():
            self.conns.addItem(n, n)
        self.conns.blockSignals(False)
        if select:
            self.conns.setCurrentIndex(max(0, self.conns.findData(select)))
        self.load_connection()

    def new_connection(self):
        d = ConnectionDialog(self)
        if run_dialog(d):
            self.fill_connections(d.connection().name)

    def edit_connection(self):
        c = connections.load(self.conns.currentData() or "")
        if c is None:
            return self.new_connection()
        d = ConnectionDialog(self, c)
        if run_dialog(d):
            if d.connection().name != c.name:
                connections.delete(c.name)
            self.fill_connections(d.connection().name)

    def remove_connection(self):
        n = self.conns.currentData()
        if n and QMessageBox.question(self, self.windowTitle(),
                                      safe_shown(tr("Remove the connection {name}?").format(name=n))) == \
                QMessageBox.StandardButton.Yes:
            connections.delete(n)
            self.fill_connections()

    def use(self, conn):
        """Browse this connection (also used without saving it, e.g. by tests)."""
        self.client = Client(conn)
        self.tree.clear()
        self.info.setText("")
        roots = [self.client.root] if not conn.is_portal else []
        if conn.is_portal:
            try:
                roots = with_approval(self, self.client, lambda: run_in_thread(
                    self, tr("Contacting the server…"), lambda ctl: self.client.portal_servers()))
            except Cancelled:
                self.info.setText(tr("Cancelled."))
            except RestError as e:
                self.info.setText(tr(str(e)))
        for r in roots:
            it = QTreeWidgetItem([r.split("//", 1)[-1], tr("Server")])
            it.setData(0, ROLE_KIND, "root")
            it.setData(0, ROLE_URL, r)
            it.setData(0, ROLE_ROOT, r)
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            self.tree.addTopLevelItem(it)
            if len(roots) == 1:
                it.setExpanded(True)

    def load_connection(self):
        c = connections.load(self.conns.currentData() or "")
        if c is None:
            self.client = None
            self.tree.clear()
            self.info.setText(tr("Add a connection to your company's ArcGIS Server or Portal with New…"))
            return
        self.use(c)

    # -- tree --
    def _network(self, text, fn, cancellable=True):
        """fn(ctl) in a thread with a Cancel box (the window stays alive); a sign-in that needs a yes asks first."""
        return with_approval(self, self.client, lambda: run_in_thread(self, text, fn, cancellable=cancellable))

    def expand(self, item):
        if item.data(0, ROLE_LOADED) or self.client is None:
            return
        item.setData(0, ROLE_LOADED, True)
        kind, url = item.data(0, ROLE_KIND), item.data(0, ROLE_URL)
        try:
            if kind in ("root", "folder"):
                root = item.data(0, ROLE_ROOT)
                d = self._network(tr("Reading the list of services…"), lambda ctl: self.client.request(url))
                for f in d.get("folders") or []:
                    self._child(item, f.rsplit("/", 1)[-1], tr("Folder"), "folder", f"{root}/{f}", True, root)
                for sv in d.get("services") or []:
                    if sv.get("type") not in ("FeatureServer", "MapServer", "ImageServer"):
                        continue
                    surl = f"{root}/{sv['name']}/{sv['type']}"
                    self._child(item, sv["name"].rsplit("/", 1)[-1], sv["type"], "service", surl, True, root)
            elif kind == "service":
                found, _info = self._network(tr("Reading the layers…"), lambda ctl: self.client.layers(url))
                if url.endswith("/MapServer") or url.endswith("/ImageServer"):
                    self._child(item, tr("Whole map (as an image)"), tr("Map image"), "image", url, False)
                for lyr in found:
                    t = tr("Table") if lyr["table"] else (lyr["geometryType"] or "").replace("esriGeometry", "")
                    self._child(item, lyr["name"], t, "layer", f"{url}/{lyr['id']}", False)
                if not found and url.endswith("/FeatureServer"):
                    self._child(item, tr("(no layers)"), "", "error", "", False)
        except Cancelled:
            item.setData(0, ROLE_LOADED, False)   # cancelled: it is read again the next time it is opened
        except RestError as e:
            self._child(item, tr(str(e)), tr("Error"), "error", "", False)

    @staticmethod
    def _child(parent, name, typ, kind, url, expandable, root=None):
        it = QTreeWidgetItem([name, typ])
        it.setData(0, ROLE_KIND, kind)
        it.setData(0, ROLE_URL, url)
        it.setData(0, ROLE_ROOT, root if root is not None else parent.data(0, ROLE_ROOT))
        if expandable:
            it.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        parent.addChild(it)
        return it

    def items(self, kind=None):
        out, stack = [], [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while stack:
            it = stack.pop(0)
            if kind is None or it.data(0, ROLE_KIND) == kind:
                out.append(it)
            stack += [it.child(i) for i in range(it.childCount())]
        return out

    def selected(self, item, _prev=None):
        if item is None:
            return
        kind = item.data(0, ROLE_KIND)
        self.add_btn.setEnabled(kind in ("layer", "image"))
        self.offline_btn.setEnabled(kind == "layer" and "/FeatureServer/" in (item.data(0, ROLE_URL) or ""))
        if kind == "layer" and self.client is not None:
            url = item.data(0, ROLE_URL)
            try:
                info = self._network(tr("Reading the layer…"), lambda ctl: self.client.info(url))
                self.info.setText(layers.describe_rights(edit_rights(info))
                                  if "/FeatureServer/" in url
                                  else tr("Map service layer: read-only."))
            except Cancelled:
                self.info.setText(tr("Cancelled."))
            except RestError as e:
                self.info.setText(tr(str(e)))

    # -- actions --
    def add_selected(self, item=None):
        item = item or self.tree.currentItem()
        if item is None or item.data(0, ROLE_KIND) not in ("layer", "image") or self.client is None:
            return None
        url, is_layer = item.data(0, ROLE_URL), item.data(0, ROLE_KIND) == "layer"

        def prefetch(ctl):   # the network part (sign-in and layer information) off the window thread
            self.client.ensure_token()
            return self.client.info(url) if is_layer else None

        try:
            info = self._network(tr("Contacting the server…"), prefetch)
            lyr = layers.add_to_project(self.client, url, self.project, item.text(0) if is_layer else None,
                                        info=info)
        except Cancelled:
            self.info.setText(tr("Cancelled."))
            return None
        except RestError as e:
            self.info.setText(tr(str(e)))
            return None
        connections.remember_token(self.client.conn)
        if self.notify is not None and hasattr(lyr, "editingStarted"):
            layers.guard(lyr, self.notify)
        self.info.setText(safe_shown(tr("{name} was added to the map.").format(name=lyr.name())))
        return lyr

    def take_offline(self, item=None, path=None):
        item = item or self.tree.currentItem()
        if item is None or item.data(0, ROLE_KIND) != "layer" or self.client is None:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, tr("Take offline to a GeoPackage"),
                                                  os.path.join(os.path.expanduser("~"), item.text(0) + ".gpkg"),
                                                  "GeoPackage (*.gpkg)")
            if not path:
                return None
        return take_offline_to_map(self.client, item.data(0, ROLE_URL), path, self.project, item.text(0),
                                   self.info.setText, parent=self)


def take_offline_to_map(client, url, path, project=None, name=None, say=None, parent=None):
    """Download the layer into the GeoPackage and add the copy to the map. The download runs in a thread with a
    progress box and Cancel; a copy that holds edits not sent yet is never replaced (offline.take_offline refuses)."""
    def job(ctl):
        def progress(n):
            ctl.check()
            ctl.say(tr("Downloading features… {n}").format(n=n))
        return offline.take_offline(client, url, path, progress=progress)

    try:
        table = with_approval(parent, client, lambda: run_in_thread(
            parent, tr("Downloading the layer…"), job, title=tr("Take Offline"), finish_step=True))
    except Cancelled:
        if say:
            say(tr("The download was cancelled. Nothing was changed."))
        return None
    except (RestError, offline.OfflineError) as e:
        if say:
            say(tr("The layer could not be taken offline: {e}").format(e=_why(e)))
        return None
    lyr = QgsVectorLayer(f"{path}|layername={table}", (name or table) + " " + tr("(offline)"), "ogr")
    meta = offline.offline_layers(path).get(table) or {}
    cfg = lyr.editFormConfig()
    for column in (meta.get("oid_field"), meta.get("gid_field")):
        idx = lyr.fields().indexOf(column or "")
        if idx >= 0:   # the server's ids link each feature to the service: not to be edited by hand
            cfg.setReadOnly(idx, True)
    lyr.setEditFormConfig(cfg)
    lyr.setCustomProperty(PROP_OFFLINE, url)
    (project or QgsProject.instance()).addMapLayer(lyr)
    if say:
        say(tr("{n} features copied. Edit the offline layer, then use Sync to send your edits back.")
            .format(n=lyr.featureCount()))
    return lyr


def _why(e):
    """The words of an error, translated."""
    return e.text(tr) if isinstance(e, offline.OfflineError) else tr(str(e))


def _ask_resend(parent, e):
    """An earlier send may or may not have arrived -> offline.SEND, offline.HOLD or None (decide later)."""
    box = QMessageBox(QMessageBox.Icon.Question, tr("Sync with the service"), e.text(tr), parent=parent)
    hold = box.addButton(tr("Do not send them"), QMessageBox.ButtonRole.AcceptRole)
    send = box.addButton(tr("Send them again"), QMessageBox.ButtonRole.DestructiveRole)
    later = box.addButton(tr("Decide later"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(later)
    box.setEscapeButton(later)
    box.setInformativeText(tr("Do not send them: they stay in your copy, marked as not sent. Send them again: if they "
                              "had arrived, the service will have them twice."))
    box.exec()
    return offline.HOLD if box.clickedButton() == hold else offline.SEND if box.clickedButton() == send else None


# ---- sync -----------------------------------------------------------------------------------------------------------
def offline_source(lyr):
    """(GeoPackage path, table) of an offline copy layer, or None."""
    if lyr is None or lyr.providerType() != "ogr":
        return None
    src = lyr.source()
    path, _, rest = src.partition("|")
    table = next((p.split("=", 1)[1] for p in rest.split("|") if p.startswith("layername=")), "")
    if not table or table not in offline.offline_layers(path):
        return None
    return path, table


class SyncDialog(QDialog):
    def __init__(self, parent, path, table, conn=None):
        super().__init__(parent)
        self.path, self.table = path, table
        self.meta = offline.offline_layers(path)[table]
        named = connections.load(self.meta.get("connection") or "")
        # the name and the address come from the file: a connection made for that server is preferred
        if named is None or not (named.is_portal or Client(named).trusts(self.meta["url"])):
            named = connections.find_for_url(self.meta["url"]) or named
        self.conn = conn or named
        self.setWindowTitle(tr("Sync with the service"))
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        _root, svc, _t, lid = split_service_url(self.meta["url"])
        lay.addWidget(QLabel(tr("Offline copy of {svc} (layer {id})").format(svc=svc, id=lid)))
        self.counts = QLabel("")
        lay.addWidget(self.counts)
        lay.addWidget(QLabel(tr("When a feature was also changed on the server:")))
        self.policy = QButtonGroup(self)
        for k, (key, text) in enumerate(((offline.SKIP, tr("Keep it for later and list it (safest)")),
                                         (offline.MINE, tr("Send my version (overwrite the server)")),
                                         (offline.THEIRS, tr("Take the server's version (drop my edit)")))):
            rb = QRadioButton(text)
            rb.setProperty("policy", key)
            rb.setChecked(k == 0)
            self.policy.addButton(rb, k)
            lay.addWidget(rb)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(self.result)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.go = bb.addButton(tr("Sync Now"), QDialogButtonBox.ButtonRole.ActionRole)
        self.go.clicked.connect(self.run)
        self.keep = bb.addButton(tr("Keep my edits as a layer…"), QDialogButtonBox.ButtonRole.ActionRole)
        self.keep.clicked.connect(lambda: self.keep_edits())
        self.keep.setVisible(False)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.refresh_counts()

    def refresh_counts(self):
        try:
            p = offline.pending(self.path, self.table)
        except offline.OfflineError as e:      # an old or damaged copy: nothing is sent, the work can be kept
            self.counts.setText("")
            self.result.setText(e.text(tr))
            self.go.setEnabled(False)
            self.keep.setVisible(True)
            return None
        text = tr("Not sent yet: {a} added, {c} changed, {d} deleted.").format(
            a=len(p.adds), c=len(p.updates), d=len(p.deletes))
        if p.held:
            text += " " + tr("Kept here and not sent: {n}.").format(n=len(p.held))
        self.counts.setText(text)
        self.counts.setWordWrap(True)
        return p

    def keep_edits(self, path=None):
        """The features of this copy as they are now, in a new file that is an ordinary layer."""
        if path is None:
            stem = os.path.splitext(self.path)[0]
            path, _ = QFileDialog.getSaveFileName(self, tr("Keep my edits as a layer…"), stem + "_edits.gpkg",
                                                  "GeoPackage (*.gpkg)")
            if not path:
                return None
        try:
            path = offline.keep_as_layer(self.path, self.table, path)
        except (offline.OfflineError, OSError, ValueError, RuntimeError) as e:
            self.result.setText(_why(e))
            return None
        lyr = QgsVectorLayer(f"{path}|layername={self.table}", self.table + " " + tr("(my edits)"), "ogr")
        QgsProject.instance().addMapLayer(lyr)
        self.result.setText(tr("Your edits are in {file}, as an ordinary layer. Now download the layer again into a "
                               "new file.").format(file=os.path.basename(path)))
        return lyr

    def run(self):
        if self.conn is None:
            self.result.setText(tr("No saved connection for this service: add one in the ArcGIS services browser."))
            return None
        if not self.go.isEnabled():          # a second press while the first one runs
            return None
        self.go.setEnabled(False)
        try:
            rep = self._run(self.policy.checkedButton().property("policy"), Client(self.conn))
        except Cancelled:
            self.result.setText(tr("Stopped. What was sent is recorded; the rest is still in your copy."))
            rep = None
        except (RestError, offline.OfflineError) as e:
            self.result.setText(tr("Sync failed: {e}").format(e=_why(e)))
            rep = None
        finally:
            self.go.setEnabled(True)
        if rep is None:
            self._reload()
            return None
        connections.remember_token(self.conn)
        lines = [rep.text(tr)]
        for fid, oid, why in rep.conflicts[:20]:
            lines.append("• " + tr("Object {oid}: {why}").format(oid=oid, why=tr(why)))
        for what, msg in rep.errors[:20]:
            lines.append("• " + f"{what}: {tr(msg)}")
        if rep.held:
            lines.append(tr("Held back: another part of the same feature did not go, so these were not sent. They "
                            "stay in your copy."))
        self.result.setText("\n".join(lines))
        self._reload()
        return rep

    def _run(self, policy, client, unsure=None):
        def job(ctl):
            def progress(done, total):
                ctl.check()      # between two requests: everything sent so far is already recorded
                ctl.say(tr("Sending your edits… {done} of {total}").format(done=done, total=total))
            return offline.sync(client, self.path, self.table, policy=policy, progress=progress, unsure=unsure)

        try:
            return with_approval(self, client, lambda: run_in_thread(
                self, tr("Sending your edits to the service…"), job, title=tr("Sync with the service"),
                finish_step=True))
        except offline.Undecided as e:
            answer = _ask_resend(self, e)
            if answer is None:
                raise
            return self._run(policy, client, answer)

    def _reload(self):
        """The copy was rewritten: the map and the counts follow."""
        self.refresh_counts()
        for lyr in QgsProject.instance().mapLayers().values():
            if offline_source(lyr) == (self.path, self.table):
                lyr.reload()
                lyr.triggerRepaint()


# ---- entry points for the ribbon ------------------------------------------------------------------------------------
def _parent(plugin):
    iface = getattr(plugin, "iface", None)
    return iface.mainWindow() if iface is not None else None


def _notify(plugin):
    iface = getattr(plugin, "iface", None)
    if iface is None:
        return None

    def say(text, level):
        iface.messageBar().pushMessage(tr("ArcGIS service"), bar_text(text),
                                       Qgis.MessageLevel.Info if level == 0 else Qgis.MessageLevel.Warning, 10)
    return say


def open_browser(plugin):
    d = ServicesBrowser(_parent(plugin), notify=_notify(plugin))
    run_dialog(d)


def sync_active_layer(plugin):
    iface = getattr(plugin, "iface", None)
    lyr = iface.activeLayer() if iface is not None else None
    src = offline_source(lyr)
    if src is None:
        QMessageBox.information(_parent(plugin), tr("Sync with the service"),
                                tr("Select an offline copy of a service layer in the Layers panel first "
                                   "(made with Take Offline in the ArcGIS services browser)."))
        return
    if lyr.isEditable() and lyr.isModified() and not lyr.commitChanges():
        QMessageBox.warning(_parent(plugin), tr("Sync with the service"),
                            tr("The edits of this layer could not be saved, so nothing was sent: {e}").format(
                                e="; ".join(lyr.commitErrors())))
        return
    run_dialog(SyncDialog(_parent(plugin), *src))


def refresh_service_tokens(plugin=None, project=None, say=None, open_browser=webbrowser.open):
    """Sign the project's service layers in again (e.g. after opening a project) and say what happened.
    Connections that sign in with an ArcGIS account (OAuth) and have no sign-in yet in this session need the
    browser: the user is asked, the browser opens, and the wait can be cancelled. ``say(text, level)`` shows the
    result (the message bar in the app). Returns the number of service layers when the work is done in the
    background (the result is then told through ``say``)."""
    project = project or QgsProject.instance()
    parent = _parent(plugin)
    say = say or _notify(plugin) or (lambda text, level: QMessageBox.information(
        parent, tr("Sign In to Services Again"), safe_shown(text)))
    targets = layers._service_layers(project)
    if not targets:
        say(tr("This project has no ArcGIS service layers to sign in."), 0)
        return 0
    need_browser = []
    for conn in {id(c): c for _l, _u, c in targets}.values():
        if conn.auth == AUTH_OAUTH and not (conn.refresh_token or conn.token):
            if QMessageBox.question(parent, tr("Sign In to Services Again"),
                                    safe_shown(tr("The connection {name} signs in with an ArcGIS account. Open the browser to "
                                       "sign in now?").format(name=conn.name))) != QMessageBox.StandardButton.Yes:
                need_browser.append(conn)
                continue
            try:
                run_in_thread(parent, tr("Waiting for the sign-in in your browser. Finish it there, or press Cancel."),
                              lambda ctl, c=conn: Client(c).oauth_login(open_browser, cancelled=ctl.cancelled),
                              title=tr("Sign in with an ArcGIS account"))
                connections.remember_token(conn)
            except (Cancelled, RestError):
                need_browser.append(conn)

    def finish(n):
        total = len(targets)
        if n == total:
            say(tr("All {n} service layers are signed in.").format(n=n), 0)
            return
        text = tr("{n} of {total} service layers are signed in.").format(n=n, total=total)
        if need_browser:
            text += " " + tr("Sign in with your ArcGIS account in the browser for: {names}.").format(
                names=", ".join(c.name for c in need_browser))
        else:
            text += " " + tr("For the others, check the user name and password of the connection "
                             "(ArcGIS Services, Edit).")
        say(text, 1)

    layers.refresh_tokens(project, background=True, done=finish)
    return len(targets)
