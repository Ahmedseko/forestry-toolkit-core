"""
Model Context Protocol, without transport: turns one JSON-RPC message into one answer.

Speaks the stateless revision 2026-07-28 and, for older clients, the revisions that begin with "initialize".
"""
import base64
import json
import threading

from ..assist.gateway import TOOLS, Picture, Refused

MODERN = "2026-07-28"
LEGACY = ("2025-11-25", "2025-06-18", "2025-03-26")
META = "io.modelcontextprotocol/"
INSTRUCTIONS = (
    "Tools for the QGIS project that is open on the user's computer, with forestry analysis tools. Start with "
    "project_info and list_layers. Find analysis tools with forestry_tools or processing_search, read their parameters "
    "with processing_algorithm_info, then use processing_run. The user may have to approve a call in QGIS, so a call "
    "can take minutes. A refusal is the user's decision: do not work around it. Results are estimates; say how they "
    "were made and what was not checked.")


class RpcError(Exception):
    def __init__(self, code, message, status=200, data=None):
        super().__init__(message)
        self.code, self.status, self.data = code, status, data


def server_info(version):
    return {"name": "forestry-toolkit-core", "title": "Forestry Toolkit for QGIS", "version": version}


def tool_list():
    """The tools in the form of tools/list. Hints follow from the permission tier."""
    out = []
    for used in TOOLS.values():
        out.append({"name": used.name, "title": used.title[:1].upper() + used.title[1:], "description": used.description,
                    "inputSchema": used.schema, "annotations": {
                        "readOnlyHint": used.tier in ("info", "data"), "destructiveHint": used.tier in ("edit", "delete"),
                        "idempotentHint": used.tier in ("info", "data", "view"),
                        "openWorldHint": used.name == "processing_run"}})
    return out


def answer(gateway, message, headers, client, version, progress=None, gone=None):
    """
    (HTTP status, response object or None) for one message. headers: a mapping with lower-case names.

    progress(percent, text) and gone() are handed to the tool call.
    """
    request_id = message.get("id") if isinstance(message, dict) else None
    try:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            raise RpcError(-32600, "Not a JSON-RPC 2.0 request.", 400)
        method, params = message["method"], message.get("params", {})
        if not isinstance(params, dict) or not isinstance(params.get("_meta", {}), dict):
            raise RpcError(-32602, "params and params._meta must be objects.", 400)
        if "id" not in message:
            if method == "notifications/cancelled" and isinstance(params.get("requestId"), (str, int)):
                event = gateway.requests.get((client, params["requestId"]))  # only the client's own requests
                if event:
                    event.set()
            return 202, None
        if isinstance(request_id, bool) or not isinstance(request_id, (str, int)):
            request_id = None
            raise RpcError(-32600, "id must be a string or a number.", 400)
        modern = _check_version(method, params, headers)
        key = (client, request_id)
        event = gateway.requests.setdefault(key, threading.Event())
        try:  # a client cancels by closing the connection or by a notification
            result = _result(gateway, method, params, client, version, modern, progress,
                             lambda: event.is_set() or bool(gone and gone()))
        finally:
            gateway.requests.pop(key, None)
        if modern:
            result = {"resultType": "complete", **result}
        return 200, {"jsonrpc": "2.0", "id": request_id, "result": result}
    except RpcError as e:
        error = {"code": e.code, "message": str(e)}
        if e.data is not None:
            error["data"] = e.data
        return e.status, {"jsonrpc": "2.0", "id": request_id, "error": error}


def _check_version(method, params, headers):
    """True for a request of the stateless revision, after checking what that revision demands."""
    meta, header = params.get("_meta", {}), headers.get("mcp-protocol-version")
    stated = meta.get(META + "protocolVersion")
    if stated is None and (header is None or header in LEGACY or method == "initialize"):
        return False
    if stated is None or META + "clientCapabilities" not in meta:
        raise RpcError(-32602, f"params._meta needs {META}protocolVersion and {META}clientCapabilities.", 400)
    if stated != MODERN:
        raise RpcError(-32022, "Unsupported protocol version.", 400, {"supported": [MODERN], "requested": stated})
    name = params.get("name") if method == "tools/call" else None
    for key, value in (("mcp-protocol-version", stated), ("mcp-method", method), ("mcp-name", name)):
        if value is not None and headers.get(key) != value:
            raise RpcError(-32020, f"The header {key} is missing or does not match the request.", 400)
    return True


def _result(gateway, method, params, client, version, modern, progress, gone):
    if method == "initialize" and not modern:
        wanted = params.get("protocolVersion")
        return {"protocolVersion": wanted if wanted in LEGACY else LEGACY[0], "capabilities": {"tools": {}},
                "serverInfo": server_info(version), "instructions": INSTRUCTIONS}
    if method == "server/discover" and modern:
        return {"supportedVersions": [MODERN], "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS,
                "ttlMs": 3_600_000, "cacheScope": "private", "_meta": {META + "serverInfo": server_info(version)}}
    if method == "ping" and not modern:
        return {}
    if method == "tools/list":
        return {"tools": tool_list(), **({"ttlMs": 3_600_000, "cacheScope": "private"} if modern else {})}
    if method == "tools/call":
        return _call(gateway, params, client, progress, gone)
    raise RpcError(-32601, f"Unknown method '{method}'.", 404)


def _call(gateway, params, client, progress, gone):
    name, arguments = params.get("name"), params.get("arguments", {})
    if not isinstance(arguments, dict):
        raise RpcError(-32602, "Tool arguments must be an object.")
    if not isinstance(name, str) or name not in TOOLS:
        raise RpcError(-32602, f"Unknown tool '{name}'.")
    try:
        result = gateway.call(name, arguments, client, progress, gone)
    except Refused as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    facts = result.facts if isinstance(result, Picture) else result
    content = [{"type": "text", "text": json.dumps(facts, ensure_ascii=False)}]
    if isinstance(result, Picture):
        content.append({"type": "image", "mimeType": "image/png", "data": base64.b64encode(result.png).decode()})
    return {"content": content, "structuredContent": facts, "isError": False}
