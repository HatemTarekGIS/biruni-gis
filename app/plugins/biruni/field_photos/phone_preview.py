"""A live picture of the phone page for the form and template designers.

Biruni has no Chromium inside its own process (see bridge.py). The picture is made by a helper process,
phone_preview_host.py, that renders the real phone page (the one the phones open) offscreen at 390 x 844 and answers
with PNG frames; this module is the Biruni side:

  preview_html()       the phone page for the preview, built once: no connection key, a base address that cannot be
                       reached, a CSP with no connect-src (the page can send nothing) and img-src blob: only
  DRIVER_JS            runs in that page; __pv.apply(state) calls only the page's own functions (setLang, drawKinds,
                       drawForm, setGuide, capSelectJob, capOpen ...) and returns a text digest {dir, labels, counts}
  PreviewHost          the helper process (one shared per session, ended after ~10 idle minutes)
  PhonePreviewPanel    the widget: set_form / set_schema / show_item / set_brand / set_theme, a 150 ms debounce, lazy start

Six layers keep the page from sending anything: the base address https://preview.invalid/p/, no #k, the CSP, a
request interceptor + refused navigations, an off-the-record profile with every permission denied, and the helper
resolving no host name. BIRUNI_NO_PREVIEW=1 turns the preview off.

The state the panel sends (see DRIVER_JS):
  {lang, theme: light|dark, mode: intro|form|cap, form, kinds, cap: cap_payload([new_job(draft, "PREVIEW1")]),
   screen, node, brand, logo}
"""
import atexit
import base64
import collections
import hashlib
import json
import os
import re
import struct
import subprocess
import threading
import time

from qgis.PyQt.QtCore import QCoreApplication, QTimer, Qt, pyqtSignal
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import QLabel, QVBoxLayout, QWidget

from ..i18n import tr
from ..safe_text import bar_text

BASE_URL = "https://preview.invalid/p/"
MAGIC = b"BPV1"
JOB_ID = "PREVIEW1"
READY_TIMEOUT = 8.0
IDLE_SECONDS = 600.0
DEBOUNCE_MS = 150

# Whether the page runs inside the browser's sandbox (None: not started yet). An engine installed before
# scripts/patch_engine.py placed the sandbox's libraries runs the page without it: our own page only, but it is
# said once on the screen and written in the problem report (support.system_info).
SANDBOX = {"sandboxed": None, "told": False}


def sandbox_warning():
    """The one-time warning text when the preview page runs without the sandbox, else ''."""
    return tr("This installation runs the preview page without the browser sandbox. Reinstall Biruni to fix it.") \
        if SANDBOX["sandboxed"] is False else ""


def _tell_no_sandbox():
    if SANDBOX["sandboxed"] is not False or SANDBOX["told"]:
        return
    SANDBOX["told"] = True
    text = sandbox_warning()
    try:
        from qgis.core import Qgis, QgsMessageLog

        QgsMessageLog.logMessage(text, "Biruni", Qgis.MessageLevel.Warning)
    except Exception:  # noqa: BLE001 - the log is only a record
        pass
    try:
        from qgis.utils import iface

        if iface is not None:
            iface.messageBar().pushWarning("Biruni", bar_text(text))
    except Exception:  # noqa: BLE001 - no window (a test, a batch run): the log line is enough
        pass

# the page's own names that DRIVER_JS uses; the test makes sure each one is still declared in the page
PAGE_SYMBOLS = ("setLang", "drawKinds", "drawForm", "setGuide", "capSelectJob", "capOpen", "capCloseSheet", "capDraw",
                "capSchema", "capTree", "capEnsureMin", "capStateKey", "checkIosGate", "updatePersistBanner",
                "status", "keep", "pick", "KINDS", "FORM", "CAPJOB", "CAPST", "ROOM", "started", "persistRefused")


# ---- the page --------------------------------------------------------------------------------------------
_html = None
_html_lock = threading.Lock()


