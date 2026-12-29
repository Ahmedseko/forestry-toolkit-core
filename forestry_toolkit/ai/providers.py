"""
The AI services that the assistant can use. The user chooses one and brings the key.

Two formats cover all of them: the Messages API of Anthropic, and the chat completions of OpenAI, which Gemini, Ollama,
LM Studio and many others understand too. These are plain web requests on purpose: the Python packages of the vendors
need compiled parts, and a QGIS plugin must not contain any.
"""
import base64
import json
import re
from collections import namedtuple
from urllib.parse import urlsplit

from .. import net
from ..assist.policy import setting
from ..secrets_store import get_secret

# url: fixed for the web services, a changeable default for the others. key_page: where the user gets a key.
Provider = namedtuple("Provider", "title url claude model key_page")
PROVIDERS = {
    "anthropic": Provider("Claude (Anthropic)", "https://api.anthropic.com/v1", True, "claude-opus-5-6",
                          "https://platform.claude.com/settings/keys"),
    "openai": Provider("OpenAI", "https://api.openai.com/v1", False, "", "https://platform.openai.com/api-keys"),
    "gemini": Provider("Gemini (Google)", "https://generativelanguage.googleapis.com/v1beta/openai", False, "",
                       "https://aistudio.google.com/apikey"),
    "ollama": Provider("Ollama", "http://localhost:11434/v1", False, "", ""),
    "lmstudio": Provider("LM Studio", "http://localhost:1234/v1", False, "", ""),
    "custom": Provider("Other service (OpenAI format)", "", False, "", ""),
}
CHANGEABLE = ("ollama", "lmstudio", "custom")  # services whose address the user may set
SILENCE = 600    # seconds; a model can think for minutes before the first byte arrives
OLD_RESULT, OLD_KEEP = 600, 400  # characters: a longer tool result of an earlier question is cut down to this
OLD_MOST = 3000                  # unless it says how to calculate: then only its explanations are left out

Service = namedtuple("Service", "provider url key model")
Reply = namedtuple("Reply", "text calls note tokens_in tokens_out")  # calls: [(id, tool, arguments or None)]
Result = namedtuple("Result", "id text png failed")


def name(service):
    """What to call the service in a question to the user."""
    return PROVIDERS[service.provider].title if service.provider != "custom" else urlsplit(service.url).hostname


def _shortened(text):
    """
    A long result of an earlier question, made smaller. The parameters of an algorithm and the outcome of a run stay,
    without their explanations: a model that no longer sees the options of an equation, or the totals, guesses them.
    """
    try:
        data = json.loads(text)
        if "parameters" in data:
            data["parameters"] = [{k: v for k, v in p.items() if k != "help"} for p in data["parameters"]]
            drop = ("about", "outputs")
        else:
            data["results"], drop = data["results"], ("percent", "seconds")  # KeyError: not the result of a run
            if "method" in data:
                data["method"] = {k: v for k, v in data["method"].items() if k != "assumptions"}
        kept = json.dumps({k: v for k, v in data.items() if k not in drop}, ensure_ascii=False, separators=(",", ":"))
        if len(kept) <= OLD_MOST:
            return kept
    except (ValueError, TypeError, KeyError, AttributeError):
        pass  # not such a result
    return text[:OLD_KEEP] + " …[shortened to save tokens; call the tool again for all]"


def is_local(url):
    return urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1")


def identity(provider, url, model):
    """
    Who the assistant is for the permissions. The address alone does not tell where the model runs: a program on this
    computer can pass everything on, as Ollama does for its "cloud" models.
    """
    local = provider in ("ollama", "lmstudio") and is_local(url) and not re.search(r"[:-]cloud$", model or "")
    return f"assistant|{provider}|{url}|{'local' if local else 'remote'}"


def check_url(url):
    """The address without a slash at the end. Raises ValueError when it would carry data unencrypted over a network."""
    url = url.strip().rstrip("/")
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None
            or parts.query or parts.fragment or "\\" in url or any(c.isspace() for c in url)):
        raise ValueError("Enter the address of the service, for example https://example.org/v1.")
    if parts.port == 0:
        raise ValueError("Enter a valid service port.")
    if parts.scheme == "http" and not is_local(url):
        raise ValueError("Only a service on this computer may use http. Any other address must start with https, "
                         "otherwise others in the network can read your key and your data.")
    return url


def address(provider):
    saved = setting(f"url_{provider}", "") if provider in CHANGEABLE else ""
    return saved or PROVIDERS[provider].url


def current():
    """The service the user chose. Raises ValueError with what is missing. Call it on the main thread."""
    provider = setting("provider", "")
    if provider not in PROVIDERS:
        raise ValueError("Choose a service for the assistant in the settings first.")
    url = check_url(address(provider))
    key = get_secret(f"ai_{provider}")
    if not key and provider not in CHANGEABLE:
        raise ValueError(f"{PROVIDERS[provider].title} needs an API key. Enter it in the settings.")
    model = setting(f"model_{provider}", PROVIDERS[provider].model)
    if not model:
        raise ValueError("Choose a model first. The button 'Test the connection' in the settings lists them.")
    return Service(provider, url, key, model)


