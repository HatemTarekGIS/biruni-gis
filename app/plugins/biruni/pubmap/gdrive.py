"""A published map in the publisher's own Google Drive: sign in, upload, share by link, pause, remove.

Sign-in: Biruni's own page (drive.biruni-gis.com/desktop/, signin_page.py) asks Google in the browser and hands the
permission to this PC's loopback address. Google's flow for desktop apps needs a client secret (tried 2026-12-16:
"client_secret is missing"), and a public repository cannot keep one. The only permission asked for is drive.file: the
files that Biruni itself made. It lasts an hour and lives in memory only; after that one more click signs in again.

Google sees an encrypted file with a name that says nothing about the map. Nothing here touches Qt widgets: every
call blocks, so the window runs it in a thread.
"""
import hmac
import html
import json
import os
import random
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

ONLINE = not os.environ.get("BIRUNI_PUBMAP_FILE_ONLY")      # False: the window only saves files
# tests point these at a fake on this PC
API = os.environ.get("BIRUNI_PUBMAP_API") or "https://www.googleapis.com"
SIGNIN_PAGE = os.environ.get("BIRUNI_PUBMAP_SIGNIN") or "https://drive.biruni-gis.com/desktop/"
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


# the last page of a sign-in, in the colours of the page before it (signin_page.py)
_BACK_CSS = (
    ":root{color-scheme:light dark;--bg:#f4eddd;--card:#fffaf0;--ink:#1f2933;--line:#ddd0b3;--teal:#0e7c74}"
    "@media(prefers-color-scheme:dark){:root{--bg:#14171b;--card:#1c2025;--ink:#e8eaed;--line:#333a42;--teal:#2cc5b4}}"
    "body{margin:0;min-height:100vh;display:grid;place-items:center;background:var(--bg);color:var(--ink);"
    'font:18px/1.6 "Segoe UI",system-ui,Roboto,"Noto Sans Arabic",Arial,sans-serif}'
    "main{box-sizing:border-box;width:min(460px,calc(100vw - 32px));padding:28px;background:var(--card);"
    "border:1px solid var(--line);border-radius:14px}"
    ".b{color:var(--teal);font-weight:600;font-size:14px;text-align:start}p{margin:8px 0 0}")


# ---- sign-in --------------------------------------------------------------------------------------------------------
class SignIn:
    """One sign-in: open .url in the browser, then wait() for the answer on this PC. The page there (signin_page.py)
    asks Google and sends the permission to this address only, in the body of one form: never in an address, so it is
    in no browser history. `state` is the proof that the answer belongs to this sign-in."""

    def __init__(self, page_text="", lang="en"):
        self.state = secrets.token_hex(16)
        self.answer, me = None, self
        code = lang.split("_")[0]
        page = (f'<!doctype html><html lang="{html.escape(code)}" dir="{"rtl" if code in ("ar", "fa") else "ltr"}">'
                '<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                f"<title>Biruni GIS</title><style>{_BACK_CSS}</style></head><body><main>"
                '<div class="b">Biruni GIS</div>'
                f"<p>{html.escape(page_text or 'You can close this page and return to Biruni.')}</p></main></body></html>").encode()

        class Back(BaseHTTPRequestHandler):
            timeout = 10

            def do_POST(self):
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = -1
                f = {}
                if 0 < n <= 8192 and self.path == "/" and self.headers.get("Host") == f"127.0.0.1:{me.port}":
                    f = urllib.parse.parse_qs(self.rfile.read(n).decode("ascii", "replace"), max_num_fields=8)
                f = {k: v[0] for k, v in f.items() if len(v) == 1}
                ok = me.answer is None and hmac.compare_digest(f.get("state", "").encode(), me.state.encode())
                if ok:                            # anything else is not our page's answer: the wait goes on
                    me.answer = f
                self._say(200 if ok else 404, page if ok else b"")

            def do_GET(self):
                self._say(404, b"")

            def _say(self, code, body):
                self.send_response(code)
                for k, v in (("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body))),
                             ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                             ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"),
                             ("Connection", "close")):
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_a):           # nothing of a sign-in is logged
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Back)
        self.server.timeout = 0.3
        self.port = self.server.server_port
        self.url = SIGNIN_PAGE + "#" + urllib.parse.urlencode({"port": self.port, "state": self.state, "lang": lang})

    def wait(self, cancelled=lambda: False, seconds=SIGN_IN_SECONDS):
        """-> {access, until}"""
        end = time.monotonic() + seconds
        try:
            while self.answer is None:
                if cancelled() or time.monotonic() > end:
                    raise DriveError("cancelled")
                self.server.handle_request()
        finally:
            self.server.server_close()
        token, e = self.answer.get("token", ""), self.answer.get("error", "")
        if not token or not re.fullmatch(r"[\x21-\x7e]{1,4096}", token):
            raise DriveError(e if e in ("denied", "scope") else "other", e[:60])
        try:
            secs = int(self.answer.get("seconds") or 3600)
        except ValueError:
            secs = 3600
        return {"access": token, "until": time.time() + max(0, min(secs, 3600)) - 60}


# ---- Drive ----------------------------------------------------------------------------------------------------------
class Drive:
    _memory = None             # the permission of this run: kept nowhere else, and Google ends it within an hour

    def __init__(self, sleep=time.sleep):
        self.sleep = sleep

    # -- the account --
    @classmethod
    def signed_in(cls):
        return bool(cls._memory and cls._memory["until"] > time.time())

    @classmethod
    def keep(cls, tokens):
        cls._memory = dict(tokens)

    @classmethod
    def forget(cls):
        """Sign out: this PC drops the permission. It is not cancelled at Google: the phone page of the same account
        would lose its permission too."""
        cls._memory = None

    def _token(self):
        if not Drive.signed_in():
            raise DriveError("signin")
        return Drive._memory["access"]

    # -- one call --
    def _call(self, method, url, body=None, headers=None, ok=(200, 204), timeout=60):
        """A call with the token; waits and tries again when Google is busy. -> (status, headers, data)"""
        if not url.startswith(API + "/"):         # an upload address that Google gave us, nothing else
            raise DriveError("other", "address")
        tries, token = 0, self._token()
        while True:
            st, h, data = _http(method, url, body, {**(headers or {}), "Authorization": "Bearer " + token}, timeout)
            if st in ok:
                return st, h, data
            why, msg = _reason(data)
            if st == 401:
                Drive.forget()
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
    def upload(self, data, file_id="", made=lambda fid: None, progress=lambda pct: None, cancelled=lambda: False,
               name=("biruni-map-", ".bmap")):
        """Put the encrypted file in Drive: a new file, or a new version of file_id. -> {id, rev}
        made(id) is called as soon as a new file exists, so that a failure after it loses nothing.
        name: the start and the end of the name of a new file (a dashboard: dashboard/pub_store.py)."""
        meta = {"mimeType": "application/octet-stream"}
        base = API + "/upload"
        if file_id:
            method, url, meta["trashed"] = "PATCH", base + self._file(file_id), False
        else:
            method, url, meta["name"] = "POST", base + "/drive/v3/files", f"{name[0]}{secrets.token_hex(4)}{name[1]}"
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

    def publish(self, data, file_id="", made=lambda fid: None, progress=lambda pct: None, cancelled=lambda: False,
                name=("biruni-map-", ".bmap")):
        """Upload, share, drop the old versions. -> {id, rev, old: versions that could not be deleted}
        A new file that the organisation does not let us share is deleted again."""
        r = self.upload(data, file_id, made, progress, cancelled, name)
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
