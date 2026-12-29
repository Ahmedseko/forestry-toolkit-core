"""The assistant against a small web server on this computer that speaks both formats. No real service is contacted."""
import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from tests import env
from qgis.core import QgsFeedback, QgsNetworkAccessManager, QgsProject
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from forestry_toolkit import net, secrets_store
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
        stream = isinstance(reply, tuple)  # a tuple of events is sent as they are, without [DONE]
        data = b"".join(b"event: x\r\ndata: " + json.dumps(e).encode() + b"\r\n\r\n" for e in reply) if stream \
            else json.dumps(reply).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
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


def chunk(delta=None, stop=None, usage=None):
    event = {"choices": [{"index": 0, "delta": delta or {}, "finish_reason": stop}]}
    return {**event, "usage": usage} if usage else event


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


class Streaming(Bed):
    def setUp(self):
        super().setUp()
        self.parts = []
        self.session.partial.connect(self.parts.append)

    def test_text_and_calls_arrive_in_pieces(self):
        signature = {"google": {"thought_signature": "abc"}}
        first = (chunk({"role": "assistant", "content": "Let me "}), chunk({"content": "look."}),
                 chunk({"tool_calls": [{"index": 0, "id": "c1", "extra_content": signature,
                                        "function": {"name": "list_layers", "arguments": ""}}]}),
                 chunk({"tool_calls": [{"index": 0, "function": {"arguments": "{}"}}]}),
                 chunk({"tool_calls": [{"index": 0, "id": "c2",
                                        "function": {"name": "project_crs", "arguments": "{}"}}]}),
                 chunk(stop="tool_calls", usage={"prompt_tokens": 20, "completion_tokens": 4}))
        self.fake.replies = [(200, first), (200, (chunk({"content": "Done."}), chunk(stop="stop")))]
        self.ask("Look")
        self.assertEqual([t for k, t in self.said if k == "assistant"], ["Let me look.", "Done."])
        self.assertEqual("".join(self.parts), "Let me look.Done.")
        sent = self.fake.requests[1][2]["messages"]
        calls = sent[-3]["tool_calls"]
        self.assertEqual([(c["id"], c["function"]["name"], c["function"]["arguments"]) for c in calls],
                         [("c1", "list_layers", "{}"), ("c2", "project_crs", "{}")])
        self.assertEqual(calls[0]["extra_content"], signature, "Gemini wants its signature back")
        self.assertEqual([m["role"] for m in sent[-2:]], ["tool", "tool"])
        self.assertEqual(self.session.tokens, (20, 4))

    def test_a_cut_off_stream_and_an_error_in_it(self):
        self.fake.replies = [(200, (chunk({"content": "Half"}),)), (200, ({"error": {"message": "busy"}},))]
        self.ask("One")
        self.assertIn("interrupted", self.said[-1][1])
        self.ask("")
        self.assertIn("busy", self.said[-1][1])
        self.assertEqual(self.said[-1][0], "error")

    def test_the_stream_of_the_messages_api(self):
        secrets_store.set_secret("ai_anthropic", KEY)
        self.addCleanup(secrets_store.delete_secret, "ai_anthropic")
        service = providers.Service("anthropic", self.url, KEY, "model-1")
        chat = providers.conversation(service, "s", [])
        chat.say("Hi")

        def delta(index, kind, **data):
            return {"type": "content_block_delta", "index": index, "delta": {"type": kind, **data}}

        def block(index, **content):
            return {"type": "content_block_start", "index": index, "content_block": content}
        start = {"role": "assistant", "content": [], "usage": {"input_tokens": 9, "output_tokens": 1}}
        events = ({"type": "message_start", "message": start},
                  block(0, type="thinking", thinking="", signature=""), delta(0, "signature_delta", signature="sig"),
                  {"type": "content_block_stop", "index": 0},
                  block(1, type="text", text=""), delta(1, "text_delta", text="Hello"),
                  {"type": "content_block_stop", "index": 1},
                  block(2, type="tool_use", id="t1", name="list_layers", input={}),
                  delta(2, "input_json_delta", partial_json='{"type": "vec'),
                  delta(2, "input_json_delta", partial_json='tor"}'), {"type": "content_block_stop", "index": 2},
                  {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 7}},
                  {"type": "message_stop"})
        self.fake.replies = [(200, events)]
        box, said = {}, []
        thread = threading.Thread(target=lambda: box.update(reply=chat.ask(QgsFeedback(), said.append)))
        thread.start()
        until = time.time() + 20
        while thread.is_alive():
            self.assertLess(time.time(), until, "hangs")
            env.APP.processEvents()
            time.sleep(0.002)
        reply = box["reply"]
        self.assertEqual((reply.text, reply.calls, reply.tokens_in, reply.tokens_out),
                         ("Hello", [("t1", "list_layers", {"type": "vector"})], 9, 7))
        self.assertEqual(chat.messages[-1]["content"][0], {"type": "thinking", "thinking": "", "signature": "sig"})
        self.assertEqual("".join(said).strip(), "Hello")

    def test_a_late_signal_of_a_finished_reply_is_ignored(self):
        """It arrives while the next request runs its event loop; raising there ends QGIS with Qt 6."""
        reply = QgsNetworkAccessManager.instance().get(QNetworkRequest(QUrl("http://127.0.0.1:9/")))
        reply.abort()
        sip.delete(reply)
        net._Events(lambda event: None).read(reply)


