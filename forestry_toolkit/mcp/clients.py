"""
Clients that may connect to the MCP server, each with its own token that can be withdrawn.

Only the SHA-256 of a token is stored: the token itself is shown once, when the client is added.
"""
import hashlib
import hmac
import json
import secrets
import shutil
import sys
import time
from pathlib import Path

from qgis.core import QgsSettings

SETTING = "forestry_toolkit/mcp/clients"
BRIDGE = Path(__file__).with_name("bridge.py")
KINDS = {"claude_code": "Claude Code", "claude_desktop": "Claude Desktop", "codex": "Codex",
         "other": "Other MCP client"}
_cache = {}  # hash -> name; read from the threads of the server


def load():
    """[{name, hash, created}]. Call it on the main thread before the server starts."""
    try:
        known = json.loads(QgsSettings().value(SETTING, "[]"))
    except ValueError:
        known = []
    _cache.clear()
    _cache.update({c["hash"]: c["name"] for c in known})
    return known


def _save(known):
    QgsSettings().setValue(SETTING, json.dumps(known))
    load()


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def add(name):
    """Register a client and return its token. A second client with the same name gets a number."""
    known = load()
    names, unique, n = {c["name"] for c in known}, name, 2
    while unique in names:
        unique, n = f"{name} {n}", n + 1
    token = "ftk_" + secrets.token_urlsafe(32)
    _save([*known, {"name": unique, "hash": _hash(token), "created": time.strftime("%Y-%m-%d")}])
    return unique, token


def remove(name):
    _save([c for c in load() if c["name"] != name])


def of_header(header):
    """Name of the client whose token is in an Authorization header, or None."""
    scheme, _, token = header.partition(" ")
    given, found = _hash(token.strip()), None
    for known, name in list(_cache.items()):
        if hmac.compare_digest(known, given):
            found = name
    return found if scheme.lower() == "bearer" else None


def python():
    """A Python that can run bridge.py: the one QGIS brings along, or the one of the system."""
    own = Path(sys.exec_prefix) / ("python.exe" if sys.platform == "win32" else "bin/python3")
    return str(own) if own.exists() else shutil.which("python3") or "python3"


def config(kind, url, token):
    """(where it goes, text) to connect a client of this kind."""
    bearer = f"Bearer {token}"
    if kind == "claude_code":
        return "terminal", (f"claude mcp add --transport http forestry-toolkit {url} "
                            f"--header \"Authorization: {bearer}\"")
    if kind == "claude_desktop":
        return "claude_desktop_config.json", json.dumps({"mcpServers": {"forestry-toolkit": {
            "command": python(), "args": [str(BRIDGE), url], "env": {"FORESTRY_TOOLKIT_TOKEN": token}}}}, indent=2)
    if kind == "codex":
        return "~/.codex/config.toml", (f'[mcp_servers.forestry_toolkit]\nurl = "{url}"\n'
                                        f'http_headers = {{ "Authorization" = "{bearer}" }}\ntool_timeout_sec = 600\n')
    return "mcp.json", json.dumps({"mcpServers": {"forestry-toolkit": {
        "type": "http", "url": url, "headers": {"Authorization": bearer}}}}, indent=2)
