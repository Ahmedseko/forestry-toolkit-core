"""
The only door through which an AI client can use a tool: it checks, asks the user, runs, records and can be shut.

Clients call Gateway.call() from their own threads. Everything that touches QGIS runs on the main thread.
"""
import json
import os
import re
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import Future, wait
from functools import lru_cache
from itertools import count
from pathlib import Path

from qgis.core import Qgis, QgsMessageLog, QgsProcessingException, QgsProject
from qgis.PyQt.QtCore import QObject, Qt, pyqtSignal

from ..i18n import tr
from ..mcp import clients
from ..paths import user_dir
from . import policy
from .grants import Grants
from .policy import Declined, Refused

TOOLS = {}
MAX_CALLS = 8            # at the same time
LOG_BYTES = 2_000_000    # size at which the audit log starts a new file
# These tools return the static catalog only. All other results can contain project information.
CATALOG = {"forestry_tools", "processing_search", "processing_algorithm_info"}


class Tool:
    def __init__(self, name, tier, title, description, properties, required, func, background, tier_of, preview,
                 warn=None):
        self.name, self.tier, self.title, self.description = name, tier, title, description
        self.func, self.background, self.tier_of, self.preview, self.warn = func, background, tier_of, preview, warn
        self.schema = {"type": "object", "properties": properties, "required": list(required),
                       "additionalProperties": False}


def tool(name, tier, title, description, properties=None, required=(), background=False, tier_of=None, preview=None,
         warn=None):
    """
    Register a function as a tool. It gets the Call and the checked arguments, and returns a dict or a Picture.

    title completes "<client> wants to ..." in the approval request. background: the function runs in the client's
    thread and uses call.main() for QGIS. tier_of(arguments) can choose another tier for one call and
    preview(arguments) returns the text that the user is asked to approve; warn(call) returns reasons to ask even
    when no question would be needed. All three run on the main thread.
    """
    def register(func):
        TOOLS[name] = Tool(name, tier, title, description, properties or {}, required, func, background, tier_of,
                           preview, warn)
        return func
    return register


class Picture:
    """A PNG image as a tool result, with facts about it."""

    def __init__(self, png, facts):
        self.png, self.facts = png, facts


def check(schema, value, name="arguments"):
    """Validate a value against the part of JSON Schema that our tools use."""
    kinds = {"object": dict, "array": list, "string": str, "boolean": bool, "integer": int, "number": (int, float)}
    if "anyOf" in schema:  # one schema per type, the form that clients of MCP accept best
        branch = next((s for s in schema["anyOf"] if isinstance(value, kinds[s["type"]])), None)
        if branch is None:
            raise Refused(f"{name} must be of type {' or '.join(s['type'] for s in schema['anyOf'])}.")
        return check(branch, value, name)
    kind = schema.get("type")
    if kind and (not isinstance(value, kinds[kind]) or (isinstance(value, bool) and kind != "boolean")):
        raise Refused(f"{name} must be of type {kind}.")
    if "enum" in schema and value not in schema["enum"]:
        raise Refused(f"{name} must be one of: {', '.join(map(str, schema['enum']))}.")
    if value != value or value in (float("inf"), float("-inf")):
        raise Refused(f"{name} must be a finite number.")
    if "minimum" in schema and value < schema["minimum"] or "maximum" in schema and value > schema["maximum"]:
        raise Refused(f"{name} must be between {schema.get('minimum', '-')} and {schema.get('maximum', '-')}.")
    if isinstance(value, (str, list)) and len(value) > schema.get("maxItems", schema.get("maxLength", 10_000)):
        raise Refused(f"{name} is too long.")
    if kind == "array" and "items" in schema:
        for i, item in enumerate(value):
            check(schema["items"], item, f"{name}[{i}]")
    if kind == "object" and "properties" in schema:
        for key in schema.get("required", ()):
            if key not in value:
                raise Refused(f"{name}: '{key}' is missing.")
        for key, item in value.items():
            if key in schema["properties"]:
                if item is None and key not in schema.get("required", ()) and "anyOf" in schema["properties"][key]:
                    continue  # null for an optional value means that it is left out
                check(schema["properties"][key], item, key)
            elif not schema.get("additionalProperties", True):
                raise Refused(f"{name}: '{key}' is unknown. Allowed: {', '.join(schema['properties']) or 'nothing'}.")