class Economy(Bed):
    def offered(self, request):
        return [t["function"]["name"] for t in self.fake.requests[request][2]["tools"]]

    def test_few_tools_until_the_model_asks_for_more(self):
        policy.set_setting("read_only", False)
        self.addCleanup(policy.set_setting, "read_only", None)
        self.fake.replies = [openai(calls=[call("c1", "more_tools", '{"group": "map"}')]), openai("ok")]
        self.ask("Style it")
        self.assertIn("processing_run", self.offered(0))
        self.assertNotIn("layer_style", self.offered(0))
        self.assertNotIn("delete_features", self.offered(0))
        self.assertIn("layer_style", self.offered(1))
        self.assertLess(len(json.dumps(self.fake.requests[0][2]["tools"])), 9000)

    def test_read_only_offers_nothing_that_writes(self):
        self.fake.replies = [openai(calls=[call("c1", "more_tools", '{"group": "edit"}')]), openai("ok")]
        self.ask("Change it")
        self.assertNotIn("processing_run", self.offered(0))
        self.assertNotIn("update_attributes", self.offered(1))

    def test_earlier_results_are_shortened_and_long_ones_cut(self):
        QgsProject.instance().addMapLayer(env.vector(
            "Point", [f"POINT({i} 0)" for i in range(400)], "note:string",
            [["a long remark about one tree " * 3] for _ in range(400)], name="notes"))
        self.fake.replies = [openai(calls=[call("c1", "layer_features", '{"layer": "notes", "limit": 400}')]),
                             openai("ok"), openai("ok")]
        self.ask("Read")
        first = self.fake.requests[1][2]["messages"][-1]["content"]
        self.assertTrue(session.RESULT_LIMIT < len(first) < session.RESULT_LIMIT + 200)
        self.ask("And now?")
        later = self.fake.requests[2][2]["messages"][3]
        self.assertEqual(later["role"], "tool")
        self.assertLess(len(later["content"]), 600)

    def test_earlier_results_keep_what_the_next_calculation_needs(self):
        """A model that no longer sees the options of an equation, or the method and totals, guesses them."""
        policy.set_setting("read_only", False)
        self.addCleanup(policy.set_setting, "read_only", None)
        QgsProject.instance().addMapLayer(env.vector("Point", ["POINT(500000 9900000)"], "dbh_cm:double,height_m:double",
                                                     [[30, 20]], name="stems"))
        self.fake.replies = [
            openai(calls=[call("c1", "processing_algorithm_info", '{"algorithm": "forestry:treebiomass"}'),
                          call("c2", "processing_run",
                               '{"algorithm": "forestry:treebiomass", "parameters": {"INPUT": "stems"}}')]),
            openai("ok"), openai("ok")]
        self.ask("Biomass", answer="once")
        self.ask("Now with another equation")
        info, run = [m["content"] for m in self.fake.requests[2][2]["messages"] if m["role"] == "tool"]
        self.assertIn("Chave et al. 2005, moist forest", info)
        self.assertNotIn('"help"', info)
        self.assertLess(len(info), 2500)
        run = json.loads(run)
        self.assertEqual(run["method"]["values"]["Equation"], "Chave et al. 2014 with height (tropics)")
        self.assertIn("above-ground biomass", " ".join(run["log"]))
        self.assertNotIn("assumptions", run["method"])

    def test_the_token_limit_of_a_conversation(self):
        policy.set_setting("token_budget", 10)
        self.addCleanup(policy.set_setting, "token_budget", None)
        self.fake.replies = [openai("one")]
        self.ask("Hi")
        self.ask("Again")
        self.assertEqual((len(self.fake.requests), self.said[-1][0]), (1, "note"))
        self.assertIn("limit", self.said[-1][1])

    def test_a_tool_reports_its_state_and_layers(self):
        cards = []
        self.session.tool.connect(cards.append)
        self.fake.replies = [openai(calls=[call("c1", "list_layers", "{}")]), openai("ok")]
        self.ask("List", answer="deny")
        self.assertEqual([(c["name"], c["status"]) for c in cards],
                         [("list_layers", "running"), ("list_layers", "denied")])
        facts = {"results": {"OUTPUT": {"layer": "l1", "name": "n"}, "COUNT": 3}}
        self.assertEqual(session.outputs_of("processing_run", facts), [{"id": "l1", "name": "n"}])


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
            run = call("c1", "processing_run", '{"algorithm": "native:buffer", "parameters": {}}')
            self.fake.replies = [openai(calls=[run]), openai("No.")]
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


