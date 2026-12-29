"""
Web requests for the few tools that go online. They run through QGIS's own network manager, so the proxy, certificate
and SSL settings of the user apply. Every problem becomes a ValueError with a sentence for the user, without any key.

    get(url, headers=None, feedback=None, timeout_s=60) -> bytes
    get_json(url, headers=None, feedback=None, timeout_s=60) -> dict
    post_json(url, body, headers=None, feedback=None, timeout_s=120) -> dict
    post_stream(url, body, on_event, headers=None, feedback=None, timeout_s=120) -> dict or None

They wait for the answer, so call them from a background thread (Processing does that). Cancelling the QgsFeedback
raises Cancelled. timeout_s is the longest silence of the server, not the length of a download.

Why not QgsBlockingNetworkRequest: on an error it writes the full address to the QGIS log and it always stores the
address in the cache folder, but some services (NASA FIRMS) carry the user's key in the address. With Qt 5 it also
reports a timeout as a successful, empty answer.
"""
import json
import re

from qgis.core import QgsNetworkAccessManager
from qgis.PyQt import sip
from qgis.PyQt.QtCore import QEventLoop, QTimer, QUrl
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest

from .core.common import Cancelled

_REASONS = {
    401: "refused access. Check your API key",
    403: "refused access. Check your API key and what it is allowed to do",
    404: "has nothing at this address. Check the address and the name of what you ask for (for the assistant: the "
         "model), or look for a newer version of the plugin",
    429: "received too many requests. Wait some minutes and try again",
}


def get(url, headers=None, feedback=None, timeout_s=60):
    """Body of the answer."""
    return _send(url, None, headers or {}, feedback, timeout_s)


def get_json(url, headers=None, feedback=None, timeout_s=60):
    """The JSON object at an address."""
    return _parse(get(url, headers, feedback, timeout_s), url, headers or {})


def post_json(url, body, headers=None, feedback=None, timeout_s=120):
    """Send body as JSON and return the JSON object that comes back."""
    headers = {"Content-Type": "application/json", **(headers or {})}
    return _parse(_send(url, json.dumps(body).encode(), headers, feedback, timeout_s), url, headers)


def post_stream(url, body, on_event, headers=None, feedback=None, timeout_s=120):
    """
    post_json for a server that may answer with server-sent events: on_event gets each one, parsed, while they arrive,
    and None is returned. A server that answers with one JSON object after all: that object is returned.
    """
    headers = {"Content-Type": "application/json", **(headers or {})}
    events = _Events(on_event)
    answer = _send(url, json.dumps(body).encode(), headers, feedback, timeout_s, events)
    if events.error:
        raise events.error
    if not events.streamed:
        return _parse(answer, url, headers)
    events.feed(b"\n")
    if events.error:
        raise events.error
    return None


class _Events:
    """Cuts a stream into the JSON of its "data:" lines. An exception is kept: a Qt signal must not raise."""

    def __init__(self, on_event):
        self.on_event, self.buffer, self.streamed, self.error = on_event, b"", False, None

    def read(self, reply):
        if sip.isdeleted(reply):  # a queued signal of a finished request; an exception in a slot ends QGIS with Qt 6
            return
        kind = str(reply.header(QNetworkRequest.KnownHeaders.ContentTypeHeader) or "")
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status == 200 and kind.startswith("text/event-stream"):  # anything else is left for the reader at the end
            self.streamed = True
            self.feed(bytes(reply.readAll()))

    def feed(self, data):
        *lines, self.buffer = (self.buffer + data).split(b"\n")
        for line in lines:
            text = line.strip()[5:].strip() if line.startswith(b"data:") else b""
            if not text or text == b"[DONE]" or self.error:
                continue
            try:
                self.on_event(json.loads(text))
            except ValueError as e:
                self.error = e
            except Exception as e:  # noqa: BLE001 - raised again by post_stream
                self.error = ValueError(f"The answer of the service was not understood ({type(e).__name__}).")


def _parse(answer, url, headers):
    try:
        return json.loads(answer)
    except ValueError as e:
        raise ValueError(f"The answer of {QUrl(url).host()} is not valid JSON:{_quote(answer, url, headers)}") from e


def _send(url, data, headers, feedback, timeout_s, events=None):
    request = QNetworkRequest(QUrl(url))
    if request.url().scheme() not in ("https", "http"):  # Qt would also read local files
        raise ValueError("The address of a web service must start with https://")
    for name, value in headers.items():
        request.setRawHeader(name.encode(), value.encode())
    kind = QNetworkRequest.Attribute
    request.setAttribute(kind.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
    request.setAttribute(kind.CacheSaveControlAttribute, False)
    # A key in a header must not follow a redirect to another server.
    request.setAttribute(kind.RedirectPolicyAttribute, QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
    request.setTransferTimeout(int(timeout_s * 1000))
    manager = QgsNetworkAccessManager.instance()
    reply = manager.get(request) if data is None else manager.post(request, data)
    timer = reply.findChild(QTimer, "timeoutTimer")
    if timer is not None:
        timer.deleteLater()  # QGIS's own timeout ignores timeout_s and writes the address to the log
    loop = QEventLoop()
    reply.finished.connect(loop.quit)
    if events is not None:
        def more():
            events.read(reply)
        reply.readyRead.connect(more)
    if feedback is not None:
        feedback.canceled.connect(reply.abort)
    if feedback is None or not feedback.isCanceled():
        # No clicks: when this runs in the main thread, the user could start the same thing twice.
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
    if events is not None:
        reply.readyRead.disconnect(more)
        events.read(reply)  # what came after the last signal
    error, reason, answer = reply.error(), reply.errorString(), bytes(reply.readAll())
    status = reply.attribute(kind.HttpStatusCodeAttribute)
    reply.deleteLater()
    if feedback is not None and feedback.isCanceled():
        raise Cancelled()
    if error == QNetworkReply.NetworkError.NoError:
        return answer
    host = request.url().host()
    if error in (QNetworkReply.NetworkError.OperationCanceledError, QNetworkReply.NetworkError.TimeoutError):
        raise ValueError(f"{host} did not answer within {timeout_s:g} seconds. Try again later.")
    if not status or status < 400:
        raise ValueError(f"No connection to {host}: {_hide(reason, url, headers)}. Check the address, the internet "
                         "connection and the proxy (Settings > Options > Network).")
    text = _REASONS.get(status, "has a problem at the moment. Try again later" if status >= 500
                        else "did not accept the request")
    raise ValueError(f"{host} {text} (HTTP {status}).{_quote(answer, url, headers)}")


def _quote(answer, url, headers):
    """The first words of the server's own explanation, as an extra sentence."""
    text = answer.decode("utf-8", "replace")
    try:  # APIs explain in {"error": {"message": ...}}; Gemini puts that in a list
        data = json.loads(text)
        text = (data[0] if isinstance(data, list) else data)["error"]["message"] + ""
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    text = re.sub(r"(?is)<(script|style|head)\b.*?</\1>|<[^>]+>", " ", text)
    text = " ".join(_hide(text, url, headers).split())
    return f' The server says: "{text[:300]}"' if text else ""


def _hide(text, url, headers):
    """Blank every long piece of the address and of the headers: that is where keys are."""
    address = QUrl(url)
    for piece in re.split(r"[/?&=\s]+", " ".join([address.path(), address.query(), *headers.values()])):
        if len(piece) >= 16:
            text = text.replace(piece, "***")
    return text
