r"""The local HTTPS servers cannot be frozen by one idle connection (security review 12-14, PC-F1).

Wrapping a server's listening socket with TLS makes accept() run the handshake inside the one listener thread, with no
time limit: a client that connects and says nothing blocked every other phone. local_server.ExclusiveServer now
accepts the connection plain and shakes hands in the connection's own thread, with 10 seconds to finish, and it
serves at most 256 connections at once.

Run:  engine\bin\python-qgis.bat tests\test_local_server_tls.py
"""
import http.client
import os
import socket
import ssl
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "app", "plugins"))
sys.path.insert(0, os.path.join(ROOT, "app", "python"))

from biruni import local_server  # noqa: E402
from biruni.gps import browser  # noqa: E402
from biruni.local_server import ExclusiveServer  # noqa: E402

failures = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        failures.append(msg)


class Handler(BaseHTTPRequestHandler):
    timeout = 20

    def log_message(self, *a):
        pass

    def do_GET(self):  # noqa: N802
        body = b"hello"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


cert, key = browser.ensure_certificate(tempfile.mkdtemp(), ["127.0.0.1"])


def tls_server(cls=ExclusiveServer):
    httpd = cls(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)    # the way every Biruni server does it
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def get_https(port, timeout=5):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    c = http.client.HTTPSConnection("127.0.0.1", port, timeout=timeout, context=ctx)
    try:
        c.request("GET", "/x")
        r = c.getresponse()
        return r.status, r.read()
    finally:
        c.close()


def closed_by_peer(sock, within):
    """True when the other side closes the connection within ``within`` seconds."""
    sock.settimeout(within)
    try:
        return sock.recv(1) == b""
    except (socket.timeout, TimeoutError):
        return False
    except OSError:
        return True


# ---- one silent client does not stop a second one -----------------------------------------------------------------
httpd = tls_server()
port = httpd.server_address[1]
check(get_https(port) == (200, b"hello"), "an HTTPS request is served")
silent = socket.create_connection(("127.0.0.1", port))          # connects, sends nothing
time.sleep(0.3)
t0 = time.time()
try:
    got = get_https(port, timeout=2)
except OSError as e:
    got = repr(e)
dt = time.time() - t0
check(got == (200, b"hello") and dt < 2, f"a silent connection does not block a second HTTPS client ({got}, {dt:.2f}s)")
silent2 = socket.create_connection(("127.0.0.1", port))
silent2.sendall(b"\x16\x03\x01")                                 # half a TLS record, then nothing
t0 = time.time()
try:
    got = get_https(port, timeout=2)
except OSError as e:
    got = repr(e)
check(got == (200, b"hello"), f"… nor does half a handshake ({got})")
silent.close()
silent2.close()

# ---- a stalled handshake ends by itself ----------------------------------------------------------------------------
local_server.HANDSHAKE_SECONDS = 1
stalled = socket.create_connection(("127.0.0.1", port))
t0 = time.time()
ended = closed_by_peer(stalled, 6)
check(ended and time.time() - t0 < 5, f"a connection that never finishes the handshake is closed by the server ({time.time() - t0:.1f}s)")
stalled.close()
check(get_https(port) == (200, b"hello"), "the server still serves after that")
threads_before = threading.active_count()
for _ in range(5):
    socket.create_connection(("127.0.0.1", port))               # five more left open and dropped at once
time.sleep(2.5)
check(threading.active_count() <= threads_before + 1, f"their threads are gone after the time limit ({threading.active_count()} vs {threads_before})")
local_server.HANDSHAKE_SECONDS = 10
httpd.shutdown()
httpd.server_close()

# ---- the cap: the 257th connection is turned away, the others stay ------------------------------------------------
check(ExclusiveServer.max_connections == 256, "the cap is 256 connections")
local_server.HANDSHAKE_SECONDS = 60
httpd = tls_server()
port = httpd.server_address[1]
held = []
for _ in range(256):
    held.append(socket.create_connection(("127.0.0.1", port)))
deadline = time.time() + 10
while time.time() < deadline and httpd._conn_slots._value > 0:     # every slot taken by a handshake in progress
    time.sleep(0.05)
check(httpd._conn_slots._value == 0, f"256 idle connections hold the 256 slots ({httpd._conn_slots._value} left)")
extra = socket.create_connection(("127.0.0.1", port))
check(closed_by_peer(extra, 3), "the 257th connection is turned away at once")
check(not closed_by_peer(held[0], 0.3), "a connection already in is not dropped for it")
extra.close()
for s in held:
    s.close()
# closed clients end their handshake with an error at once: the slots come back
deadline = time.time() + 10
while time.time() < deadline and httpd._conn_slots._value < 256:
    time.sleep(0.1)
check(httpd._conn_slots._value == 256 and get_https(port) == (200, b"hello"),
      f"the slots come back when the connections end ({httpd._conn_slots._value})")
httpd.shutdown()
httpd.server_close()
local_server.HANDSHAKE_SECONDS = 10


# ---- a server that counts its own connections (the team room) switches the cap off --------------------------------
class Own(ExclusiveServer):
    max_connections = 0


own = Own(("127.0.0.1", 0), Handler)
check(own._conn_slots is None, "max_connections = 0: no cap from here (team/hub.py keeps its own)")
own.server_close()
from biruni.team import hub  # noqa: E402

check(hub._Server.max_connections == 0, "the team room's server keeps its own cap")

# ---- plain (not TLS) servers are unchanged -------------------------------------------------------------------------
plain = ExclusiveServer(("127.0.0.1", 0), Handler)
threading.Thread(target=plain.serve_forever, daemon=True).start()
c = http.client.HTTPConnection("127.0.0.1", plain.server_address[1], timeout=5)
c.request("GET", "/y")
r = c.getresponse()
check(r.status == 200 and r.read() == b"hello", "a plain HTTP server works as before")
c.close()
check(plain._conn_slots._value == 256 or plain._conn_slots._value == 255, "… and counts its connections too")
plain.shutdown()
plain.server_close()

print(f"\n{'FAILED: ' + str(len(failures)) if failures else 'ALL PASSED'}", flush=True)
os._exit(1 if failures else 0)