def _with_preview_csp(page):
    """The phone page with a CSP in a <meta>: only its own inline script and style run (by SHA-256), pictures only from
    blob:, and no connect-src, so a script (the page's own, or an injected one) can open no connection at all."""
    def sha(tag):
        body = page.split(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0]
        return "'sha256-" + base64.b64encode(hashlib.sha256(body.encode("utf-8")).digest()).decode() + "'"

    assert page.count("<script>") == 1 and page.count("<style>") == 1 and "<script " not in page, "one inline script"
    csp = "; ".join(["default-src 'none'", f"script-src {sha('script')}", f"style-src {sha('style')}",
                     "img-src blob:", "media-src blob:", "frame-src 'none'", "base-uri 'none'", "form-action 'none'"])
    meta = f'<meta http-equiv="Content-Security-Policy" content="{csp}">'
    return page.replace('<meta charset="utf-8">', '<meta charset="utf-8">' + meta, 1)


def build_html():
    """The preview page (not cached): the hosted phone page with every language, with its links to the manifest and
    icons taken out (nothing may be fetched) and the preview CSP."""
    from . import bridge
    from .server import all_phone_texts

    page = bridge.phone_page(all_phone_texts())
    page = re.sub(r'<link rel="(?:manifest|icon|apple-touch-icon)"[^>]*>\n?', "", page)
    return _with_preview_csp(page)


def preview_html():
    """The preview page, built once and kept (building it reads every language file)."""
    global _html
    with _html_lock:
        if _html is None:
            _html = build_html()
        return _html


def warm():
    """Build the page in a thread, so that the first preview does not wait for it."""
    t = threading.Thread(target=preview_html, daemon=True)
    t.start()
    return t


