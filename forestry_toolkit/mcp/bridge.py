"""
Connects an AI client that can only start programs (stdio), such as Claude Desktop, to the MCP server inside QGIS.

usage: python bridge.py http://127.0.0.1:8790/mcp
The client token comes from the environment variable FORESTRY_TOOLKIT_TOKEN. Needs only Python 3.9 or newer.
Every line of standard input is one JSON-RPC message; answers go to standard output, one per line.
"""
import http.client
import json
import os
import socket
import sys
import threading
from urllib.parse import urlsplit

OFFLINE = "QGIS is not running, or its MCP server is off. Open QGIS, then Forestry Toolkit > MCP > Start."


class Bridge:
    def __init__(self, url, token):
        self.address, self.token = urlsplit(url), token
        self.version = None    # negotiated by "initialize"; newer clients state it in every message
        self.open, self.cancelled, self.lock = {}, set(), threading.Lock()

    def write(self, message):
        with self.lock:
            sys.stdout.buffer.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
            sys.stdout.buffer.flush()

    def headers(self, message):
        params = message.get("params") or {}
        stated = (params.get("_meta") or {}).get("io.modelcontextprotocol/protocolVersion")
        out = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Authorization": f"Bearer {self.token}"}
        if stated or self.version:
            out["MCP-Protocol-Version"] = stated or self.version
        if stated:
            out["Mcp-Method"] = str(message.get("method"))
            if message.get("method") == "tools/call":
                out["Mcp-Name"] = str(params.get("name"))
        return {k: v.encode("ascii", "replace").decode() for k, v in out.items()}

    def send(self, message):
        number = message.get("id")
        connection = http.client.HTTPConnection(self.address.hostname, self.address.port, timeout=5)
        try:
            connection.connect()
            connection.sock.settimeout(None)  # a call can wait minutes for the user's approval
            self.open[number] = connection.sock
            connection.request("POST", self.address.path, json.dumps(message).encode(), self.headers(message))
            answer = connection.getresponse()
            if answer.headers.get_content_type() == "text/event-stream":
                for line in answer:
                    if line.startswith(b"data: "):
                        self.write(json.loads(line[6:]))
                return
            body = answer.read()
            if number is None or not body:
                return
            result = json.loads(body)
            result["id"] = number
            if message.get("method") == "initialize":
                self.version = result.get("result", {}).get("protocolVersion")
            self.write(result)
        except (OSError, http.client.HTTPException, ValueError):
            if number is not None and number not in self.cancelled:
                self.write({"jsonrpc": "2.0", "id": number, "error": {"code": -32000, "message": OFFLINE}})
        finally:
            self.open.pop(number, None)
            connection.close()

    def cancel(self, number):
        """Closing the connection is how the server learns that nobody waits any more. No answer follows."""
        self.cancelled.add(number)
        sock = self.open.pop(number, None)
        if sock:
            sock.shutdown(socket.SHUT_RDWR)

    def run(self):
        calls = []
        for line in sys.stdin.buffer:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except ValueError:
                self.write({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Not valid JSON."}})
                continue
            if message.get("method") == "notifications/cancelled":
                self.cancel((message.get("params") or {}).get("requestId"))
                continue
            calls.append(threading.Thread(target=self.send, args=(message,), daemon=True))
            calls[-1].start()
            if message.get("method") == "initialize":
                calls[-1].join()  # later messages need the negotiated version
        for call in calls:
            call.join(5)


if __name__ == "__main__":
    if len(sys.argv) != 2 or urlsplit(sys.argv[1]).hostname not in ("127.0.0.1", "localhost"):
        sys.exit("usage: python bridge.py http://127.0.0.1:8790/mcp")
    Bridge(sys.argv[1], os.environ.get("FORESTRY_TOOLKIT_TOKEN", "")).run()
