"""
Streamable HTTP transport of the MCP server.

Listens on 127.0.0.1 only. Every request needs the token of a known client; requests from web pages are refused.
"""
import json
import os
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from qgis.core import Qgis, QgsMessageLog, QgsSettings

from . import clients, protocol

MAX_BODY = 4_000_000
MAX_CONNECTIONS = 32
DEFAULT_PORT = 8790
PORT = "forestry_toolkit/mcp/port"  # setting


class _Http(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False
    allow_reuse_address = os.name != "nt"  # on Windows, reuse would let another program take over the port

    def __init__(self, port, gateway, version):
        self.gateway, self.plugin_version, self.last_seen = gateway, version, {}
        self._free = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(("127.0.0.1", port), _Handler)

    def process_request(self, request, client_address):
        if self._free.acquire(blocking=False):
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._free.release()

    def handle_error(self, request, client_address):
        pass  # a client that closes its connection is normal


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60  # seconds for an idle or slow connection

    def version_string(self):
        return "forestry-toolkit"

    def log_message(self, *args):
        pass  # calls are in the audit log

    def _send(self, status, body=None, headers=()):
        data = b"" if body is None else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        if data:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _refuse(self, status, message, headers=()):
        """An answer before the body was read, so the connection cannot be used again."""
        self.close_connection = True
        self._send(status, {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": message}},
                   [("Connection", "close"), *headers])
        self._linger()

    def _linger(self):
        """Read what the client still sends before closing: with unread data Windows resets the connection, and
        the client sees an abort instead of our answer. Bounded in bytes and time."""
        until, left = time.monotonic() + 2, MAX_BODY
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            while left > 0 and time.monotonic() < until:
                self.connection.settimeout(max(until - time.monotonic(), 0.01))
                data = self.connection.recv(65536)
                if not data:
                    break
                left -= len(data)
        except OSError:
            pass

    def _wrong_method(self):
        self._refuse(405, "Use POST.", [("Allow", "POST")])

    do_GET = do_DELETE = do_PUT = do_PATCH = do_OPTIONS = do_HEAD = _wrong_method

    def do_POST(self):  # noqa: N802 - name required by the base class
        if "Transfer-Encoding" in self.headers or any(
                len(self.headers.get_all(key, [])) > 1
                for key in ("Host", "Origin", "Authorization", "Content-Length", "Content-Type")):
            return self._refuse(400, "Ambiguous request headers.")
        port = self.server.server_port
        own = {f"127.0.0.1:{port}", f"localhost:{port}"}
        # A web page that points its own host name at 127.0.0.1 is recognised by these two headers.
        if self.headers.get("Host", "").lower() not in own:
            return self._refuse(403, "Unknown host.")
        if "Origin" in self.headers and self.headers["Origin"].lower() not in {f"http://{o}" for o in own}:
            return self._refuse(403, "Requests from web pages are not accepted.")
        client = clients.of_header(self.headers.get("Authorization", ""))
        if client is None:
            return self._refuse(401, "A valid client token is needed. Create one in QGIS: Forestry Toolkit > MCP.",
                                [("WWW-Authenticate", "Bearer")])
        if self.path.split("?")[0] != "/mcp":
            return self._refuse(404, "The address ends with /mcp.")
        if self.headers.get_content_type() != "application/json":
            return self._refuse(415, "Send application/json.")
        length = self.headers.get("Content-Length", "")
        if not length.isdigit():
            return self._refuse(411, "Content-Length is missing.")
        if int(length) > MAX_BODY:
            return self._refuse(413, "The request is too large.")
        self.server.last_seen[client] = time.time()
        try:
            message = json.loads(self.rfile.read(int(length)))
        except (ValueError, RecursionError):
            return self._send(400, {"jsonrpc": "2.0", "id": None,
                                    "error": {"code": -32700, "message": "The body is not valid JSON."}})
        headers = {name.lower(): value for name, value in self.headers.items()}
        self._stream = None
        progress = self._progress_sender(message, headers)
        status, body = protocol.answer(self.server.gateway, message, headers, client, self.server.plugin_version,
                                       progress, self._gone)
        if self._stream:
            self._event(body)
        else:
            self._send(status, body)

    def _progress_sender(self, message, headers):
        """A function that streams progress, or None when the client did not ask for it."""
        params = message.get("params") if isinstance(message, dict) else None
        meta = params.get("_meta") if isinstance(params, dict) else None
        token = meta.get("progressToken") if isinstance(meta, dict) else None
        if token is None or "text/event-stream" not in headers.get("accept", ""):
            return None
        state = {"value": 0.0, "time": 0.0}

        def send(percent, text):
            if time.time() - state["time"] < 0.5:
                return
            if not self._stream:
                self._stream = self.close_connection = True
                self.send_response(200)
                for name, value in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-cache"),
                                    ("Connection", "close")):
                    self.send_header(name, value)
                self.end_headers()
            state["value"], state["time"] = max(state["value"] + 0.01, float(percent or 0)), time.time()
            self._event({"jsonrpc": "2.0", "method": "notifications/progress", "params": {
                "progressToken": token, "progress": round(state["value"], 2), "total": 100, "message": text or ""}})
        return send

    def _event(self, body):
        self.wfile.write(f"event: message\ndata: {json.dumps(body, ensure_ascii=False)}\n\n".encode())
        self.wfile.flush()

    def _gone(self):
        """True when the client closed the connection: that is how it cancels a call."""
        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            return bool(ready) and self.connection.recv(1, socket.MSG_PEEK) == b""
        except OSError:
            return True


class Server:
    """Starts and stops the listener. The gateway stays usable for the built-in assistant when this is off."""

    def __init__(self, gateway, version):
        self.gateway, self.version, self._http = gateway, version, None

    @property
    def running(self):
        return self._http is not None

    @property
    def url(self):
        return f"http://127.0.0.1:{self._http.server_port}/mcp" if self._http else ""

    def last_seen(self):
        """{client name: time of the last request}."""
        return dict(self._http.last_seen) if self._http else {}

    def start(self, port=None):
        """Listen on this port, by default the one from the settings. Call it on the main thread."""
        if self._http:
            return
        port = QgsSettings().value(PORT, DEFAULT_PORT, type=int) if port is None else port
        clients.load()
        try:
            self._http = _Http(port, self.gateway, self.version)
        except OSError as e:
            raise ValueError(f"Port {port} cannot be used: {e.strerror or e}. Another program may use it. Choose "
                             "another port in the settings.") from e
        threading.Thread(target=self._http.serve_forever, args=(0.2,), name="forestry-mcp", daemon=True).start()
        QgsMessageLog.logMessage(f"MCP server started at {self.url}", "Forestry Toolkit", Qgis.MessageLevel.Info)

    def stop(self):
        if self._http:
            http, self._http = self._http, None
            self.gateway.stop()
            http.shutdown()
            http.server_close()
            QgsMessageLog.logMessage("MCP server stopped", "Forestry Toolkit", Qgis.MessageLevel.Info)