# ---- the driver, run inside the page ---------------------------------------------------------------------
DRIVER_JS = r"""
(function(){
const el=id=>document.getElementById(id);
const text=e=>e?String(e.textContent||'').trim():'';
const vis=e=>!!e&&!e.closest('.hide');
const SPECIAL='*::-webkit-scrollbar{display:none!important}html,body{overflow-x:hidden!important}#driveCard{display:none!important}';
/* the page's own palettes, read from its stylesheet (Chromium's idea of the system colour scheme is not stable) */
let LIGHT=':root{color-scheme:light}',DARK=':root{color-scheme:dark}';
try{for(const sh of document.styleSheets){for(const r of sh.cssRules){
 if(r.type===1&&r.selectorText===':root'&&LIGHT.length<40)LIGHT=r.cssText+':root{color-scheme:light}';
 else if(r.type===4&&/prefers-color-scheme:\s*dark/.test(r.conditionText||'')&&r.cssRules[0])DARK=r.cssRules[0].cssText+':root{color-scheme:dark}'}}}catch(e){}
function paint(dark){try{if(!window.__pvSheet)window.__pvSheet=new CSSStyleSheet();
 window.__pvSheet.replaceSync((dark?DARK:LIGHT)+SPECIAL);document.adoptedStyleSheets=[window.__pvSheet]}catch(e){}}
function find(t,id){let hit=null;const walk=it=>{if(!it)return;
  if(it.id===id&&it.kind!=='repeat'&&!hit)hit=it;
  for(const s of it.instances||[])walk(s);for(const c of it.children||[])walk(c)};
 for(const r of t.roots)walk(r);
 if(!hit){const walk2=it=>{if(!it||hit)return;if(it.id===id)hit=it;for(const s of it.instances||[])walk2(s);for(const c of it.children||[])walk2(c)};
  for(const r of t.roots)walk2(r)}
 return hit}
/* a repeated node with no instance yet (minimum 0) is given one in the page's state, so that its questions can be
   shown (the page's own capAdd would also queue a snapshot to send, which this page must never do) */
function ensure(nodes,pIid,id,depth){if(depth>8)return;
 for(const n of nodes||[]){
  if(n.repeat){let live=Object.keys(CAPST.inst).filter(i=>CAPST.inst[i].n===n.id&&(CAPST.inst[i].p||'')===pIid&&!CAPST.inst[i].del);
   if(!live.length&&(n.id===id||hasNode(n.nodes,id))){const a='pv'+(++window.__pvN);
    CAPST.inst[a]={n:n.id,p:pIid,o:1,t:Date.now(),del:0};live=[a];if(n.nodes)capEnsureMin(n.nodes,a)}
   for(const i of live)ensure(n.nodes,i,id,depth+1)}
  else ensure(n.nodes,pIid,id,depth+1)}}
function hasNode(nodes,id){for(const n of nodes||[]){if(n.id===id||hasNode(n.nodes,id))return true}return false}
function digest(){
 const lbl=l=>{const f=l.firstChild;return String(f&&f.nodeType===3?f.textContent:l.textContent).trim()};
 const fields=[...document.querySelectorAll('#form .fld .lbl')].map(lbl);
 const kinds=[...document.querySelectorAll('#kinds button')].map(text);
 const rows=[...document.querySelectorAll('#capTree .cbtn')].map(b=>text(b.firstElementChild||b));
 const sheetOpen=vis(el('capSheet'))&&!el('capSheet').classList.contains('hide');
 const sheet=sheetOpen?{path:text(el('capPath')),labels:[...document.querySelectorAll('#capForm .fld .lbl')].map(lbl)}:null;
 const cap=vis(el('capCard'));
 const st=c=>document.querySelectorAll('#capTree .cst.'+c).length;
 return {dir:document.documentElement.dir,lang:document.documentElement.lang,
  mode:window.__pvMode||'',started:started,
  labels:cap?rows:fields,kinds:kinds,sheet:sheet,progress:text(el('capProg')),
  form:vis(el('formCard')),cap:cap,intro:vis(el('intro')),
  counts:{fields:fields.length,kinds:kinds.length,rows:rows.length,ok:st('ok'),no:st('no'),sk:st('sk'),
   sheetFields:sheet?sheet.labels.length:0},
  brand:typeof brApply==='function'}}
function apply(s){
 s=s||{};const out={ok:true,warn:[]};
 try{
  const mode=['intro','form','cap'].includes(s.mode)?s.mode:'intro';
  const y=window.scrollY,same=window.__pvMode===mode;window.__pvMode=mode;
  paint(s.theme==='dark');
  KINDS=Array.isArray(s.kinds)?s.kinds.map(String):[];FORM=Array.isArray(s.form)?s.form:[];
  const cap=mode==='cap'&&s.cap&&Array.isArray(s.cap.jobs)&&s.cap.jobs.length?s.cap:null;
  if(cap)for(const j of cap.jobs){keep(capStateKey(j.id),null)}
  keep('biruni-cap-job-'+ROOM,null);
  persistRefused=false;
  setGuide({v:1,items:[],cap:cap});
  const L=pick(s.lang||'en')||'en';
  setLang(L);drawKinds();drawForm();
  if(cap){const first=cap.jobs[0].id;if(CAPJOB!==first)capSelectJob(first);capCloseSheet();
   const sc=capSchema();
   if(s.node&&sc&&CAPST){ensure(sc.nodes,'',s.node,0);
    const it=find(capTree(sc,CAPST,[]),s.node);
    if(it){capOpen(it.k)}else out.warn.push('node not found: '+s.node)}
   capDraw()}
  else{capCloseSheet()}
  started=mode!=='intro'&&s.screen!=='intro';document.body.classList.toggle('working',started);
  checkIosGate();updatePersistBanner();
  try{status(true,'connected')}catch(e){}
  if(typeof brApply==='function'){try{brApply(s.brand||null,s.logo||'')}catch(e){out.warn.push('brApply: '+e)}}
  /* the form: always show the question being edited (else the top of the form), never a stale scroll */
  if(mode==='form'&&started){const c=el('formCard'),fl=el('form')?el('form').querySelectorAll('.fld'):[];
   const i=typeof s.focus==='number'&&fl.length?Math.min(s.focus,fl.length-1):-1;window.scrollTo(0,0);
   if(i>=0)fl[i].scrollIntoView({block:'center'});else if(c){c.scrollIntoView({block:'start'});window.scrollBy(0,-8)}}
  else if(!same){const c=el(mode==='cap'?'capCard':mode==='form'?'formCard':null);
   window.scrollTo(0,0);if(c&&started){c.scrollIntoView({block:'start'});window.scrollBy(0,-8)}}
  else window.scrollTo(0,y);
  out.digest=digest();
 }catch(e){out.ok=false;out.error=String(e&&e.message||e)}
 return out.ok?Object.assign(out.digest,{ok:true,warn:out.warn}):out}
window.__pvN=window.__pvN||0;
window.__pv={v:1,apply:apply,digest:digest};
return 'ok'})()
"""


# ---- the helper process ----------------------------------------------------------------------------------
def host_script():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "phone_preview_host.py")