@lru_cache(maxsize=1)
def _home_forms():
    """The home folder as Windows and Python may write it: long, short (AHMEDS~1), with either slash."""
    forms = {str(Path.home())}
    if os.name == "nt":
        import ctypes
        buffer = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.kernel32.GetShortPathNameW(str(Path.home()), buffer, 1024):
            forms.add(buffer.value)
    return sorted({f for form in forms for f in (form, form.replace("\\", "/")) if len(f) > 3},
                  key=len, reverse=True)


def scrub(value):
    """Replace the user's home folder, which contains their name, in every text of a result."""
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v) for v in value]
    if isinstance(value, str):
        flags = re.IGNORECASE if os.name == "nt" else 0  # Windows does not care about the case of a path
        return re.sub("|".join(map(re.escape, _home_forms())), "~", value, flags=flags)
    return value


class Call:
    """One running tool call; tools use it to reach the main thread, report progress and notice a cancellation."""

    _ids = count(1)

    def __init__(self, gateway, used, arguments, client, progress, gone):
        self.id, self.gateway, self.tool = next(self._ids), gateway, used
        self.arguments, self.client = arguments, client
        self.started, self.percent, self.message = time.time(), None, ""
        self._progress, self._gone, self._cancel = progress, gone, threading.Event()

    def main(self, func, *args):
        return self.gateway.main(func, *args, cancelled=self.cancelled)

    def cancel(self):
        self._cancel.set()

    def cancelled(self):
        return self._cancel.is_set() or self.gateway.closed or bool(self._gone and self._gone())

    def report(self, percent, message=""):
        if self._progress:
            self._progress(percent, message)
        if (percent, message) != (self.percent, self.message):
            self.percent, self.message = percent, message
            self.gateway.changed.emit()


class Approval:
    """A question to the user. detail is what would happen, or for data the content that would be shared."""

    def __init__(self, call, tier, detail, picture=None, choices=("once",), raw=False, preview="", content=None,
                 then="", method=False, allowed=False):
        self.call, self.tier, self.detail, self.picture = call, tier, detail, picture
        self.method = method    # the method behind a number has to be confirmed; remembering never covers that
        self.allowed = allowed  # running the tool is permitted already: only the method is asked about
        self.choices = choices  # how long a yes may be remembered
        self.raw, self.preview, self.content = raw, preview, content  # for a summary that a person can read
        self.then = then        # what happens to the result afterwards: 'allow', 'ask', 'deny' or '' for nothing
        self.answer = Future()

    def decide(self, choice):
        """choice: one of self.choices, or 'deny'."""
        if not self.answer.done():
            self.answer.set_result(choice)


