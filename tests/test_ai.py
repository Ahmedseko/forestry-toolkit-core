"""The assistant against a small web server on this computer that speaks both formats. No real service is contacted."""
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests import env
from qgis.core import QgsProject
from qgis.PyQt.QtCore import QEvent
from qgis.PyQt.QtWidgets import QApplication, QVBoxLayout, QWidget

from forestry_toolkit import secrets_store
from forestry_toolkit.ai import providers, session
from forestry_toolkit.assist import policy
from forestry_toolkit.assist.gateway import Gateway
from forestry_toolkit.gui.chat import ChatPanel
from forestry_toolkit.gui.options import OptionsPage

KEY = "test-key-0123456789abcdef"


class Fake(ThreadingHTTPServer):
    """Answers with the prepared replies, in order, and keeps the requests."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.replies, self.requests, self.delay = [], [], 0
        threading.Thread(target=self.serve_forever, args=(0.05,), daemon=True).start()


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _answer(self, body=None):
        # The names of headers may arrive in any case: Qt 6 writes them differently from Qt 5.
        self.server.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
        time.sleep(self.server.delay)
        status, reply = self.server.replies.pop(0)
        data = json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):  # noqa: N802
        self._answer()

    def do_POST(self):  # noqa: N802
        self._answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))


def claude(*content, stop="end_turn"):
    return 200, {"type": "message", "role": "assistant", "content": list(content), "stop_reason": stop,
                 "usage": {"input_tokens": 10, "cache_read_input_tokens": 5, "output_tokens": 3}}


def openai(text=None, calls=None, stop="stop"):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = calls
    return 200, {"choices": [{"index": 0, "message": message, "finish_reason": stop}],
                 "usage": {"prompt_tokens": 15, "completion_tokens": 3}}


def call(number, name, arguments, **extra):
    return {"id": number, "type": "function", "function": {"name": name, "arguments": arguments}, **extra}


class Bed(unittest.TestCase):
    def setUp(self):
        QgsProject.instance().clear()
        layer = env.vector("Point", ["POINT(1 1)", "POINT(2 2)"], "name:string", [["a"], ["b"]], name="trees")
        QgsProject.instance().addMapLayer(layer)
        self.fake = Fake()
        self.url = f"http://127.0.0.1:{self.fake.server_port}/v1"
        self.gateway = Gateway()
        self.session, self.said = session.Session(self.gateway), []
        self.session.added.connect(lambda kind, text: self.said.append((kind, text)))
        policy.set_setting("provider", "custom")
        policy.set_setting("url_custom", self.url)
        policy.set_setting("model_custom", "model-1")

    def tearDown(self):
        self.session.close()
        self.gateway.close()
        for name in ("provider", "url_custom", "model_custom", "model_anthropic", "consent_url_custom"):
            policy.set_setting(name, None)
        self.fake.shutdown()
        self.fake.server_close()
        QgsProject.instance().clear()

    def wait(self, answer="once", during=None):
        until = time.time() + 20
        while self.session.busy:
            self.assertLess(time.time(), until, "hangs")
            env.APP.processEvents()
            for approval in list(self.gateway.approvals):
                if answer:
                    approval.decide(answer)
            if during:
                during()
            time.sleep(0.002)
        env.APP.processEvents()
        return self.said

    def ask(self, text, answer="once", during=None):
        self.session.send(text)
        return self.wait(answer, during)

    def kinds(self):
        return [k for k, _ in self.said]


class Compatible(Bed):
    def test_named_active_layer_is_not_automatic_context(self):
        trees = QgsProject.instance().mapLayersByName("trees")[0]
        self.gateway.iface = type("Iface", (), {"activeLayer": lambda _: trees})()
        self.fake.replies = [openai("ok")]
        self.ask("Do you see anything?")
        self.assertEqual(self.fake.requests[0][2]["messages"][-1]["content"], "Do you see anything?")

    def test_changed_address_requires_new_consent_and_drops_history(self):
        self.fake.replies = [openai("one"), openai("two")]
        self.ask("First")
        policy.set_setting("consent_url_custom", self.url)
        policy.set_setting("url_custom", "https://example.invalid/v1")
        with self.assertRaisesRegex(ValueError, "Confirm"):
            self.session.send("Second")
        policy.set_setting("url_custom", self.url + "/other")
        self.ask("Third")
        self.assertNotIn("First", json.dumps(self.fake.requests[1][2]))

    def test_declined_metadata_is_not_sent(self):
        self.fake.replies = [openai(calls=[call("c1", "list_layers", "{}")]), openai("OK")]
        self.ask("List", answer="deny")
        result = self.fake.requests[1][2]["messages"][-1]["content"]
        self.assertIn("declined", result)
        self.assertNotIn("trees", result)

    def test_answer_without_tools(self):
        self.fake.replies = [openai("**Hello**")]
        self.assertEqual(self.ask("Hi"), [("user", "Hi"), ("assistant", "**Hello**")])
        path, headers, body = self.fake.requests[0]
        self.assertEqual((path, body["model"], [m["role"] for m in body["messages"]]),
                         ("/v1/chat/completions", "model-1", ["system", "user"]))
        self.assertNotIn("Authorization", headers)
        self.assertEqual(self.session.tokens, (15, 3))

    def test_tool_calls_go_through_the_gateway(self):
        signed = call("c2", "layer_features", '{"layer": "trees"}', extra_content={"google": {"thought_signature": "s"}})
        self.fake.replies = [openai(calls=[call("c1", "list_layers", ""), signed], stop="tool_calls"), openai("Two trees.")]
        self.ask("How many trees?")
        self.assertEqual(self.kinds(), ["user", "tool", "tool", "assistant"])
        messages = self.fake.requests[1][2]["messages"]
        self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant", "tool", "tool"])
        self.assertEqual(messages[2]["tool_calls"][1], signed, "fields we do not know must come back unchanged")
        self.assertEqual([r["name"] for r in json.loads(messages[4]["content"])["rows"]], ["a", "b"])
        self.assertEqual([(h["client"], h["status"]) for h in self.gateway.history],
                         [("Assistant (127.0.0.1)", "done")] * 2)

    def test_declined_wrong_and_unknown_calls(self):
        self.fake.replies = [openai(calls=[
            call("c1", "layer_features", '{"layer": "trees"}'), call("c2", "run_python", "{}"),
            call("c3", "list_layers", "{broken"), call("c4", "layer_info", '{"nonsense": 1}')]), openai("Fine.")]
        self.ask("Read the trees", answer="deny")
        texts = [m["content"] for m in self.fake.requests[1][2]["messages"] if m["role"] == "tool"]
        for text, part in zip(texts, ("declined", "no tool 'run_python'", "valid JSON", "missing")):
            self.assertIn(part, text)
        self.assertNotIn('"a"', json.dumps(self.fake.requests), "declined contents must never be sent")

    def test_pictures_follow_in_a_user_message(self):
        chat = providers.conversation(providers.current(), "s", [])
        chat.results([providers.Result("c1", "{}", b"png", False)])
        self.assertEqual([m["role"] for m in chat.messages], ["system", "tool", "user"])
        self.assertTrue(chat.messages[-1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,"))

    def test_error_and_try_again(self):
        self.fake.replies = [(500, {"error": {"message": "overloaded"}}), openai("Now it works.")]
        self.ask("Hi")
        self.assertEqual(self.kinds(), ["user", "error"])
        self.assertIn("overloaded", self.said[-1][1])
        self.ask("")
        self.assertEqual(self.said[-1], ("assistant", "Now it works."))
        self.assertEqual([m["role"] for m in self.fake.requests[1][2]["messages"]], ["system", "user"])

    def test_the_reason_of_the_service_is_shown_without_its_json(self):
        self.fake.replies = [(404, [{"error": {"code": 404, "message": "models/x is not found"}}])]
        self.ask("Hi")
        self.assertIn('The server says: "models/x is not found"', self.said[-1][1])

    def test_a_refused_analysis_names_the_algorithm_and_where_to_allow_it(self):
        policy.set_setting("read_only", True)
        try:
            self.fake.replies = [openai(calls=[call("c1", "processing_run", '{"algorithm": "native:buffer", "parameters": {}}')]),
                                 openai("No.")]
            self.ask("Buffer the trees")
            line = next(text for kind, text in self.said if kind == "tool")
            self.assertIn("(native:buffer)", line)
            self.assertIn("MCP tab", line)
        finally:
            policy.set_setting("read_only", False)

    def test_strange_answers_do_not_break_the_session(self):
        for reply in ({"hello": 1}, {"choices": []}, {"choices": [{"message": None}]}, []):
            with self.subTest(str(reply)):
                self.fake.replies = [(200, reply)]
                self.ask("Hi")
                self.assertEqual(self.said[-1][0], "error")
                self.assertFalse(self.session.busy)

    def test_stop_while_waiting(self):
        self.fake.replies, self.fake.delay = [openai("late")], 3
        started = time.time()
        self.ask("Hi", during=lambda: self.fake.requests and self.session.stop())
        self.assertLess(time.time() - started, 2.5)
        self.assertEqual(self.said[-1], ("note", "Stopped."))

    def test_stop_during_an_approval_keeps_the_conversation_valid(self):
        self.fake.replies = [openai(calls=[call("c1", "layer_features", '{"layer": "trees"}'),
                                           call("c2", "list_layers", "{}")]), openai("ok")]
        self.ask("Read", answer=None, during=lambda: self.gateway.approvals and self.session.stop())
        self.assertEqual(self.gateway.history[-1]["status"], "cancelled")
        self.ask("Go on")
        roles = [m["role"] for m in self.fake.requests[-1][2]["messages"]]
        self.assertEqual(roles, ["system", "user", "assistant", "tool", "tool", "user"])

    def test_the_loop_ends(self):
        self.fake.replies = [openai(calls=[call(f"c{i}", "list_layers", "{}")]) for i in range(session.MAX_STEPS + 1)]
        self.ask("Loop")
        self.assertEqual((len(self.fake.requests), self.said[-1][0]), (session.MAX_STEPS, "note"))

    def test_clear_forgets_everything(self):
        self.fake.replies = [openai("one"), openai("two")]
        self.ask("First")
        self.session.clear()
        self.ask("Second")
        self.assertNotIn("First", json.dumps(self.fake.requests[1][2]))
        self.assertEqual(self.session.tokens, (15, 3))

    def test_another_model_starts_a_new_conversation(self):
        self.fake.replies = [openai("one"), openai("two")]
        self.ask("First")
        policy.set_setting("model_custom", "model-2")
        self.ask("Second")
        body = self.fake.requests[1][2]
        self.assertEqual((body["model"], len(body["messages"])), ("model-2", 2))

    def test_tools_that_are_switched_off_are_not_offered(self):
        self.fake.replies = [openai("one")]
        self.ask("First")
        names = {t["function"]["name"] for t in self.fake.requests[0][2]["tools"]}
        self.assertIn("layer_features", names)
        self.assertNotIn("delete_features", names)


class Claude(Bed):
    def setUp(self):
        super().setUp()
        self.original = providers.PROVIDERS["anthropic"]
        providers.PROVIDERS["anthropic"] = self.original._replace(url=self.url)
        secrets_store.set_secret("ai_anthropic", KEY)
        policy.set_setting("model_anthropic", "fixture-model")
        policy.set_setting("provider", "anthropic")

    def tearDown(self):
        providers.PROVIDERS["anthropic"] = self.original
        secrets_store.delete_secret("ai_anthropic")
        super().tearDown()

    def test_tool_loop(self):
        thinking = {"type": "thinking", "thinking": "", "signature": "abc"}
        use = {"type": "tool_use", "id": "t1", "name": "layer_features", "input": {"layer": "trees"}}
        first = claude(thinking, {"type": "text", "text": "I look."}, use, stop="tool_use")
        self.fake.replies = [first, claude({"type": "text", "text": "Two."})]
        self.ask("How many?")
        self.assertEqual(self.kinds(), ["user", "assistant", "tool", "assistant"])
        path, headers, one = self.fake.requests[0]
        self.assertEqual((path, headers["x-api-key"], headers["anthropic-version"], one["model"]),
                         ("/v1/messages", KEY, "2026-10-21", "fixture-model"))
        two = self.fake.requests[1][2]
        # The service refuses a conversation whose earlier part changed, so everything before must be identical.
        self.assertEqual({k: v for k, v in two.items() if k != "messages"},
                         {k: v for k, v in one.items() if k != "messages"})
        self.assertEqual(two["messages"][0], one["messages"][0])
        self.assertEqual(two["messages"][1]["content"], first[1]["content"])
        result = two["messages"][2]["content"][0]
        self.assertEqual((result["type"], result["tool_use_id"], result["is_error"]), ("tool_result", "t1", False))
        self.assertEqual(self.session.tokens, (30, 6))

    def test_a_call_that_was_cut_off_does_not_run(self):
        use = {"type": "tool_use", "id": "t1", "name": "list_layers", "input": {}}
        self.fake.replies = [claude(use, stop="max_tokens"), claude({"type": "text", "text": "Sorry."})]
        self.ask("Hi")
        self.assertEqual(len(self.gateway.history), 0)
        self.assertTrue(self.fake.requests[1][2]["messages"][-1]["content"][0]["is_error"])

    def test_refusal(self):
        self.fake.replies = [claude(stop="refusal"), claude({"type": "text", "text": "Yes."})]
        self.ask("Hi")
        self.assertEqual(self.said[-1][0], "note")
        self.ask("Something else")
        self.assertEqual([m["role"] for m in self.fake.requests[1][2]["messages"]], ["user", "user"])

    def test_wrong_key_is_never_shown(self):
        self.fake.replies = [(401, {"type": "error", "error": {"type": "authentication_error",
                                                               "message": f"invalid x-api-key {KEY}"}})]
        self.ask("Hi")
        self.assertEqual(self.said[-1][0], "error")
        self.assertIn("API key", self.said[-1][1])
        self.assertNotIn(KEY, self.said[-1][1])


class Setup(Bed):
    def test_what_is_missing_is_said(self):
        for provider, part in (("", "Choose a service"), ("nonsense", "Choose a service"), ("openai", "API key")):
            policy.set_setting("provider", provider)
            with self.assertRaisesRegex(ValueError, part):
                providers.current()
        policy.set_setting("provider", "custom")
        policy.set_setting("model_custom", "")
        with self.assertRaisesRegex(ValueError, "model"):
            providers.current()

    def test_addresses(self):
        for good in ("https://example.org/v1/", "http://localhost:11434/v1", "http://127.0.0.1:1/v1", "http://[::1]:1/v1"):
            self.assertFalse(providers.check_url(good).endswith("/"))
        for bad in ("http://example.org/v1", "http://192.168.1.5:11434/v1", "ftp://example.org", "example.org", "",
                    "http://localhost.example.org/v1", "file:///c:/x",
                    "https://user:pass@example.org/v1",  # pragma: allowlist secret
                    "https://example.org/v1?key=test", "http://localhost:0", "https://example.org/v1#private"):
            with self.subTest(bad), self.assertRaises(ValueError):
                providers.check_url(bad)

    def test_model_list(self):
        self.fake.replies = [(200, {"data": [{"id": "b"}, {"id": "a"}]}), (200, {"data": None}), (404, {})]
        service = providers.current()
        self.assertEqual(providers.models(service), ["b", "a"])
        self.assertEqual(self.fake.requests[0][0], "/v1/models")
        for _ in range(2):
            with self.assertRaises(ValueError):
                providers.models(service)


class Settings(Bed):
    def setUp(self):
        super().setUp()
        policy.set_setting("provider", "openai")
        policy.set_setting("model_openai", "fixture-model")
        secrets_store.delete_secret("ai_openai")

    def tearDown(self):
        secrets_store.delete_secret("ai_openai")
        super().tearDown()

    def test_the_panel_sees_a_key_saved_in_the_settings_window(self):
        window = QWidget()
        panel = ChatPanel(None, self.gateway)
        QVBoxLayout(window).addWidget(panel)
        window.show()
        self.assertIn("needs an API key", panel.view.toPlainText())
        secrets_store.set_secret("ai_openai", KEY)
        QApplication.sendEvent(window, QEvent(QEvent.Type.WindowActivate))  # the settings window was closed
        self.assertNotIn("needs an API key", panel.view.toPlainText())
        window.close()

    def test_a_tested_key_is_not_saved_and_the_page_says_so(self):
        page = OptionsPage(None)
        page.provider.setCurrentIndex(page.provider.findData("openai"))
        page._tested("openai", ["m"])
        self.assertNotIn("OK", page.answer.text())
        page.key.edit.setText(KEY)
        page._tested("openai", ["m"])
        self.assertIn("OK", page.answer.text())
        self.assertNotIn(KEY, page.answer.text())
        self.assertFalse(secrets_store.has_secret("ai_openai"))


if __name__ == "__main__":
    unittest.main()