def _read_exact(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return buf


def read_frame(stream):
    """One message from the helper: (header dict, body bytes). Raises EOFError when the helper has ended."""
    if _read_exact(stream, 4) != MAGIC:
        raise ValueError("bad frame")
    head = json.loads(_read_exact(stream, struct.unpack(">I", _read_exact(stream, 4))[0]).decode("utf-8"))
    n = struct.unpack(">I", _read_exact(stream, 4))[0]
    return head, (_read_exact(stream, n) if n else b"")


class PreviewHost:
    """The helper process. start() returns at once; the helper tells `ready` when its page is loaded. Messages are
    kept in `inbox` and given to the listeners (from the reader thread). status(): off | starting | ready | failed."""

    def __init__(self, idle=IDLE_SECONDS, ready_timeout=READY_TIMEOUT, test=False, html=None):
        self.idle, self.ready_timeout, self.test = idle, ready_timeout, test
        self.html = html   # the tests give a page of their own (for example one without the CSP)
        self.proc = None
        self.sandboxed = None      # True / False once the helper was started
        self.ready = False
        self.failed = False
        self.error = ""
        self.idle_stopped = False
        self.stopping = False
        self.log = collections.deque(maxlen=400)
        self.inbox = collections.deque(maxlen=40)
        self.listeners = []
        self.starts = 0
        self.started_at = 0.0
        self.last_use = time.monotonic()
        self._next = 0
        self._lock = threading.RLock()
        self._cv = threading.Condition()
        self._wlock = threading.Lock()
        self._idle_thread = None

    # -- lifecycle
    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def status(self):
        with self._lock:
            if self.failed:
                return "failed"
            if self.alive():
                if not self.ready and time.monotonic() - self.started_at > self.ready_timeout:
                    self._fail("the preview did not start in time")
                    return "failed"
                return "ready" if self.ready else "starting"
            return "off"

    def start(self):
        """Start the helper if it is not running (not after a failure). Does not wait."""
        with self._lock:
            if self.failed or self.alive():
                return not self.failed
            from .bridge import python_exe, sandbox_ready
            from .tunnel import NO_WINDOW, _Job
            from . import tunnel

            exe = python_exe()
            if exe is None:
                self._fail("python.exe not found")
                return False
            # no host name resolves in the page's process; the page has no connection key and no way out anyway
            flags = "--disable-gpu --host-resolver-rules=\"MAP * ~NOTFOUND\" --disable-background-networking"
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS=flags)
            env.pop("QTWEBENGINE_DISABLE_SANDBOX", None)
            if self.test:
                env["BIRUNI_PREVIEW_TEST"] = "1"
            self.sandboxed = bool(sandbox_ready(exe))
            SANDBOX["sandboxed"] = self.sandboxed
            if not self.sandboxed:
                env["QTWEBENGINE_CHROMIUM_FLAGS"] = flags + " --no-sandbox"
                env["QTWEBENGINE_DISABLE_SANDBOX"] = "1"
            try:
                self.proc = subprocess.Popen([exe, "-I", host_script()], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             creationflags=NO_WINDOW, env=env)
            except OSError as e:
                self._fail(f"cannot start the preview: {e}")
                return False
            try:
                if tunnel._JOB is None:
                    tunnel._JOB = _Job()
                tunnel._JOB.add(self.proc)
            except Exception:  # noqa: BLE001 - a safety net; stop() still ends it
                pass
            self.ready = False
            self.error = ""
            self.idle_stopped = False
            self.stopping = False
            self.started_at = time.monotonic()
            self.last_use = self.started_at
            self.starts += 1
            proc = self.proc
            threading.Thread(target=self._read_out, args=(proc,), daemon=True).start()
            threading.Thread(target=self._read_err, args=(proc,), daemon=True).start()
            threading.Thread(target=self._boot, args=(proc,), daemon=True).start()
            if self._idle_thread is None:
                self._idle_thread = threading.Thread(target=self._idle_loop, daemon=True)
                self._idle_thread.start()
            return True

    def ensure(self, timeout=None):
        """start(), then wait until the page is ready (or the helper failed / the timeout). True when ready."""
        timeout = self.ready_timeout if timeout is None else timeout
        self.start()
        end = time.monotonic() + timeout
        with self._cv:
            while time.monotonic() < end:
                st = self.status()
                if st == "ready":
                    return True
                if st in ("failed", "off"):
                    return False
                self._cv.wait(0.1)
        return self.status() == "ready"

    def stop(self):
        with self._lock:
            self.stopping = True
            proc, self.proc, self.ready = self.proc, None, False
        if proc is None:
            return
        try:
            proc.stdin.write(b'{"cmd":"quit"}\n')
            proc.stdin.flush()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(3)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()
        for s in (proc.stdin, proc.stdout, proc.stderr):
            try:
                s.close()
            except (OSError, ValueError):
                pass

    def _fail(self, why):
        self.failed, self.error, self.ready = True, why, False
        proc = self.proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        self._notify({"ev": "exit", "id": None, "meta": {"error": why}}, b"")

    # -- reading
    def _boot(self, proc):
        try:
            self.send({"cmd": "load", "html": self.html or preview_html(), "base": BASE_URL, "driver": DRIVER_JS}, proc=proc)
        except Exception as e:  # noqa: BLE001
            self._fail(f"cannot start the preview: {e}")

    def _read_out(self, proc):
        try:
            while True:
                head, body = read_frame(proc.stdout)
                if head.get("ev") == "ready" and proc is self.proc:
                    self.ready = True
                self._notify(head, body)
        except (EOFError, ValueError, OSError):
            pass
        code = proc.poll() if proc.poll() is not None else proc.wait()
        if proc is self.proc and not self.stopping:
            with self._lock:
                if not self.failed:
                    self.failed, self.error, self.ready = True, f"the preview process ended ({code})", False
            self._notify({"ev": "exit", "id": None, "meta": {"error": self.error, "code": code}}, b"")

    def _read_err(self, proc):
        try:
            for raw in iter(proc.stderr.readline, b""):
                self.log.append(raw.decode("utf-8", "replace").rstrip())
        except (OSError, ValueError):
            pass

    def _notify(self, head, body):
        with self._cv:
            self.inbox.append((head, body))
            self._cv.notify_all()
        for fn in list(self.listeners):
            try:
                fn(head, body)
            except RuntimeError:  # a widget that no longer exists
                self.remove_listener(fn)
            except Exception:  # noqa: BLE001
                pass

    def add_listener(self, fn):
        if fn not in self.listeners:
            self.listeners.append(fn)

    def remove_listener(self, fn):
        try:
            self.listeners.remove(fn)
        except ValueError:
            pass

    # -- talking
    def send(self, cmd, proc=None):
        """Send a command (a dict); returns its id. Raises OSError when the helper is not there."""
        proc = proc or self.proc
        if proc is None or proc.poll() is not None:
            raise OSError("the preview process is not running")
        with self._lock:
            self._next += 1
            rid = self._next
        self.last_use = time.monotonic()
        line = json.dumps(dict(cmd, id=rid), ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"
        with self._wlock:
            proc.stdin.write(line)
            proc.stdin.flush()
        return rid

    def wait_event(self, ev, rid=None, timeout=10.0, after=0):
        """The first message with this event (and id) in the inbox, waiting up to `timeout`; (head, body) or None."""
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                for head, body in list(self.inbox):
                    if head.get("ev") == ev and (rid is None or head.get("id") == rid) and (head.get("id") or 0) >= after:
                        return head, body
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(min(left, 0.1))

    def request(self, cmd, timeout=10.0):
        """Send `cmd`, wait for its answer (frame / error / eval / skip): (head, body) or None."""
        rid = self.send(cmd)
        end = time.monotonic() + timeout
        with self._cv:
            while True:
                for head, body in list(self.inbox):
                    if head.get("id") == rid and head.get("ev") in ("frame", "error", "eval", "skip"):
                        return head, body
                if self.failed or not self.alive():
                    return None
                left = end - time.monotonic()
                if left <= 0:
                    return None
                self._cv.wait(min(left, 0.1))

    def touch(self):
        self.last_use = time.monotonic()

    def _idle_loop(self):
        while True:
            time.sleep(max(0.05, min(2.0, self.idle / 4)))
            if self.alive() and self.ready and time.monotonic() - self.last_use > self.idle:
                self.idle_stopped = True
                self.stop()


_shared = None
_shared_lock = threading.Lock()


def shared_host():
    """The one helper of this Biruni session."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = PreviewHost()
            atexit.register(_shared.stop)
        return _shared


def enabled():
    return os.environ.get("BIRUNI_NO_PREVIEW", "") != "1"


# ---- the widget ------------------------------------------------------------------------------------------
class PhonePreviewPanel(QWidget):
    """The phone, live. Nothing starts until the panel is first shown; every set_* is debounced by 150 ms and an
    invalid draft keeps the last picture (the reason is in `error`)."""

    _msg = pyqtSignal(object, bytes)
    changed = pyqtSignal()

    def __init__(self, parent=None, host=None, lang=None):
        super().__init__(parent)
        self._host = host
        self._lang = lang
        self.state = {"lang": self._code(lang), "theme": "light", "mode": "intro", "form": [], "kinds": [], "cap": None,
                      "screen": None, "node": None, "brand": None, "logo": ""}
        self.error = ""
        self.fallback = ""
        self.digest = None
        self.frames = 0
        self.seq = 0            # the last state sent
        self.settled = 0        # the last state answered (a picture or an error)
        self._ids = {}
        self._dirty = False
        self._started = False
        self._pm = None
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(DEBOUNCE_MS)
        self._debounce.timeout.connect(self._flush)
        self._watch = QTimer(self)
        self._watch.setInterval(300)
        self._watch.timeout.connect(self._check)
        self._msg.connect(self._on_msg)
        self.setMinimumSize(200, 420)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pic.setMinimumSize(1, 1)
        self.line = QLabel()
        self.line.setWordWrap(True)
        self.line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.pic, 1)
        lay.addWidget(self.line)
        self.pic.hide()
        if not enabled():
            self._show_line(tr("Live preview is turned off."), True)

    @staticmethod
    def _code(lang):
        if lang:
            return lang
        try:
            from ..i18n import lang as current
            return current() or "en"
        except Exception:  # noqa: BLE001
            return "en"

    @property
    def host(self):
        if self._host is None:
            self._host = shared_host()
        return self._host

    # -- what to show
    def set_form(self, form, kinds=(), focus=None):
        try:
            from .server import clean_form
            if not isinstance(form, (list, tuple)):
                raise ValueError("the form is not a list")
            self.state.update(mode="form", form=clean_form(list(form)),
                              kinds=[k for k in (str(s).strip() for s in kinds or ()) if k][:24], cap=None, node=None,
                              focus=focus if isinstance(focus, int) and focus >= 0 else None)
        except Exception as e:  # noqa: BLE001 - an unfinished draft: keep the last picture
            self._draft_error(e)
            return False
        self._draft_ok()
        self._schedule()
        return True

    def set_schema(self, schema):
        try:
            from .capture import cap_payload, new_job
            payload = cap_payload([new_job(schema, job_id=JOB_ID)])
            if payload is None:
                raise ValueError("no job")
        except Exception as e:  # noqa: BLE001
            self._draft_error(e)
            return False
        self.state.update(mode="cap", cap=payload, form=[], kinds=[])
        if self.state.get("node") and not self._node_exists(payload, self.state["node"]):
            self.state["node"] = None
        self._draft_ok()
        self._schedule()
        return True

    @staticmethod
    def _node_exists(payload, nid):
        def walk(nodes):
            return any(n.get("id") == nid or walk(n.get("nodes") or ()) for n in nodes)
        return any(walk(s.get("nodes") or ()) for s in (payload.get("schemas") or {}).values())

    def show_item(self, node_id):
        """The item sheet of one node of the template (None closes it)."""
        self.state["node"] = str(node_id) if node_id else None
        self._schedule()

    def set_brand(self, doc=None, logo_png=None):
        """The company identity (a dict, or None) and its logo (PNG bytes). Safe to call before the page knows about
        brands: the page ignores it."""
        try:
            self.state["brand"] = dict(doc) if isinstance(doc, dict) else None
            self.state["logo"] = base64.b64encode(bytes(logo_png)).decode("ascii") if logo_png else ""
        except (TypeError, ValueError):
            self.state["brand"], self.state["logo"] = None, ""
        self._schedule()

    def set_theme(self, dark):
        self.state["theme"] = "dark" if dark else "light"
        self._schedule()

    def set_lang(self, code):
        self.state["lang"] = self._code(code)
        self._schedule()

    def set_screen(self, screen):
        """'intro' shows the phone's welcome screen even in form / checklist mode (None: the working screen)."""
        self.state["screen"] = screen
        self._schedule()

    def _draft_error(self, e):
        self.error = str(e)[:300]
        self._update_note()
        self.changed.emit()

    def _draft_ok(self):
        self.error = ""
        self._update_note()

    # -- sending
    def _schedule(self):
        self._dirty = True
        if not enabled() or self.fallback:
            return
        if self._started:
            self._debounce.start()

    def flush(self):
        """Send the latest draft now (without waiting for the debounce)."""
        self._debounce.stop()
        self._flush()

    def _flush(self):
        if not self._dirty or not self._started or not enabled() or self.fallback:
            return
        host = self.host
        st = host.status()
        if st == "failed":
            self._fallback_text()
            return
        if st == "off":
            if not host.start():
                self._fallback_text()
                return
            if host.sandboxed is False:
                _tell_no_sandbox()
            self._watch.start()
            return   # when `ready` arrives the draft goes out
        if st == "starting":
            self._watch.start()
            return
        try:
            rid = host.send({"cmd": "apply", "state": self.state})
        except OSError:
            self._check()
            return
        self.seq += 1
        self._ids[rid] = self.seq
        self._dirty = False

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        if self._started or not enabled():
            return
        self._started = True
        warm()
        self._show_line(tr("Starting the preview…"), False)
        host = self.host
        host.add_listener(self._relay)
        if not host.start():
            self._fallback_text()
            return
        if host.sandboxed is False:
            _tell_no_sandbox()
        self._watch.start()
        if host.status() == "ready":
            self._dirty = True
            self._flush()

    def hideEvent(self, e):  # noqa: N802
        super().hideEvent(e)
        self._watch.stop()

    def _relay(self, head, body):
        self._msg.emit(head, body)   # from the reader thread; queued to this widget's thread

    def _check(self):
        """The watchdog: a helper that did not start, or is gone."""
        st = self.host.status()
        if st == "failed":
            self._watch.stop()
            self._fallback_text()
        elif st == "ready":
            if self._dirty:
                self._flush()
            if not self._ids:
                self._watch.stop()
        elif st == "off" and self._dirty and self.host.idle_stopped:
            self._flush()

    def _on_msg(self, head, body):
        ev, rid = head.get("ev"), head.get("id")
        if ev == "ready":
            if self.fallback:
                return
            self._dirty = True
            self._flush()
        elif ev == "frame" and rid in self._ids:
            self.settled = max(self.settled, self._ids.pop(rid))
            pm = QPixmap()
            if pm.loadFromData(body, "PNG"):
                self._pm = pm
                self.frames += 1
                self.digest = (head.get("meta") or {}).get("digest")
                self.fallback = ""
                self.pic.show()
                self._fit()
                self._update_note()
                self.changed.emit()
        elif ev == "error" and rid in self._ids:
            self.settled = max(self.settled, self._ids.pop(rid))
            self.error = str((head.get("meta") or {}).get("error") or "")[:300]
            self._update_note()
            self.changed.emit()
        elif ev == "skip":
            self.settled = max(self.settled, self._ids.pop(rid, 0))
        elif ev == "exit":
            self._fallback_text()

    # -- showing
    def _fit(self):
        if self._pm is None:
            return
        self.pic.setPixmap(self._pm.scaled(max(1, self.pic.width()), max(1, self.pic.height()),
                                           Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        self._fit()

    def _update_note(self):
        if self.fallback:
            return
        if self.error:
            self.line.setText(tr("Cannot preview this draft yet") + ": " + self.error)
            self.line.show()
        elif self.frames:
            self.line.hide()

    def _show_line(self, text, fallback):
        self.line.setText(text)
        self.line.show()
        if fallback:
            self.fallback = text
            self.pic.hide()
            self._pm = None

    def _fallback_text(self):
        """One line instead of the picture: the preview cannot run (the rest of the dialog works as before)."""
        self._watch.stop()
        self._show_line(tr("Live preview is not available on this computer."), True)
        self.changed.emit()

    def wait_frame(self, timeout=5.0):
        """Wait (keeping the interface alive) until the latest draft has been answered. True if it was; False on
        time-out, or when the preview is off / failed."""
        end = time.monotonic() + timeout
        self._debounce.stop()
        self._flush()
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if self.fallback or not enabled():
                return False
            if not self._dirty and not self._ids and self.seq:
                return True
            if self._dirty:
                self._flush()
            time.sleep(0.01)
        return False

    def closeEvent(self, e):  # noqa: N802
        self._watch.stop()
        self._debounce.stop()
        if self._host is not None or _shared is not None:
            self.host.remove_listener(self._relay)
        super().closeEvent(e)
