r"""cloudflared is pinned and re-checked (security review 12-14, PC-F2).

* the download is a version URL (never "latest"), cut at the pinned size, checked against the pinned SHA-256, then
  against the Cloudflare signature (the certificate's own name, not a part of it);
* find_exe() returns only a file that may be run, and removes an unverified copy from the user's folder;
* Tunnel() checks again right before it starts the program.

No network: the download is a stand-in, the process start is a stub.

Run:  engine\bin\python-qgis.bat tests\test_tunnel_pin.py
"""
import hashlib
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni.field_photos import tunnel  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


work = tempfile.mkdtemp()
GOOD = b"MZ" + os.urandom(2000)
PIN = {"version": "9.9.9", "sha256": hashlib.sha256(GOOD).hexdigest(), "size": len(GOOD)}
REAL_PIN = dict(tunnel.PINNED)

# ---- what is pinned ------------------------------------------------------------------------------------------
check("/releases/latest/" not in tunnel.DOWNLOAD and tunnel.PINNED["version"] in tunnel.DOWNLOAD
      and tunnel.DOWNLOAD.startswith("https://github.com/cloudflare/cloudflared/releases/download/"),
      "the download is the URL of one version, never 'latest'")
check(len(tunnel.PINNED["sha256"]) == 64 and int(tunnel.PINNED["size"]) > 10_000_000, "a SHA-256 and a size are pinned")
check(tunnel.SIGNER == "Cloudflare, Inc.", "the signer is the certificate's whole name")


class FakeResponse(io.BytesIO):
    def __init__(self, data, declared=None):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data) if declared is None else declared)}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def with_download(data, declared=None, signed=True):
    """Run download() against a stand-in for the web; -> (path or None, error text or None)."""
    tunnel.PINNED = dict(PIN)
    real_open, real_signed = tunnel.urllib.request.urlopen, tunnel.signed_by_cloudflare
    tunnel.urllib.request.urlopen = lambda req, timeout=0: FakeResponse(data, declared)
    tunnel.signed_by_cloudflare = lambda path: signed
    folder = tempfile.mkdtemp(dir=work)
    try:
        return tunnel.download(folder), None, folder
    except RuntimeError as e:
        return None, str(e), folder
    finally:
        tunnel.urllib.request.urlopen, tunnel.signed_by_cloudflare = real_open, real_signed
        tunnel.PINNED = dict(REAL_PIN)


path, err, folder = with_download(GOOD)
check(path and os.path.basename(path) == "cloudflared.exe" and open(path, "rb").read() == GOOD,
      "the pinned build downloads and is kept")
path, err, folder = with_download(GOOD[:-1] + b"X")
check(path is None and "pinned" in err and not os.listdir(folder), f"a file with another SHA-256 is refused and not kept ({err})")
path, err, folder = with_download(GOOD + b"extra bytes")
check(path is None and "larger" in err and not os.listdir(folder), f"a file past the pinned size is cut off ({err})")
path, err, folder = with_download(GOOD, declared=10 ** 9)
check(path is None and "larger" in err, "a declared length past the pinned size is refused before reading")
path, err, folder = with_download(GOOD[:100])
check(path is None and not os.listdir(folder), "a short file is refused")
path, err, folder = with_download(GOOD, signed=False)
check(path is None and "signed" in err and not os.listdir(folder), f"the right hash with a wrong signature is refused ({err})")

# ---- find_exe: only a file that may be run; an unverified copy in the user's folder goes ---------------------------
tunnel.PINNED = dict(PIN)
user = tempfile.mkdtemp(dir=work)
check(tunnel.find_exe(user) is None or tunnel.find_exe(user) == tunnel.shipped_path(), "nothing in the folder: nothing (or the shipped copy)")
with open(os.path.join(user, "cloudflared.exe"), "wb") as f:
    f.write(GOOD)
check(tunnel.verified(os.path.join(user, "cloudflared.exe")), "the pinned build in the user's folder is verified")
got = tunnel.find_exe(user)
check(got in (os.path.join(user, "cloudflared.exe"), tunnel.shipped_path()), "find_exe returns the verified copy")
with open(os.path.join(user, "cloudflared.exe"), "wb") as f:
    f.write(GOOD + b"swapped")                  # another program replaced it
real_signed = tunnel.signed_by_cloudflare
tunnel.signed_by_cloudflare = lambda p: True    # even a validly signed file is not enough in the user's folder
check(not tunnel.verified(os.path.join(user, "cloudflared.exe")),
      "a swapped file in the user's folder is not trusted, whatever its signature says")
got = tunnel.find_exe(user)
tunnel.signed_by_cloudflare = real_signed
check(not os.path.exists(os.path.join(user, "cloudflared.exe")) and got != os.path.join(user, "cloudflared.exe"),
      "… and it is removed")

# ---- the shipped copy: by signature -----------------------------------------------------------------------------
shipped = tunnel.shipped_path()
check(tunnel.verified(os.path.join(work, "nothing.exe")) is False and tunnel.verified("") is False, "a missing file is not verified")
tunnel.signed_by_cloudflare = lambda p: True
if os.path.isfile(shipped):
    check(tunnel.verified(shipped), "the copy shipped beside the program passes by its Cloudflare signature")
else:
    other = os.path.join(work, "other.exe")
    open(other, "wb").write(b"MZ" + b"1" * 50)
    check(not tunnel.verified(other), "a signed file that is not the shipped copy and not the pin is not trusted")
tunnel.signed_by_cloudflare = real_signed

# ---- Tunnel() checks again before it starts the program ---------------------------------------------------------------
started = []


class StubPopen:
    def __init__(self, cmd, **kw):
        started.append(cmd)
        self.stderr = io.BytesIO(b"")
        self._handle = 0

    def poll(self):
        return 0

    def wait(self, *a):
        return 0


REAL_POPEN = tunnel.subprocess.Popen
tunnel.subprocess.Popen = StubPopen
exe = os.path.join(work, "run.exe")
with open(exe, "wb") as f:
    f.write(GOOD)
t = tunnel.Tunnel(exe, 10112)
check(len(started) == 1 and started[0][0] == exe, "the pinned build is started")
with open(exe, "wb") as f:
    f.write(GOOD + b"!")                         # swapped after find_exe
try:
    tunnel.Tunnel(exe, 10112)
    check(False, "a swapped file is not started")
except OSError as e:
    check(len(started) == 1, f"a swapped file is not started ({e})")
tunnel.subprocess.Popen = REAL_POPEN
tunnel.PINNED = dict(REAL_PIN)

# ---- the signature test itself (Windows) ---------------------------------------------------------------------------
if sys.platform == "win32":
    fake = os.path.join(work, "fake.exe")
    open(fake, "wb").write(b"MZ" + os.urandom(64))
    check(tunnel.signed_by_cloudflare(fake) is False, "an unsigned file is not trusted")
    notepad = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "notepad.exe")
    if os.path.isfile(notepad):
        check(tunnel.signed_by_cloudflare(notepad) is False, "a validly signed program of another company is not trusted")
    src = open(tunnel.__file__, encoding="utf-8").read()
    check("-match 'Cloudflare'" not in src and "-ceq $env:BIRUNI_SIGNER" in src,
          "the signer is compared whole and case-sensitively, not with a substring match")

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