def _headers(service):
    if PROVIDERS[service.provider].claude:
        return {"x-api-key": service.key, "anthropic-version": "2026-10-21"}
    return {"Authorization": f"Bearer {service.key}"} if service.key else {}


def models(service, feedback=None):
    """Query the model catalog only when the user asks to test the connection."""
    query = "?limit=1000" if PROVIDERS[service.provider].claude else ""
    answer = net.get(f"{service.url}/models{query}", _headers(service), feedback, 20)
    try:
        return [m["id"] for m in json.loads(answer)["data"]]
    except (ValueError, KeyError, TypeError) as e:
        raise ValueError(f"{urlsplit(service.url).hostname} answered, but not with a list of models. Check the "
                         "address; it usually ends with /v1.") from e


def conversation(service, system, tools):
    return (_Claude if PROVIDERS[service.provider].claude else _Compatible)(service, system, tools)


class _Claude:
    """Messages API. The history only grows: the service refuses a conversation whose earlier part was changed."""
    fixed_tools = True

    def __init__(self, service, system, tools):
        self.service, self.messages = service, []
        self.fixed = {"system": system, "max_tokens": 16000, "cache_control": {"type": "ephemeral"},
                      "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]}
                                for t in tools]}

    def say(self, text):
        self.messages.append({"role": "user", "content": text})

    def ask(self, feedback, on_text=None):
        stream = _ClaudeStream(on_text)
        answer = net.post_stream(f"{self.service.url}/messages", {
            "model": self.service.model, **self.fixed, "messages": self.messages, "stream": True}, stream.add,
            _headers(self.service), feedback, SILENCE)
        if answer is None:
            answer = stream.message()
        content, stop, usage = answer.get("content") or [], answer.get("stop_reason"), answer.get("usage") or {}
        if content:
            self.messages.append({"role": "assistant", "content": content})  # unchanged, with the thinking blocks
        note = {"refusal": "The model declined to answer. Ask in another way or start a new conversation.",
                "max_tokens": "The answer was cut off because it became too long."}.get(stop, "")
        # Only a turn that ended for the tools has complete arguments.
        calls = [(b["id"], b["name"], b["input"] if stop == "tool_use" else None) for b in content
                 if b["type"] == "tool_use"]
        return Reply("\n\n".join(b["text"] for b in content if b["type"] == "text"), calls, note,
                     sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                     "cache_read_input_tokens")), usage.get("output_tokens") or 0)

    def results(self, results):
        def content(r):
            picture = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                    "data": base64.b64encode(r.png).decode()}}] if r.png else []
            return [{"type": "text", "text": r.text}, *picture]
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": r.id, "content": content(r), "is_error": r.failed} for r in results]})


class _ClaudeStream:
    """The events of a streamed Messages answer, put together to what the answer without streaming would have been."""

    def __init__(self, on_text):
        self.on_text, self.answer, self.blocks, self.parts, self.done = on_text, {}, {}, {}, False

    def add(self, event):
        kind = event.get("type")
        if kind == "message_start":
            self.answer = event["message"]
        elif kind == "content_block_start":
            self.blocks[event["index"]] = dict(event["content_block"])
            if event["content_block"]["type"] == "text" and len(self.blocks) > 1 and self.on_text:
                self.on_text("\n\n")
        elif kind == "content_block_delta":
            delta, index = event["delta"], event["index"]
            block = self.blocks[index]
            if delta["type"] == "text_delta":
                block["text"] = block.get("text", "") + delta["text"]
                if self.on_text:
                    self.on_text(delta["text"])
            elif delta["type"] == "input_json_delta":
                self.parts[index] = self.parts.get(index, "") + delta["partial_json"]
            elif delta["type"] in ("thinking_delta", "signature_delta"):  # sent back to the service unchanged
                key = delta["type"].split("_")[0]
                block[key] = block.get(key, "") + delta[key]
        elif kind == "content_block_stop":
            text = self.parts.pop(event["index"], "")
            if text:
                try:
                    self.blocks[event["index"]]["input"] = json.loads(text)
                except ValueError:
                    pass  # cut off; the stop reason tells that the calls cannot be used
        elif kind == "message_delta":
            self.answer.update(event.get("delta") or {})
            self.answer["usage"] = {**(self.answer.get("usage") or {}), **(event.get("usage") or {})}
        elif kind == "message_stop":
            self.done = True
        elif kind == "error":
            raise ValueError(f'The service reports: "{str((event.get("error") or {}).get("message", ""))[:300]}"')

    def message(self):
        if not self.done:
            raise ValueError("The answer of the service was interrupted. Try again.")
        return {**self.answer, "content": [self.blocks[i] for i in sorted(self.blocks)]}


