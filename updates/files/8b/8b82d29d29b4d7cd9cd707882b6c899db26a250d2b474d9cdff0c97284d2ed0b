"""The HTTP server class every local server of Biruni uses (field photos, live share, browser GPS, team room).

Python's HTTPServer turns SO_REUSEADDR on. On Windows that lets a second server bind a port another one is
still listening on, and connections then reach either of them at random - two Biruni windows sharing at once,
or another program, would silently take each other's phones. Here the port is held exclusively: a busy port
is an error the caller can show (or a reason to try the next one).

Two more things every server gets from here:

* A server whose listening socket was wrapped with TLS (``httpd.socket = ctx.wrap_socket(httpd.socket,
  server_side=True)``) would run each TLS handshake inside ``accept()``, in the one listener thread, with no time
  limit: one client that connects and says nothing froze the server for everybody. Here the connection is accepted
  plain, and the handshake runs in the connection's own thread with 10 seconds to finish.
* At most ``max_connections`` connections at once (the others are turned away), and at most ``per_address`` of them
  from one address outside this PC (``uncapped``: tunnels and the hidden host pages arrive from there): a flood of
  idle connections cannot use up every thread of the process, and one address cannot use up all the places.
* A connection that says nothing for ``idle_seconds`` is closed (a handler with a ``timeout`` of its own keeps it).
"""
import socket
import ssl
import sys
import threading
from http.server import ThreadingHTTPServer

HANDSHAKE_SECONDS = 10
IDLE_SECONDS = 60


class ExclusiveServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    max_connections = 256      # 0: this server counts its own connections (team/hub.py)
    idle_seconds = IDLE_SECONDS            # a silent connection is closed after this many seconds (None: never)
    per_address = 32                       # connections at once from one address (0: no limit)
    uncapped = ("127.0.0.1", "::1")        # these addresses carry many viewers (tunnels, host pages): no per-address limit

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._conn_slots = threading.BoundedSemaphore(self.max_connections) if self.max_connections > 0 else None
        self._addr_lock = threading.Lock()
        self._addr_open = {}

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    # ---- TLS handshake outside the listener thread -----------------------------------------------------------
    def get_request(self):
        if isinstance(self.socket, ssl.SSLSocket):
            conn, addr = socket.socket.accept(self.socket)     # plain accept: no handshake here
            try:
                return self.socket.context.wrap_socket(conn, server_side=True, do_handshake_on_connect=False), addr
            except BaseException:
                conn.close()
                raise
        return super().get_request()

    def finish_request(self, request, client_address):
        if isinstance(request, ssl.SSLSocket):
            try:
                request.settimeout(HANDSHAKE_SECONDS)
                request.do_handshake()
            except (ssl.SSLError, OSError):     # includes timeouts: a client that never finishes is let go
                return
        try:
            request.settimeout(self.idle_seconds)    # a handler's own ``timeout`` is applied after this and wins
        except OSError:
            return
        super().finish_request(request, client_address)

    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            return      # a client that left, stalled or spoke no TLS in the middle of a request: no traceback each time
        super().handle_error(request, client_address)

    # ---- a cap on connections ---------------------------------------------------------------------------------
    def _limited(self, client_address):
        """The address whose open connections are counted, or None (no limit for it)."""
        if not self.per_address:
            return None
        addr = client_address[0] if client_address else ""
        return None if addr in self.uncapped else addr

    def verify_request(self, request, client_address):
        # asked before process_request, so a subclass that counts its own connections (team/hub.py) has taken nothing yet
        addr = self._limited(client_address)
        if addr is not None:
            with self._addr_lock:
                if self._addr_open.get(addr, 0) >= self.per_address:
                    return False                    # this address holds its share: the others are not squeezed out
        return super().verify_request(request, client_address)

    def _count(self, client_address, step):
        addr = self._limited(client_address)
        if addr is None:
            return
        with self._addr_lock:
            n = self._addr_open.get(addr, 0) + step
            if n > 0:
                self._addr_open[addr] = n
            else:
                self._addr_open.pop(addr, None)

    def process_request(self, request, client_address):
        slots = self._conn_slots
        if slots is not None and not slots.acquire(blocking=False):
            self.shutdown_request(request)           # full: this one is turned away, the others go on
            return
        self._count(client_address, 1)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._count(client_address, -1)
            if slots is not None:
                slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._count(client_address, -1)
            if self._conn_slots is not None:
                self._conn_slots.release()
