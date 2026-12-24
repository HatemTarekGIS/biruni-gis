"""A strict, stateful stand-in for one ArcGIS feature layer, used by tests/test_arcgis_offline_sync.py.

It behaves like the awkward parts of a real server: the object-id field has whatever name the test wants; queries
never return more than maxRecordCount; Z and M come back only when asked for; client GlobalIDs are honoured only
when the layer says so (and never twice); unknown fields are refused. Faults can be planned for applyEdits:

    drop_after   the edits are applied, then the connection is closed without an answer
    drop_before  the connection is closed, nothing is applied
    fail         a function(kind, feature) -> True makes that one edit come back success: false
"""
import copy
import json
import re
import threading
import urllib.parse
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PATH = "/arcgis/rest/services/T/FeatureServer/0"


class Layer:
    def __init__(self, oid="OBJECTID", gtype="esriGeometryPolyline", fields=(), rows=(), global_ids=False,
                 use_global_ids=False, has_z=False, has_m=False, max_records=1000, capabilities=None):
        self.oid, self.gtype, self.has_z, self.has_m = oid, gtype, has_z, has_m
        self.max_records = max_records
        self.gid = "GlobalID" if global_ids else ""
        self.use_gids = use_global_ids
        self.caps = capabilities or "Query,Create,Update,Delete,Editing"
        self.fields = [{"name": oid, "type": "esriFieldTypeOID"}] if oid else []
        if self.gid:
            self.fields.append({"name": self.gid, "type": "esriFieldTypeGlobalID", "length": 38})
        self.fields += list(fields)
        self.store, self.next = {}, 1
        for attrs, geom in rows:
            self.insert(dict(attrs), geom)
        self.drop_after = self.drop_before = 0
        self.fail = None
        self.requests = []          # (operation, parameters) of every request
        self.lock = threading.Lock()

    def insert(self, attrs, geom, gid=None):
        o = self.next
        self.next += 1
        attrs = dict(attrs)
        attrs[self.oid] = o
        if self.gid:
            attrs[self.gid] = gid or "{%s}" % str(uuid.uuid4()).upper()
        self.store[o] = {"attributes": attrs, "geometry": copy.deepcopy(geom)}
        return o

    def info(self):
        d = {"name": "T", "type": "Feature Layer", "geometryType": self.gtype, "objectIdField": self.oid,
             "globalIdField": self.gid, "fields": self.fields, "capabilities": self.caps,
             "maxRecordCount": self.max_records, "advancedQueryCapabilities": {"supportsPagination": True},
             "hasZ": self.has_z, "hasM": self.has_m, "supportsApplyEditsWithGlobalIds": self.use_gids,
             "extent": {"spatialReference": {"wkid": 32638}}}
        return d

    # -- query --
    def _match(self, where, attrs):
        w = (where or "1=1").strip()
        if w in ("1=1", ""):
            return True
        m = re.match(r"^(\w+)\s+IN\s*\(([^)]*)\)$", w, re.I)
        if m:
            return str(attrs.get(m.group(1))) in [v.strip().strip("'") for v in m.group(2).split(",")]
        raise ValueError("unsupported where: " + w)

    def _shape(self, geom, z, m):
        """Vertices are stored [x, y, z?, m?]: what was not asked for is left out, as a real server does."""
        g = copy.deepcopy(geom)
        if g is None:
            return g
        keep = [0, 1]
        if self.has_z and z:
            keep.append(2)
        if self.has_m and m:
            keep.append(2 + (1 if self.has_z else 0))
        if "x" in g:
            if not z:
                g.pop("z", None)
            if not m:
                g.pop("m", None)
            return g
        for key in ("paths", "rings"):
            if key in g:
                g[key] = [[[v[i] for i in keep if i < len(v)] for v in part] for part in g[key]]
        return g

    def query(self, q):
        oids = sorted(self.store)
        if q.get("objectIds"):
            want = {int(x) for x in q["objectIds"].split(",") if x.strip()}
            oids = [o for o in oids if o in want]
        oids = [o for o in oids if self._match(q.get("where"), self.store[o]["attributes"])]
        if q.get("returnIdsOnly") == "true":
            return {"objectIdFieldName": self.oid, "objectIds": oids}
        off = int(q.get("resultOffset") or 0)
        n = min(int(q.get("resultRecordCount") or self.max_records), self.max_records)
        more = off + n < len(oids)
        feats = []
        for o in oids[off:off + n]:
            f = {"attributes": dict(self.store[o]["attributes"])}
            if q.get("returnGeometry") != "false":
                f["geometry"] = self._shape(self.store[o]["geometry"], q.get("returnZ") == "true",
                                            q.get("returnM") == "true")
            feats.append(f)
        out = {"features": feats, "exceededTransferLimit": more}
        if self.has_z and q.get("returnZ") == "true":
            out["hasZ"] = True
        if self.has_m and q.get("returnM") == "true":
            out["hasM"] = True
        return out

    # -- applyEdits --
    def _bad(self, kind, feature):
        names = {f["name"] for f in self.fields}
        unknown = set((feature or {}).get("attributes") or {}) - names
        if unknown:
            return "unknown field " + ", ".join(sorted(unknown))
        if self.fail and self.fail(kind, feature):
            return "the value is not allowed"
        return None

    @staticmethod
    def _no(msg, o=-1):
        return {"objectId": o, "success": False, "error": {"code": 1000, "description": msg}}

    def apply(self, q):
        adds = json.loads(q.get("adds") or "[]")
        updates = json.loads(q.get("updates") or "[]")
        deletes = [int(x) for x in (q.get("deletes") or "").split(",") if x.strip()]
        use = q.get("useGlobalIds") == "true"
        if use and not self.use_gids:
            return {"error": {"code": 400, "message": "useGlobalIds is not supported", "details": []}}
        res = {"addResults": [], "updateResults": [], "deleteResults": []}
        for f in adds:
            why = self._bad("add", f)
            gid = (f.get("attributes") or {}).get(self.gid) if use else None
            if use and not gid:
                why = "a GlobalID is missing"
            if gid and any(s["attributes"].get(self.gid) == gid for s in self.store.values()):
                why = "duplicate GlobalID"
            if why:
                res["addResults"].append(self._no(why))
                continue
            attrs = {k: v for k, v in f["attributes"].items() if k not in (self.oid, self.gid)}
            o = self.insert(attrs, f.get("geometry"), gid)
            r = {"objectId": o, "success": True}
            if self.gid:
                r["globalId"] = self.store[o]["attributes"][self.gid]
            res["addResults"].append(r)
        for f in updates:
            o = (f.get("attributes") or {}).get(self.oid)
            why = self._bad("update", f) or (None if o in self.store else "object is missing")
            if why:
                res["updateResults"].append(self._no(why, o))
                continue
            self.store[o]["attributes"].update({k: v for k, v in f["attributes"].items() if k != self.gid})
            if f.get("geometry"):
                self.store[o]["geometry"] = f["geometry"]
            res["updateResults"].append({"objectId": o, "success": True})
        for o in deletes:
            why = None if o in self.store else "object is missing"
            if self.fail and self.fail("delete", o):
                why = "delete refused"
            if why:
                res["deleteResults"].append(self._no(why, o))
                continue
            del self.store[o]
            res["deleteResults"].append({"objectId": o, "success": True})
        return res


