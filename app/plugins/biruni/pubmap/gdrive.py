"""A published map in the publisher's own Google Drive: sign in, upload, share by link, pause, remove.

Sign-in: Google's flow for desktop apps (browser, loopback address, PKCE). No client secret exists in Biruni: this
repository is public. The only permission asked for is drive.file: the files that Biruni itself made. The refresh
token is kept encrypted for this Windows user (DPAPI), or only in memory when that is not possible.

Google sees an encrypted file with a name that says nothing about the map. Nothing here touches Qt widgets: every
call blocks, so the window runs it in a thread.
"""
import base64
import hashlib
import hmac
import html
import json
import os
import random
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

# The "Desktop app" client of the Google Cloud project biruni-gis. Empty: publishing online is not offered.
CLIENT_ID = os.environ.get("BIRUNI_PUBMAP_CLIENT") or ""
SCOPE = "https://www.googleapis.com/auth/drive.file"
# tests point these at a fake on this PC
API = os.environ.get("BIRUNI_PUBMAP_API") or "https://www.googleapis.com"
AUTH = os.environ.get("BIRUNI_PUBMAP_AUTH") or "https://accounts.google.com/o/oauth2/v2/auth"
OAUTH = os.environ.get("BIRUNI_PUBMAP_OAUTH") or "https://oauth2.googleapis.com"
SETTING = "biruni/pubmap/drive"
CHUNK = 1024 * 1024            # a multiple of 256 KiB, as Drive asks
SIGN_IN_SECONDS = 300
RETRY = (2, 8)                 # seconds before the second and the third try, plus up to one at random
BUSY = {"rateLimitExceeded", "userRateLimitExceeded", "backendError", "internalError", "sharingRateLimitExceeded"}


class DriveError(Exception):
    """code: offline | signin | denied | scope | full | forbidden | gone | busy | cancelled | other"""

    def __init__(self, code, detail=""):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_a, **_k):      # a token never follows a redirect to another address
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def _b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _http(method, url, body=None, headers=None, timeout=60):
    """-> (status, headers, body bytes). Only a connection that fails raises."""
    req = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": "Biruni-GIS", **(headers or {})})
    try:
        with _opener.open(req, timeout=timeout) as r:
            return r.status, r.headers, r.read(4_000_000)
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers, e.read(200_000)
    except (OSError, ValueError) as e:          # URLError is an OSError
        raise DriveError("offline", str(e)) from e


def _json(data):
    try:
        d = json.loads(data or b"{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _reason(data):
    """-> (Google's reason word, its message)"""
    err = _json(data).get("error")
    if not isinstance(err, dict):
        return str(err or ""), ""
    first = (err.get("errors") or [{}])[0]
    return str(first.get("reason") or err.get("status") or ""), str(err.get("message") or "")


# ---- sign-in --------------------------------------------------------------------------------------------------------
class SignIn:
    """One sign-in: open .url in the browser, then wait() for the answer on this PC."""

    def __init__(self, page_text=""):
        self.state, self.verifier = secrets.token_hex(16), _b64u(secrets.token_bytes(48))
        self.answer, me = None, self
        page = ('<!doctype html><html dir="auto"><head><meta charset="utf-8"><title>Biruni GIS</title></head>'
                '<body style="font:18px system-ui,Segoe UI,sans-serif;text-align:center;padding:15vh 20px">'
                f"<p>{html.escape(page_text or 'You can close this page and return to Biruni.')}</p></body></html>").encode()

        class Back(BaseHTTPRequestHandler):
            timeout = 10

            def do_GET(self):
                u = urllib.parse.urlsplit(self.path)
                q = urllib.parse.parse_qs(u.query)
                ok = (u.path == "/" and self.headers.get("Host") == f"127.0.0.1:{me.port}"
                      and len(q.get("state", [])) == 1 and me.answer is None
                      and hmac.compare_digest(q["state"][0].encode(), me.state.encode()))
                if ok:                            # anything else is not Google's answer: the wait goes on
                    me.answer = {k: v[0] for k, v in q.items() if len(v) == 1}
                self.send_response(200 if ok else 404)
                for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(page) if ok else 0)),
                             ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                             ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"),
                             ("Connection", "close")):
                    self.send_header(k, v)
                self.end_headers()
                if ok:
                    self.wfile.write(page)

            def log_message(self, *_a):           # the address holds the code: never logged
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Back)
        self.server.timeout = 0.3
        self.port = self.server.server_port
        self.redirect = f"http://127.0.0.1:{self.port}"
        self.url = AUTH + "?" + urllib.parse.urlencode({
            "client_id": CLIENT_ID, "redirect_uri": self.redirect, "response_type": "code", "scope": SCOPE,
            "state": self.state, "code_challenge_method": "S256", "prompt": "select_account",
            "code_challenge": _b64u(hashlib.sha256(self.verifier.encode()).digest())})

    def wait(self, cancelled=lambda: False, seconds=SIGN_IN_SECONDS):
        """-> {access, until, refresh}"""
        end = time.monotonic() + seconds
        try:
            while self.answer is None:
                if cancelled() or time.monotonic() > end:
                    raise DriveError("cancelled")
                self.server.handle_request()
        finally:
            self.server.server_close()
        if "code" not in self.answer:
            raise DriveError("denied" if self.answer.get("error") == "access_denied" else "other",
                             self.answer.get("error", ""))
        return _tokens({"grant_type": "authorization_code", "code": self.answer["code"],
                        "redirect_uri": self.redirect, "code_verifier": self.verifier})


