"""
The AI services that the assistant can use. The user chooses one and brings the key.

Two formats cover all of them: the Messages API of Anthropic, and the chat completions of OpenAI, which Gemini, Ollama,
LM Studio and many others understand too. These are plain web requests on purpose: the Python packages of the vendors
need compiled parts, and a QGIS plugin must not contain any.
"""
import base64
import json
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

Service = namedtuple("Service", "provider url key model")
Reply = namedtuple("Reply", "text calls note tokens_in tokens_out")  # calls: [(id, tool, arguments or None)]
Result = namedtuple("Result", "id text png failed")


def name(service):
    """What to call the service in a question to the user."""
    return PROVIDERS[service.provider].title if service.provider != "custom" else urlsplit(service.url).hostname


def is_local(url):
    return urlsplit(url).hostname in ("localhost", "127.0.0.1", "::1")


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

    def __init__(self, service, system, tools):
        self.service, self.messages = service, []
        self.fixed = {"system": system, "max_tokens": 16000, "cache_control": {"type": "ephemeral"},
                      "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["inputSchema"]}
                                for t in tools]}

    def say(self, text):
        self.messages.append({"role": "user", "content": text})

    def ask(self, feedback):
        answer = net.post_json(f"{self.service.url}/messages", {
            "model": self.service.model, **self.fixed, "messages": self.messages}, _headers(self.service), feedback,
            SILENCE)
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


class _Compatible:
    """Chat completions."""

    def __init__(self, service, system, tools):
        self.service, self.messages = service, [{"role": "system", "content": system}]
        self.tools = [{"type": "function", "function": {
            "name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}} for t in tools]

    def say(self, text):
        self.messages.append({"role": "user", "content": text})

    def ask(self, feedback):
        answer = net.post_json(f"{self.service.url}/chat/completions", {
            "model": self.service.model, "messages": self.messages, "tools": self.tools}, _headers(self.service),
            feedback, SILENCE)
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
