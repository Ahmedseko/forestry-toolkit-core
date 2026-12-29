"""
What the user has allowed beyond the tier settings: the execution mode of the assistant, and choices remembered per
client, project and tool. Kept in the settings of the user profile, never in the project file, which others can write.

A client is "assistant|<address of the service>" or "mcp|<name>". Must be used on the main thread.
"""
import hashlib
import json
import os

from qgis.core import QgsProject

from . import policy

MODES = ("read_only", "ask", "trusted", "agent")
ONCE_ONLY = ("network", "edit", "delete")  # these are asked about every time
ROUTINE = ("view", "write")                # what a trusted project and agent mode do without asking


def project_key():
    """Names the open project by where it is saved; empty for a project that was never saved."""
    name = QgsProject.instance().fileName()
    if not name:
        return ""
    if os.path.exists(name):
        name = os.path.normcase(os.path.realpath(name))
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:32]


def _project_name():
    return QgsProject.instance().baseName() or os.path.basename(QgsProject.instance().fileName())


def _load(name):
    try:
        rows = json.loads(policy.setting(name, "[]"))
        return [r for r in rows if isinstance(r, dict)]
    except (ValueError, TypeError):
        return []


def _store(name, rows):
    policy.set_setting(name, json.dumps(rows, ensure_ascii=False) if rows else None)


class Grants:
    def __init__(self):
        self._session = []   # rows like the saved ones, gone with QGIS, the project or "Stop all work"
        self._agent = set()  # clients in agent mode

    def forget_session(self):
        """What lasts only for now: after another project is opened, and after "Stop all work"."""
        self._session.clear()
        self._agent.clear()

    # ---- execution mode, for the assistant
    def mode(self, who):
        if who in self._agent:
            return "agent"
        key = project_key()
        if key and any(r.get("who") == who and r.get("project") == key for r in _load("trusted")):
            return "trusted"
        # Who switched "Read only" off before there were modes keeps being asked about every step.
        choice = policy.setting("assistant_mode", "read_only" if policy.setting("read_only", True) else "ask")
        return choice if choice in ("read_only", "ask") else "read_only"

    def set_mode(self, who, mode):
        if mode not in MODES:
            raise ValueError(f"Unknown mode: {mode}")
        key = project_key()
        if mode == "trusted" and not key:
            raise ValueError("Save the project first: trust belongs to one saved project.")
        self._agent.discard(who)
        _store("trusted", [r for r in _load("trusted") if not (r.get("who") == who and r.get("project") == key)])
        if mode == "agent":
            self._agent.add(who)
        elif mode == "trusted":
            _store("trusted", _load("trusted") + [{"who": who, "project": key, "name": _project_name()}])
        else:
            policy.set_setting("assistant_mode", mode)

    def _read_only(self, who):
        return self.mode(who) == "read_only" if who.startswith("assistant|") else policy.setting("read_only", True)

    # ---- questions
    def choices(self, tier, raw=False):
        """How long a yes may be remembered. raw: the question is about sending rows, coordinates or a picture."""
        if raw or tier in ONCE_ONLY:
            return ("once",)
        project = ("project",) if project_key() else ()
        return ("once", "session", *project, *(() if tier == "data" else ("tool",)))

    def _remembered(self, who, tier, tool, algorithm):
        key = project_key()
        return any((r.get("who"), r.get("tier"), r.get("tool"), r.get("algorithm")) == (who, tier, tool, algorithm)
                   and r.get("project") in ("", key) for r in self._session + _load("grants"))

    def run_verdict(self, who, tier, tool, algorithm=""):
        """'allow', 'ask' or 'deny' for running a tool."""
        choice = policy.mode(tier, self._read_only(who))
        if choice != "ask":
            return choice
        if tier not in ONCE_ONLY and self._remembered(who, tier, tool, algorithm):
            return "allow"
        if tier in ROUTINE and who.startswith("assistant|") and self.mode(who) in ("trusted", "agent"):
            return "allow"
        return "ask"

    def share_verdict(self, who, tool, algorithm="", *, raw):
        """
        'allow', 'ask' or 'deny' for sending a result to the client. raw: rows, values, coordinates or pictures, which
        no mode sends by itself. The rest is structure: names, counts and totals.
        """
        if policy.mode("data", self._read_only(who)) == "deny":
            return "deny"
        if raw:
            return "ask"
        if self._remembered(who, "data", tool, algorithm):
            return "allow"
        if who.startswith("assistant|") and self.mode(who) in ("trusted", "agent"):
            return "allow"
        return "ask"

    # ---- answers
    def remember(self, who, client, choice, tier, tool, algorithm="", raw=False):
        if choice == "once" or choice not in self.choices(tier, raw):
            return
        row = {"who": who, "client": client, "tier": tier, "tool": tool, "algorithm": algorithm,
               "project": "" if choice == "tool" else project_key(), "scope": choice,
               "name": _project_name() if choice == "project" else ""}
        if choice == "session":
            self._session.append(row)
        else:
            _store("grants", [r for r in _load("grants") if r != row] + [row])

    # ---- the list for the user
    def saved(self):
        """Everything remembered, with the trusted projects first."""
        trusted = [{**r, "scope": "trusted"} for r in _load("trusted")]
        return trusted + _load("grants") + list(self._session)

    def revoke(self, row):
        if row.get("scope") == "trusted":
            _store("trusted", [r for r in _load("trusted")
                               if (r.get("who"), r.get("project")) != (row.get("who"), row.get("project"))])
        elif row.get("scope") == "session":
            self._session = [r for r in self._session if r != row]
        else:
            _store("grants", [r for r in _load("grants") if r != row])

    def revoke_client(self, who):
        for row in [r for r in self.saved() if r.get("who") == who]:
            self.revoke(row)

    def revoke_all(self):
        self.forget_session()
        _store("grants", [])
        _store("trusted", [])