class _CompatibleStream:
    """The same for chat completions."""

    def __init__(self, on_text):
        self.on_text, self.fields, self.calls, self.stop, self.usage = on_text, {}, [], None, None
        self.indexes = {}  # index of a delta -> position in calls

    def add(self, event):
        if event.get("error"):
            error = event["error"]
            text = error.get("message", error) if isinstance(error, dict) else error
            raise ValueError(f'The service reports: "{str(text)[:300]}"')
        self.usage = event.get("usage") or self.usage
        for choice in event.get("choices") or ():
            self.stop = choice.get("finish_reason") or self.stop
            for key, value in (choice.get("delta") or {}).items():
                if key == "tool_calls":
                    for delta in value or ():
                        self._call(delta)
                elif value is not None and key != "role":
                    old = self.fields.get(key)
                    self.fields[key] = old + value if isinstance(value, str) and isinstance(old, str) else value
                    if key == "content" and value and self.on_text:
                        self.on_text(value)

    def _call(self, delta):
        """One part of a tool call. Not every service numbers them, and some repeat one number for two calls."""
        number, identity = delta.get("index"), delta.get("id")
        place = self.indexes.get(number) if number is not None else (len(self.calls) - 1 if self.calls else None)
        if place is None or (identity and self.calls[place].get("id") not in (None, identity)):
            place = len(self.calls)
            self.calls.append({"type": "function", "function": {"name": "", "arguments": ""}})
            if number is not None:
                self.indexes[number] = place
        call = self.calls[place]
        for key, value in delta.items():
            if key == "function":
                call["function"]["name"] = value.get("name") or call["function"]["name"]
                call["function"]["arguments"] += value.get("arguments") or ""
            elif key != "index" and value is not None:
                call[key] = value

    def answer(self):
        if self.stop is None:
            raise ValueError("The answer of the service was interrupted. Try again.")
        message = {"role": "assistant", **self.fields}
        if self.calls:
            message["tool_calls"] = self.calls
        return {"choices": [{"message": message, "finish_reason": self.stop}], "usage": self.usage}


class _Compatible:
    """Chat completions."""
    fixed_tools = False

    def __init__(self, service, system, tools):
        self.service, self.messages = service, [{"role": "system", "content": system}]
        self.use(tools)

    def use(self, tools):
        self.tools = [{"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}} for t in tools]

    def say(self, text):
        for m in self.messages:  # what earlier questions read is not sent in full again and again
            if m["role"] == "tool" and len(m["content"]) > OLD_RESULT:
                m["content"] = _shortened(m["content"])
            elif m["role"] == "user" and isinstance(m["content"], list):
                m["content"] = "(Pictures that were shown earlier; get new ones if you need them.)"
        self.messages.append({"role": "user", "content": text})

    def ask(self, feedback, on_text=None):
        stream = _CompatibleStream(on_text)
        usage = ({"stream_options": {"include_usage": True}}  # the others count without being asked, or not at all
                 if self.service.provider in ("openai", "gemini") else {})
        answer = net.post_stream(f"{self.service.url}/chat/completions", {
            "model": self.service.model, "messages": self.messages, "tools": self.tools, "stream": True, **usage},
            stream.add, _headers(self.service), feedback, SILENCE)
        if answer is None:
            answer = stream.answer()
        try:
            choice, usage = answer["choices"][0], answer.get("usage") or {}
            # Kept with fields we do not know: Gemini wants the signature of its thoughts back with a tool call.
            message = {k: v for k, v in choice["message"].items() if v is not None and v != []}
        except (KeyError, IndexError, TypeError) as e:
            raise ValueError("The service answered in a format that the assistant does not understand.") from e
        text, stop, calls = message.get("content") or "", choice.get("finish_reason"), []
        if not message.get("tool_calls"):
            message["content"] = text
        self.messages.append(message)
        for call in message.get("tool_calls", ()):
            try:
                arguments = json.loads(call["function"].get("arguments") or "{}")
            except ValueError:
                arguments = None
            calls.append((call["id"], call["function"]["name"], None if stop == "length" else arguments))
        note = {"content_filter": "The service blocked this answer. Ask in another way or start a new conversation.",
                "length": "The answer was cut off because it became too long."}.get(stop, "")
        return Reply(text, calls, note, usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0)

    def results(self, results):
        for r in results:
            self.messages.append({"role": "tool", "tool_call_id": r.id, "content": r.text})
        pictures = [{"type": "image_url", "image_url": {
            "url": "data:image/png;base64," + base64.b64encode(r.png).decode()}} for r in results if r.png]
        if pictures:  # a tool message can only hold text in this format
            self.messages.append({"role": "user", "content": [
                {"type": "text", "text": "The pictures that the tools returned, in the same order."}, *pictures]})
