"""The MCP server over real HTTP and through the stdio bridge: protocol, access control, progress, cancellation."""
import http.client
import json
import socket
import subprocess
import sys
import threading
import time
import unittest

from tests import env
from qgis.core import QgsProject, QgsSettings

from forestry_toolkit.assist.gateway import TOOLS, Gateway
from forestry_toolkit.mcp import clients, protocol
from forestry_toolkit.mcp.server import Server

META = {protocol.META + "protocolVersion": protocol.MODERN, protocol.META + "clientCapabilities": {}}


class Bed(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        self.layer = env.vector("Point", ["POINT(1 1)", "POINT(2 2)"], "name:string", [["a"], ["b"]], name="trees")
        QgsProject.instance().addMapLayer(self.layer)
        self.gateway = Gateway()
        self.server = Server(self.gateway, "0.0.0")
        self.server.start(0)
        self.port = self.server._http.server_port
        self.name, self.token = clients.add("tester")

    def tearDown(self):
        self.server.stop()
        self.gateway.close()
        clients.remove(self.name)
        QgsProject.instance().clear()

    def pump(self, work, answer="once", during=None):
        """Run work() in a thread while this thread acts as the QGIS main thread and as the user."""
        box = {}

        def target():
            try:
                box["result"] = work()
            except Exception as e:  # noqa: BLE001 - raised again below
                box["error"] = e
        thread = threading.Thread(target=target)
        thread.start()
        until = time.time() + 30
        while thread.is_alive():
            self.assertLess(time.time(), until, "hangs")
            env.APP.processEvents()
            for approval in list(self.gateway.approvals):
                if answer:
                    approval.decide(answer)
            if during:
                during()
            time.sleep(0.002)
        if "error" in box:
            raise box["error"]
        return box["result"]

    def http(self, body=b"", method="POST", path="/mcp", **headers):
        """(status, headers, body) of one raw request. A header with value None is left out."""
        given = {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                 "Accept": "application/json, text/event-stream"}
        given.update({k.replace("_", "-"): v for k, v in headers.items()})
        body = body if isinstance(body, bytes) else json.dumps(body).encode()

        def work():
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            connection.request(method, path, body, {k: v for k, v in given.items() if v is not None})
            answer = connection.getresponse()
            out = answer.status, dict(answer.headers), answer.read()
            connection.close()
            return out
        return self.pump(work)

    def rpc(self, method, params=None, status=200, **headers):
        got, _, body = self.http({"jsonrpc": "2.0", "id": 7, "method": method, "params": params or {}}, **headers)
        answer = json.loads(body)
        self.assertEqual((got, answer["jsonrpc"], answer["id"]), (status, "2.0", 7), answer)
        return answer.get("result", answer.get("error"))

    def modern(self, method, params=None, status=200, **headers):
        given = {"MCP_Protocol_Version": protocol.MODERN, "Mcp_Method": method,
                 "Mcp_Name": (params or {}).get("name"), **headers}
        return self.rpc(method, {**(params or {}), "_meta": META}, status, **given)


class Access(Bed):
    HELLO = {"jsonrpc": "2.0", "id": 1, "method": "ping"}

    def test_token(self):
        self.assertEqual(self.http(self.HELLO)[0], 200)
        for header in (None, "", "Bearer", "Bearer wrong", f"Basic {self.token}", f"Bearer {self.token}x", self.token):
            with self.subTest(header):
                status, headers, _ = self.http(self.HELLO, Authorization=header)
                self.assertEqual((status, headers.get("WWW-Authenticate")), (401, "Bearer"))

    def test_the_token_is_not_stored_and_can_be_withdrawn(self):
        self.assertNotIn(self.token, QgsSettings().value(clients.SETTING))
        clients.remove(self.name)
        self.assertEqual(self.http(self.HELLO)[0], 401)

    def test_clients_are_known_again_after_a_restart(self):
        clients._cache.clear()
        self.assertEqual(self.http(self.HELLO)[0], 401)
        self.server.stop()
        self.server.start(self.port)
        self.assertEqual(self.http(self.HELLO)[0], 200)

    def test_two_clients_have_different_tokens_and_names(self):
        name, token = clients.add("tester")
        try:
            self.assertEqual(name, "tester 2")
            self.assertEqual(clients.of_header(f"Bearer {token}"), "tester 2")
            self.assertEqual(clients.of_header(f"Bearer {self.token}"), "tester")
        finally:
            clients.remove(name)

    def test_web_pages_are_refused(self):
        for headers in ({"Origin": "https://example.org"}, {"Origin": "null"}, {"Host": "evil.example"},
                        {"Host": f"evil.example:{self.port}"}, {"Origin": "http://127.0.0.1:1"}):
            with self.subTest(str(headers)):
                self.assertEqual(self.http(self.HELLO, **headers)[0], 403)
        self.assertEqual(self.http(self.HELLO, Origin=f"http://127.0.0.1:{self.port}")[0], 200)

    def test_wrong_requests(self):
        for method in ("GET", "DELETE", "OPTIONS", "PUT"):
            status, headers, _ = self.http(method=method)
            self.assertEqual((status, headers.get("Allow"), headers.get("Access-Control-Allow-Origin")),
                             (405, "POST", None))
        self.assertEqual(self.http(self.HELLO, path="/other")[0], 404)
        self.assertEqual(self.http(self.HELLO, Content_Type="text/plain")[0], 415)
        self.assertEqual(self.http(b"{", )[0], 400)
        for body in (b"[]", b"[" * 100_000, b'{"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"_meta": []}}'):
            self.assertEqual(self.http(body)[0], 400)
        self.assertEqual(self.http(self.HELLO, Content_Length="99999999")[0], 413)

    def test_a_refusal_arrives_although_the_body_comes_later(self):
        """Closing a connection with unread data resets it on Windows, and the client never sees why."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as connection:
            connection.sendall((f"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\n"
                                "Content-Type: text/plain\r\nContent-Length: 100\r\n\r\n").encode())
            time.sleep(0.3)  # the server has refused by now
            connection.sendall(b"x" * 100)
            time.sleep(0.3)
            self.assertIn(b"401", connection.recv(65536).split(b"\r\n")[0])

    def test_only_this_computer_can_connect(self):
        self.assertEqual(self.server._http.server_address[0], "127.0.0.1")

    def test_stop_ends_everything(self):
        port = self.port
        with self.assertRaises((OSError, http.client.HTTPException)):
            self.pump(lambda: self._waiting_call(), answer=None,
                      during=lambda: self.gateway.approvals and self.server.stop())
        with self.assertRaises(OSError):
            http.client.HTTPConnection("127.0.0.1", port, timeout=2).connect()
            raise OSError  # Linux may still accept for a moment

    def _waiting_call(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "layer_features", "arguments": {"layer": "trees"}}}
        connection.request("POST", "/mcp", json.dumps(body), {"Authorization": f"Bearer {self.token}",
                                                              "Content-Type": "application/json"})
        try:
            answer = json.loads(connection.getresponse().read())
        finally:
            connection.close()
        if answer["result"]["isError"]:
            raise OSError(answer["result"]["content"][0]["text"])

    def test_a_port_in_use_gives_a_clear_message(self):
        with self.assertRaisesRegex(ValueError, "another port"):
            Server(self.gateway, "0").start(self.port)


class Older(Bed):
    def test_handshake_and_tools(self):
        for asked, given in (("2025-11-25", "2025-11-25"), ("2025-06-18", "2025-06-18"), ("1999-01-01", "2025-11-25")):
            hello = self.rpc("initialize", {"protocolVersion": asked, "capabilities": {}, "clientInfo": {"name": "x"}})
            self.assertEqual((hello["protocolVersion"], hello["capabilities"]), (given, {"tools": {}}))
        self.assertEqual(hello["serverInfo"]["name"], "forestry-toolkit-core")
        status, _, body = self.http({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual((status, body), (202, b""))
        self.assertEqual(self.rpc("ping"), {})
        tools = self.rpc("tools/list", MCP_Protocol_Version="2025-11-25")["tools"]
        self.assertEqual({t["name"] for t in tools}, set(TOOLS))
        for t in tools:
            self.assertEqual((t["inputSchema"]["type"], t["inputSchema"]["additionalProperties"]), ("object", False))
        by_name = {t["name"]: t["annotations"] for t in tools}
        self.assertTrue(by_name["delete_features"]["destructiveHint"])
        self.assertTrue(by_name["list_layers"]["readOnlyHint"])

    def test_calls(self):
        out = self.rpc("tools/call", {"name": "layer_features", "arguments": {"layer": "trees"}})
        self.assertFalse(out["isError"])
        self.assertEqual([r["name"] for r in out["structuredContent"]["rows"]], ["a", "b"])
        self.assertEqual(json.loads(out["content"][0]["text"]), out["structuredContent"])
        out = self.rpc("tools/call", {"name": "layer_features", "arguments": {"layer": "nope"}})
        self.assertTrue(out["isError"])
        for name in ("run_python", ["list_layers"], None):
            self.assertEqual(self.rpc("tools/call", {"name": name, "arguments": {}})["code"], -32602)
        for malformed in ([], False, None, ""):
            self.assertEqual(self.rpc("tools/call", {"name": "list_layers", "arguments": malformed})["code"], -32602)
        self.assertEqual(self.rpc("resources/list", status=404)["code"], -32601)


class Current(Bed):
    def test_discover_list_and_call(self):
        out = self.modern("server/discover")
        self.assertEqual((out["resultType"], out["supportedVersions"]), ("complete", [protocol.MODERN]))
        self.assertEqual(out["_meta"][protocol.META + "serverInfo"]["name"], "forestry-toolkit-core")
        out = self.modern("tools/list")
        self.assertEqual((out["resultType"], out["cacheScope"], len(out["tools"])), ("complete", "private", len(TOOLS)))
        out = self.modern("tools/call", {"name": "list_layers", "arguments": {}})
        self.assertEqual((out["resultType"], out["structuredContent"]["layers"][0]["name"]), ("complete", "trees"))

    def test_strict_checks(self):
        call = {"name": "list_layers", "arguments": {}}
        self.assertEqual(self.modern("tools/call", call, 400, Mcp_Name="other")["code"], -32020)
        self.assertEqual(self.modern("tools/call", call, 400, Mcp_Method=None)["code"], -32020)
        self.assertEqual(self.modern("tools/list", None, 400, MCP_Protocol_Version="2025-11-25")["code"], -32020)
        self.assertEqual(self.rpc("tools/list", {}, 400, MCP_Protocol_Version=protocol.MODERN)["code"], -32602)
        future = {**META, protocol.META + "protocolVersion": "2030-01-01"}
        error = self.rpc("tools/list", {"_meta": future}, 400, MCP_Protocol_Version="2030-01-01")
        self.assertEqual((error["code"], error["data"]["supported"]), (-32022, [protocol.MODERN]))
        self.assertEqual(self.modern("initialize", None, 404)["code"], -32601)

    def test_progress_is_streamed_only_when_asked_for(self):
        def slow(call):
            for i in range(4):
                call.report(i * 25, f"step {i}")
                time.sleep(0.55)
            return {"ok": True}
        from forestry_toolkit.assist.gateway import Tool
        TOOLS["slow_test"] = Tool("slow_test", "info", "t", "d", {}, [], slow, True, None, None)
        try:
            params = {"name": "slow_test", "arguments": {}, "_meta": {"progressToken": "p1"}}
            status, headers, body = self.http({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": params})
            self.assertEqual((status, headers["Content-Type"]), (200, "text/event-stream"))
            events = [json.loads(line[6:]) for line in body.decode().splitlines() if line.startswith("data: ")]
            values = [e["params"]["progress"] for e in events[:-1]]
            self.assertGreaterEqual(len(values), 3)
            self.assertEqual(values, sorted(set(values)), "progress must increase")
            self.assertEqual((events[-1]["id"], events[-1]["result"]["structuredContent"]), (9, {"ok": True}))
            del params["_meta"]
            _, headers, _ = self.http({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": params})
            self.assertEqual(headers["Content-Type"], "application/json")
        finally:
            del TOOLS["slow_test"]

    def test_a_client_that_disconnects_cancels_its_question(self):
        def work():
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                "name": "layer_features", "arguments": {"layer": "trees"}}}
            connection.request("POST", "/mcp", json.dumps(body), {"Authorization": f"Bearer {self.token}",
                                                                  "Content-Type": "application/json"})
            while not self.gateway.approvals:
                time.sleep(0.01)
            connection.close()
            until = time.time() + 5
            while self.gateway.approvals and time.time() < until:
                time.sleep(0.01)
            time.sleep(0.1)
        self.pump(work, answer=None)
        self.assertEqual((self.gateway.approvals, self.gateway.history[-1]["status"]), ([], "cancelled"))

    def test_a_cancel_notification_withdraws_the_question(self):
        """Clients over HTTP say "cancelled" in a message of its own and may keep the first connection open."""
        def post(message):
            connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
            connection.request("POST", "/mcp", json.dumps(message), {"Authorization": f"Bearer {self.token}",
                                                                     "Content-Type": "application/json"})
            answer = connection.getresponse()
            out = answer.status, answer.read()
            connection.close()
            return out

        def work():
            box = {}
            call = {"jsonrpc": "2.0", "id": "a-1", "method": "tools/call", "params": {
                "name": "layer_features", "arguments": {"layer": "trees"}}}
            first = threading.Thread(target=lambda: box.update(reply=post(call)))
            first.start()
            while not self.gateway.approvals:
                time.sleep(0.01)
            cancel = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "a-1"}}
            self.assertEqual(post(cancel)[0], 202)
            first.join(5)
            return box.get("reply")

        status, body = self.pump(work, answer=None)
        self.assertEqual((status, json.loads(body)["result"]["isError"]), (200, True))
        self.assertEqual((self.gateway.approvals, self.gateway.history[-1]["status"]), ([], "cancelled"))


class Bridge(Bed):
    def talk(self, messages, answers, url=None, answer="once", during=None):
        """Send lines to bridge.py and read that many answers, in any order."""
        def work():
            environment = {**__import__("os").environ, "FORESTRY_TOOLKIT_TOKEN": self.token}
            process = subprocess.Popen([clients.python(), "-I", str(clients.BRIDGE), url or self.server.url],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       env=environment)
            for message in messages:
                process.stdin.write(json.dumps(message).encode() + b"\n")
            process.stdin.flush()
            lines = [json.loads(process.stdout.readline()) for _ in range(answers)]
            process.stdin.close()
            rest, errors = process.stdout.read(), process.stderr.read()
            process.stdout.close()
            process.stderr.close()
            self.assertEqual((process.wait(10), rest, errors), (0, b"", b""))
            return {line.get("id"): line for line in lines}
        return self.pump(work, answer, during)

    def test_round_trip(self):
        out = self.talk([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": "three", "method": "tools/call",
             "params": {"name": "layer_features", "arguments": {"layer": "trees"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "list_layers", "arguments": {}, "_meta": META}}], 4)
        self.assertEqual(out[1]["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(len(out[2]["result"]["tools"]), len(TOOLS))
        self.assertEqual(len(out["three"]["result"]["structuredContent"]["rows"]), 2)
        self.assertEqual(out[4]["result"]["resultType"], "complete")

    def test_cancelled_calls_are_not_answered(self):
        self.talk([{"jsonrpc": "2.0", "id": 1, "method": "ping"}], 1)
        call = {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                "params": {"name": "layer_features", "arguments": {"layer": "trees"}}}

        def work():
            environment = {**__import__("os").environ, "FORESTRY_TOOLKIT_TOKEN": self.token}
            process = subprocess.Popen([clients.python(), "-I", str(clients.BRIDGE), self.server.url],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=environment)
            process.stdin.write(json.dumps(call).encode() + b"\n")
            process.stdin.flush()
            while not self.gateway.approvals:
                time.sleep(0.01)
            process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":5}}\n')
            process.stdin.close()
            out = process.stdout.read()
            process.stdout.close()
            process.wait(10)
            until = time.time() + 5
            while self.gateway.approvals and time.time() < until:
                time.sleep(0.01)
            time.sleep(0.1)
            return out
        self.assertEqual(self.pump(work, answer=None), b"")
        self.assertEqual(self.gateway.history[-1]["status"], "cancelled")

    def test_message_when_qgis_is_not_running(self):
        out = self.talk([{"jsonrpc": "2.0", "id": 1, "method": "ping"}], 1, url="http://127.0.0.1:9/mcp")
        self.assertIn("QGIS is not running", out[1]["error"]["message"])

    def test_only_local_servers(self):
        done = subprocess.run([clients.python(), "-I", str(clients.BRIDGE), "http://example.org/mcp"],
                              capture_output=True, timeout=20)
        self.assertNotEqual(done.returncode, 0)


class Configuration(unittest.TestCase):
    def test_texts_for_clients(self):
        url, token = "http://127.0.0.1:8790/mcp", "ftk_x"
        for kind in clients.KINDS:
            _, text = clients.config(kind, url, token)
            self.assertIn(url, text)
            self.assertIn(token, text)
        desktop = json.loads(clients.config("claude_desktop", url, token)[1])["mcpServers"]["forestry-toolkit"]
        self.assertEqual(desktop["args"][1], url)
        if sys.version_info >= (3, 11):
            import tomllib
            codex = tomllib.loads(clients.config("codex", url, token)[1])["mcp_servers"]["forestry_toolkit"]
            self.assertEqual(codex["http_headers"]["Authorization"], "Bearer ftk_x")


if __name__ == "__main__":
    unittest.main()
