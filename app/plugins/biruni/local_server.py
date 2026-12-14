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
* At most ``max_connections`` connections at once (the others are turned away): a flood of idle connections
  cannot use up every thread of the process.
"""
import socket
import ssl
import sys
import threading
from http.server import ThreadingHTTPServer

HANDSHAKE_SECONDS = 10


class ExclusiveServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    max_connections = 256      # 0: this server counts its own connections (team/hub.py)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._conn_slots = threading.BoundedSemaphore(self.max_connections) if self.max_connections > 0 else None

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
                request.settimeout(None)
            except (ssl.SSLError, OSError):     # includes timeouts: a client that never finishes is let go
                return
        super().finish_request(request, client_address)

    # ---- a cap on connections ---------------------------------------------------------------------------------
    def process_request(self, request, client_address):
        slots = self._conn_slots
        if slots is not None:
            if not slots.acquire(blocking=False):
                self.shutdown_request(request)       # full: this one is turned away, the others go on
                return
            try:
                super().process_request(request, client_address)
            except BaseException:
                slots.release()
                raise
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            if self._conn_slots is not None:
                self._conn_slots.release()