class EveryProvider(Bed):
    def test_a_tool_round_trip_in_the_format_of_each_provider(self):
        """Against the stand-in only: the address, the key header and the shape of the second request."""
        saved = dict(providers.PROVIDERS)
        self.addCleanup(providers.PROVIDERS.update, saved)
        for provider, known in saved.items():
            with self.subTest(provider):
                self.session.clear()
                web = provider not in providers.CHANGEABLE
                if web:
                    providers.PROVIDERS[provider] = known._replace(url=self.url)
                    secrets_store.set_secret(f"ai_{provider}", KEY)
                    self.addCleanup(secrets_store.delete_secret, f"ai_{provider}")
                for name, value in (("provider", provider), (f"model_{provider}", "model-1"),
                                    *(() if web else ((f"url_{provider}", self.url),))):
                    policy.set_setting(name, value)
                    self.addCleanup(policy.set_setting, name, None)
                if known.claude:
                    use = {"type": "tool_use", "id": "c1", "name": "list_layers", "input": {}}
                    replies = [claude(use, stop="tool_use"), claude({"type": "text", "text": "One layer."})]
                else:
                    replies = [openai(calls=[call("c1", "list_layers", "{}")]), openai("One layer.")]
                self.fake.replies, self.fake.requests[:], self.said[:] = replies, [], []
                self.ask("Which layers?")
                self.assertEqual(self.said[-1], ("assistant", "One layer."))
                path, headers, first = self.fake.requests[0]
                self.assertEqual(path, "/v1/messages" if known.claude else "/v1/chat/completions")
                self.assertEqual((headers.get("x-api-key"), headers.get("authorization")),
                                 (KEY, None) if known.claude else (None, f"Bearer {KEY}" if web else None))
                self.assertEqual("stream_options" in first, provider in ("openai", "gemini"))
                last = self.fake.requests[1][2]["messages"][-1]
                result = last["content"][0] if known.claude else last
                self.assertEqual(result.get("tool_use_id") or result.get("tool_call_id"), "c1")
                self.assertIn("trees", str(result["content"]))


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
        panel = ChatPanel(None, self.gateway)
        self.assertIn("needs an API key", panel.text())
        page = OptionsPage(None)
        page.provider.setCurrentIndex(page.provider.findData("openai"))
        page.model.setEditText("fixture-model")
        page.key.edit.setText(KEY)
        page.apply()  # OK in the settings, opened from anywhere
        self.assertNotIn("needs an API key", panel.text())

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