def _tokens(form):
    st, _h, data = _http("POST", OAUTH + "/token", urllib.parse.urlencode(dict(form, client_id=CLIENT_ID)).encode(),
                         {"Content-Type": "application/x-www-form-urlencoded"})
    d = _json(data)
    if st != 200 or not d.get("access_token"):
        raise DriveError("signin" if st in (400, 401) else "other", f"{st} {d.get('error_description') or d.get('error') or ''}")
    if "scope" in d and SCOPE not in str(d["scope"]).split():
        raise DriveError("scope")                 # the box on Google's page was not ticked
    return {"access": d["access_token"], "until": time.time() + min(int(d.get("expires_in") or 3600), 3600) - 60,
            "refresh": d.get("refresh_token") or form.get("refresh_token") or ""}


# ---- Drive ----------------------------------------------------------------------------------------------------------
class Drive:
    _memory = None             # the tokens of this run

    def __init__(self, sleep=time.sleep):
        self.sleep = sleep

    # -- the account --
    @classmethod
    def signed_in(cls):
        return bool(cls._memory or cls._kept())

    @staticmethod
    def _kept():
        from qgis.core import QgsSettings

        from ..field_photos.tunnel import unprotect

        try:
            return unprotect(QgsSettings().value(SETTING, "") or "")
        except (TypeError, ValueError):
            return ""

    @classmethod
    def keep(cls, tokens):
        from qgis.core import QgsSettings

        from ..field_photos.tunnel import protect

        cls._memory = dict(tokens)
        if tokens.get("refresh") and sys.platform == "win32":      # only where it can be encrypted
            try:
                QgsSettings().setValue(SETTING, protect(tokens["refresh"]))
            except OSError:
                pass

    @classmethod
    def forget(cls):
        """Sign out: Google cancels the permission and this PC drops it, even with no connection."""
        from qgis.core import QgsSettings

        tok = (cls._memory or {}).get("refresh") or cls._kept() or (cls._memory or {}).get("access")
        cls._memory = None
        QgsSettings().remove(SETTING)
        if tok:
            try:
                return _http("POST", OAUTH + "/revoke", urllib.parse.urlencode({"token": tok}).encode(),
                             {"Content-Type": "application/x-www-form-urlencoded"}, timeout=15)[0] == 200
            except DriveError:
                return False
        return True

    def _token(self, fresh=False):
        m = Drive._memory
        if m and not fresh and m["until"] > time.time():
            return m["access"]
        refresh = (m or {}).get("refresh") or self._kept()
        if not refresh:
            raise DriveError("signin")
        Drive._memory = _tokens({"grant_type": "refresh_token", "refresh_token": refresh})
        return Drive._memory["access"]

    # -- one call --
    def _call(self, method, url, body=None, headers=None, ok=(200, 204), timeout=60):
        """A call with the token; waits and tries again when Google is busy. -> (status, headers, data)"""
        if not url.startswith(API + "/"):         # an upload address that Google gave us, nothing else
            raise DriveError("other", "address")
        tries, renewed, token = 0, False, self._token()
        while True:
            st, h, data = _http(method, url, body, {**(headers or {}), "Authorization": "Bearer " + token}, timeout)
            if st in ok:
                return st, h, data
            why, msg = _reason(data)
            if st == 401 and not renewed:
                renewed, token = True, self._token(fresh=True)
                continue
            if (st in (429, 500, 502, 503, 504) or why in BUSY) and tries < len(RETRY):
                self.sleep(RETRY[tries] + random.random())
                tries += 1
                continue
            code = ("signin" if st == 401 else "gone" if st == 404 else "busy" if st in (429, 500, 502, 503, 504) or why in BUSY
                    else "full" if why in ("storageQuotaExceeded", "quotaExceeded") else "forbidden" if st == 403 else "other")
            raise DriveError(code, f"{st} {why} {msg}".strip())

    def _send(self, method, path, obj, **kw):
        return _json(self._call(method, API + path, json.dumps(obj).encode(), {"Content-Type": "application/json; charset=UTF-8"}, **kw)[2])

    def _get(self, path):
        return _json(self._call("GET", API + path)[2])

    @staticmethod
    def _file(fid):
        return "/drive/v3/files/" + urllib.parse.quote(fid, safe="")

    def account(self):
        """-> the address of the Google account in use (shown in the window, kept nowhere)"""
        u = self._get("/drive/v3/about?fields=user(emailAddress,displayName)").get("user") or {}
        return str(u.get("emailAddress") or u.get("displayName") or "")

    # -- the map --
    def upload(self, data, file_id="", made=lambda fid: None, progress=lambda pct: None, cancelled=lambda: False):
        """Put the encrypted file in Drive: a new file, or a new version of file_id. -> {id, rev}
        made(id) is called as soon as a new file exists, so that a failure after it loses nothing."""
        meta = {"mimeType": "application/octet-stream"}
        base = API + "/upload"
        if file_id:
            method, url, meta["trashed"] = "PATCH", base + self._file(file_id), False
        else:
            method, url, meta["name"] = "POST", base + "/drive/v3/files", f"biruni-map-{secrets.token_hex(4)}.bmap"
        _s, h, _d = self._call(method, url + "?uploadType=resumable&fields=id,headRevisionId", json.dumps(meta).encode(), {
            "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "application/octet-stream",
            "X-Upload-Content-Length": str(len(data))})
        to, at, total = h.get("Location") or "", 0, len(data)
        while True:
            if cancelled():
                raise DriveError("cancelled")
            part = data[at:at + CHUNK]
            st, h, body = self._call("PUT", to, part, {"Content-Type": "application/octet-stream",
                                     "Content-Range": f"bytes {at}-{at + len(part) - 1}/{total}"}, ok=(200, 201, 308), timeout=180)
            if st != 308:
                break
            got = (h.get("Range") or "").rpartition("-")[2]       # what Drive has so far; none of it: no Range
            new = int(got) + 1 if got.isdigit() else 0
            if not at < new <= total:
                raise DriveError("other", "upload")
            at = new
            progress(int(at * 100 / total))
        d = _json(body)
        if not d.get("id"):
            raise DriveError("other", "upload")
        if not file_id:
            made(d["id"])
        progress(100)
        return {"id": d["id"], "rev": str(d.get("headRevisionId") or "")}

    def _public(self, fid):
        d = self._get(self._file(fid) + "/permissions?pageSize=100&fields=permissions(id,type)")
        return [p["id"] for p in d.get("permissions") or [] if p.get("type") == "anyone"]

    def share(self, fid):
        """Whoever has the link may read the (encrypted) file. Does not appear in searches."""
        if not self._public(fid):
            self._send("POST", self._file(fid) + "/permissions?fields=id",
                       {"role": "reader", "type": "anyone", "allowFileDiscovery": False})

    def pause(self, fid):
        for p in self._public(fid):
            self._call("DELETE", API + self._file(fid) + "/permissions/" + urllib.parse.quote(p, safe=""), ok=(200, 204, 404))
        if self._public(fid):
            raise DriveError("other", "still shared")

    def remove(self, fid):
        """Delete for good (not to the trash). A file that is gone already is fine."""
        self._call("DELETE", API + self._file(fid), ok=(200, 204, 404))

    def drop_old(self, fid, keep):
        """Drive keeps old versions for 30 days: delete them. -> how many are left"""
        left = 0
        d = self._get(self._file(fid) + "/revisions?pageSize=200&fields=revisions(id)")
        for r in d.get("revisions") or []:
            if not keep or r.get("id") == keep:
                continue
            try:
                self._call("DELETE", API + self._file(fid) + "/revisions/" + urllib.parse.quote(str(r["id"]), safe=""), ok=(200, 204, 404))
            except DriveError:
                left += 1
        return left

    def publish(self, data, file_id="", made=lambda fid: None, progress=lambda pct: None, cancelled=lambda: False):
        """Upload, share, drop the old versions. -> {id, rev, old: versions that could not be deleted}
        A new file that the organisation does not let us share is deleted again."""
        r = self.upload(data, file_id, made, progress, cancelled)
        try:
            self.share(r["id"])
        except DriveError as e:
            if e.code == "forbidden" and not file_id:
                try:
                    self.remove(r["id"])
                    made("")
                except DriveError:
                    pass
            raise
        try:
            r["old"] = self.drop_old(r["id"], r["rev"]) if file_id else 0
        except DriveError:
            r["old"] = 1
        return r