class Gateway(QObject):
    changed = pyqtSignal()          # calls, approvals or history changed
    asked = pyqtSignal(object)      # a new Approval waits for the user
    _post = pyqtSignal(object)

    def __init__(self, iface=None, canvas=None):
        super().__init__()
        self.iface, self._canvas = iface, canvas
        self.paused = self.closed = False
        self.calls, self.approvals = OrderedDict(), []
        self.history = deque(maxlen=200)     # dictionaries, newest last
        self.runs, self.screens = OrderedDict(), OrderedDict()
        self.created = {}  # (client, id) -> live layer, never trust project custom properties for edit rights
        self._recent, self.grants, self.epoch = {}, Grants(), 0  # epoch counts the projects that were open
        self.methods = {}  # (client, quantity) -> method of its last run, so that a change is pointed out
        self.requests = {}  # (client, request id) -> set when the client says it cancelled that request
        QgsProject.instance().cleared.connect(self._project_changed)
        self._lock, self._thread = threading.Lock(), threading.get_ident()
        self._post.connect(self._execute, Qt.ConnectionType.QueuedConnection)
        from . import tools_layers, tools_processing, tools_project  # noqa: F401 - importing registers the tools

    # ---- main thread
    def _execute(self, job):
        future, func, args = job
        if future.set_running_or_notify_cancel():
            try:
                future.set_result(func(*args))
            except BaseException as e:  # noqa: BLE001 - handed over to the thread that asked
                future.set_exception(e)

    def main(self, func, *args, cancelled=None):
        """Run func on the main thread and wait for its result."""
        if threading.get_ident() == self._thread:
            return func(*args)
        future = Future()
        self._post.emit((future, func, args))
        while not wait([future], 0.1).done:
            if (self.closed or (cancelled and cancelled())) and future.cancel():
                raise Refused("The call was cancelled.")
        return future.result()

    def canvas(self):
        if self._canvas is None and self.iface is None:
            raise Refused("There is no map window.")
        return self._canvas or self.iface.mapCanvas()

    # ---- calls
    def call(self, name, arguments, client, progress=None, gone=None, who=None):
        """
        Run a tool for a client and return its result: a dict or a Picture. Blocks; never call it on the main thread.

        progress(percent, message) is called from this thread. gone() tells that the client no longer waits. who
        identifies the client for permissions; by default an MCP client of that name.
        Raises KeyError for an unknown tool and Refused, with a text for the client, for everything else.
        """
        used = TOOLS[name]
        call = Call(self, used, arguments, client, progress, gone)
        call.who, call.epoch = who or self.main(_identity, client), self.epoch
        tier, status, note = used.tier, "refused", ""
        try:
            self._admit(call)
            check(used.schema, arguments)
            if used.tier_of:
                tier = self.main(used.tier_of, arguments, cancelled=call.cancelled)
            verdict = self._verdict(call, tier)
            if verdict == "deny":
                where = ("the mode on the Assistant tab, or MCP tab, Permissions"
                         if call.who.startswith("assistant|") else "MCP tab, Permissions")
                raise Declined(f"'{name}' is switched off by the user's settings (permission '{tier}'). Only the user can "
                               f"change that: {where}.")
            shares = name not in CATALOG
            raw = used.tier == "data"  # rows, values and coordinates, as opposed to structure and totals
            if shares and self._share_verdict(call, raw) == "deny":
                raise Declined("Sharing project information is switched off in the user's settings.")
            notes = self.main(used.warn, call, cancelled=call.cancelled) if used.warn else []
            if notes or verdict == "ask" and not (tier in ("data", "info") and shares):
                preview, detail = self.main(_describe, call, cancelled=call.cancelled)
                then = self._share_verdict(call, raw) if shares else ""
                if notes:  # asked in every mode; a remembered yes covers running the tool, never the method
                    preview = "\n".join(notes + ([preview] if preview else []))
                    detail = "\n".join(notes) + "\n\n" + detail
                self._ask(call, tier, detail, preview=preview, then=then, method=bool(notes),
                          allowed=bool(notes) and verdict == "allow")
            if call.cancelled() or self._verdict(call, tier) == "deny":
                raise Refused("The call was cancelled.")
            status = "failed"
            func = used.func
            result = func(call, **arguments) if used.background else self.main(
                lambda: func(call, **arguments), cancelled=call.cancelled)
            result = result if isinstance(result, Picture) else scrub(result)
            if shares:
                status = "refused"
                picture = result if isinstance(result, Picture) else None
                raw = raw or picture is not None
                share = self._share_verdict(call, raw)
                if share == "ask":
                    shown = json.dumps(picture.facts if picture else result, ensure_ascii=False, indent=1)
                    self._ask(call, "data", shown, picture, raw, content=picture.facts if picture else result)
                elif share == "deny":
                    raise Refused("The call was cancelled.")
            status = "done"
            return result
        except Refused as e:
            note = scrub(str(e))
            raise type(e)(note) from e
        except (ValueError, OSError, QgsProcessingException) as e:
            note = scrub(str(e))
            raise Refused(note) from e
        except Exception as e:
            note = f"Internal error in '{name}': {type(e).__name__}"
            QgsMessageLog.logMessage(note, "Forestry Toolkit", Qgis.MessageLevel.Critical)
            raise Refused(note) from e
        finally:
            with self._lock:
                self.calls.pop(call.id, None)
            self._record(call, tier, "cancelled" if status != "done" and call.cancelled() else status, note)

    def _admit(self, call):
        if self.closed:
            raise Refused("The tools are switched off.")
        if self.paused:
            raise Refused("The user paused AI access in QGIS. Wait until they continue.")
        now, limit = time.time(), policy.setting("calls_per_minute", 120)
        with self._lock:
            recent = self._recent.setdefault(call.client, deque())
            while recent and recent[0] < now - 60:
                recent.popleft()
            if len(recent) >= limit:
                raise Refused(f"Too many calls: at most {limit} per minute. Wait a little.")
            if len(self.calls) >= MAX_CALLS:
                raise Refused("Too many calls at the same time. Wait until one has finished.")
            recent.append(now)
            self.calls[call.id] = call
        self.changed.emit()

    def _verdict(self, call, tier):
        return self.main(self.grants.run_verdict, call.who, tier, call.tool.name,
                         str(call.arguments.get("algorithm", "")), cancelled=call.cancelled)

    def _share_verdict(self, call, raw):
        return self.main(lambda: self.grants.share_verdict(call.who, call.tool.name,
                                                           str(call.arguments.get("algorithm", "")), raw=raw),
                         cancelled=call.cancelled)

    def _ask(self, call, tier, detail, picture=None, raw=False, preview="", content=None, then="", method=False,
             allowed=False):
        if call.cancelled():
            raise Refused("The call was cancelled.")
        choices = ("once",) if allowed else self.main(self.grants.choices, tier, raw, call.who,
                                                      cancelled=call.cancelled)
        approval = Approval(call, tier, detail, picture, choices, raw, preview, content, then, method, allowed)
        with self._lock:
            self.approvals.append(approval)
        self.asked.emit(approval)
        self.changed.emit()
        deadline = time.time() + policy.setting("approval_seconds", 300)
        try:
            while not wait([approval.answer], 0.2).done:
                if call.cancelled():
                    raise Refused("The call was cancelled.")
                if time.time() > deadline:
                    raise Refused("The user did not answer the approval request in QGIS in time.")
                call.report(None, "Waiting for the user's approval in QGIS")
            choice = approval.answer.result()
        finally:
            with self._lock:
                self.approvals.remove(approval)
            self.changed.emit()
        if choice not in ("once", "session", "project", "tool"):
            raise Declined("The user declined this in QGIS. Do not try it again without asking them.")
        if call.epoch != self.epoch:
            raise Refused("The project was changed while the user was asked. Look at the project again.")
        if call.cancelled() or self._verdict(call, tier) == "deny":
            raise Refused("The call was cancelled.")
        self.main(lambda: self.grants.remember(call.who, call.client, choice, tier, call.tool.name,
                                               str(call.arguments.get("algorithm", "")), raw=raw),
                  cancelled=call.cancelled)

    # ---- control
    def set_paused(self, paused):
        self.paused = paused
        if paused:
            self.stop()
        self.changed.emit()

    def _project_changed(self):
        self.epoch += 1
        self.grants.forget_session()
        self.methods.clear()
        for approval in list(self.approvals):
            approval.decide("deny")
        self.changed.emit()

    def forget_methods(self, who):
        """A new chat starts a new analysis."""
        for key in [k for k in self.methods if k[0] == who]:
            del self.methods[key]

    def stop(self):
        """Emergency stop: refuse waiting questions, cancel running work, forget what was allowed for the session."""
        self.grants.forget_session()
        self.methods.clear()
        for approval in list(self.approvals):
            approval.decide("deny")
        for call in list(self.calls.values()):
            call.cancel()
        for run in list(self.runs.values()):
            run.cancel()

    def close(self):
        if not self.closed:
            QgsProject.instance().cleared.disconnect(self._project_changed)
        self.closed = True
        self.stop()
        self.created.clear()

    # ---- audit log
    def _record(self, call, tier, status, note):
        entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "client": call.client, "tool": call.tool.name,
                 "tier": tier, "status": status, "seconds": round(time.time() - call.started, 2),
                 "arguments": ", ".join(sorted(set(call.arguments) & set(call.tool.schema["properties"])))
                 if isinstance(call.arguments, dict) else "", "note": "Error" if note else ""}
        self.history.append(entry)
        try:
            with self._lock:
                path = log_path()
                if path.exists() and path.stat().st_size > LOG_BYTES:
                    path.replace(path.with_name("audit.old.jsonl"))
                with open(path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as e:
            QgsMessageLog.logMessage(f"The audit log could not be written: {e}", "Forestry Toolkit",
                                     Qgis.MessageLevel.Warning)
        self.changed.emit()


def _identity(client):
    """An MCP client is its name and its token: a new token under an old name inherits nothing."""
    token = next((c["hash"][:8] for c in clients.load() if c["name"] == client), "")
    return f"mcp|{client}|{token}"


def log_path():
    return user_dir() / "audit.jsonl"


def _describe(call):
    """(the tool's own words about a call, or ''; those words with the exact arguments)."""
    preview = call.tool.preview(call.arguments) if call.tool.preview else ""
    exact = json.dumps(call.arguments, ensure_ascii=False, indent=1) if call.arguments else tr("No further details.")
    return preview, f"{preview}\n\n{exact}" if preview else exact