class Server:
    """One layer at http://127.0.0.1:<port>/arcgis/rest/services/T/FeatureServer/0, served from a thread."""

    def __init__(self, layer):
        self.layer = layer
        self.tokens = []            # (host header, token) of every request that carried a token
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):  # noqa: N802
                self._go()

            def do_POST(self):  # noqa: N802
                self._go()

            def _go(self):
                u = urllib.parse.urlparse(self.path)
                q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query, keep_blank_values=True).items()}
                if self.command == "POST":
                    body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8")
                    q.update({k: v[-1] for k, v in urllib.parse.parse_qs(body, keep_blank_values=True).items()})
                if q.get("token"):
                    outer.tokens.append((self.headers.get("Host"), q["token"]))
                lyr = outer.layer
                with lyr.lock:
                    op = u.path[len(PATH):].strip("/") if u.path.startswith(PATH) else None
                    lyr.requests.append((op, q))
                    if op == "":
                        out = lyr.info()
                    elif op == "query":
                        try:
                            out = lyr.query(q)
                        except ValueError as e:
                            out = {"error": {"code": 400, "message": str(e)}}
                    elif op == "applyEdits":
                        if lyr.drop_before:
                            lyr.drop_before -= 1
                            self.close_connection = True
                            return
                        out = lyr.apply(q)
                        if lyr.drop_after:
                            lyr.drop_after -= 1
                            self.close_connection = True
                            return
                    else:
                        out = {"error": {"code": 404, "message": "not found"}}
                data = json.dumps(out).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.root = f"http://127.0.0.1:{self.port}/arcgis"
        self.url = f"http://127.0.0.1:{self.port}{PATH}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
