"""
What the user has allowed beyond the tier settings: the execution mode of the assistant, and choices remembered per
client, project and tool. Kept in the settings of the user profile, never in the project file, which others can write.

A client is "assistant|<service>|<address>|local or remote" or "mcp|<name>|<start of the hash of its token>". Only an
assistant whose model runs on this computer counts as local: every MCP client is a program that may send on what it
gets. Nothing saved lets a result go to a remote client. Must be used on the main thread.
"""
import hashlib
import json
import os

from qgis.core import QgsProject

from . import policy

MODES = ("read_only", "ask", "trusted", "agent")
ONCE_ONLY = ("network", "edit", "delete")  # these are asked about every time
ROUTINE = ("view", "write")                # what a trusted project and agent mode do without asking


def is_local(who):
    return who.startswith("assistant|") and who.endswith("|local")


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


# Why a yes cannot be remembered, shown next to the choice (gui/approvals.py).
WHY_NOT = {
    "network": "This uses a web service, so it is asked about every time.",
    "edit": "This changes existing data or saves the project, so it is asked about every time.",
    "delete": "This deletes features, so it is asked about every time.",
    "raw": "This sends rows, values, coordinates or a picture, so it is asked about every time.",
    "unsaved": "Save the project first: this choice belongs to one saved project.",
    "remote": "This client may send data elsewhere, so it cannot be allowed in every project.",
    "remote_data": "This client may send data elsewhere: sending results to it is remembered only until QGIS or the "
                   "project closes.",
    "data": "Results are never sent automatically in every project.",
}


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
    def choices(self, tier, raw=False, who=""):
        """How long a yes may be remembered. raw: the question is about sending rows, coordinates or a picture."""
        if raw or tier in ONCE_ONLY:
            return ("once",)
        project = ("project",) if project_key() else ()
        if is_local(who):
            return ("once", "session", *project, *(() if tier == "data" else ("tool",)))
        # A service elsewhere: nothing for all projects, and a yes to send is only remembered until QGIS closes.
        return ("once", "session") if tier == "data" else ("once", "session", *project)

    def why_not(self, choice, tier, raw=False, who=""):
        """In words for the user, why a yes cannot be remembered that long; '' when it can."""
        if choice in self.choices(tier, raw, who):
            return ""
        if tier in ONCE_ONLY:
            return WHY_NOT[tier]
        if raw:
            return WHY_NOT["raw"]
        if tier == "data" and not is_local(who):
            return WHY_NOT["remote_data"]
        if choice == "project":
            return WHY_NOT["unsaved"]
        return WHY_NOT["data" if tier == "data" else "remote"]

    def _rows(self, who, tier, tool, algorithm):
        key = project_key()
        return [r for r in self._session + _load("grants")
                if (r.get("who"), r.get("tier"), r.get("tool"), r.get("algorithm")) == (who, tier, tool, algorithm)
                and r.get("project") in ("", key)]

    def run_verdict(self, who, tier, tool, algorithm=""):
        """'allow', 'ask' or 'deny' for running a tool."""
        choice, rows = policy.mode(tier, self._read_only(who)), self._rows(who, tier, tool, algorithm)
        if choice == "deny" or any(r.get("deny") for r in rows):
            return "deny"
        if choice == "allow":
            return "allow"
        if tier not in ONCE_ONLY and any(r.get("scope") in self.choices(tier, who=who) for r in rows):
            return "allow"
        if tier in ROUTINE and who.startswith("assistant|") and self.mode(who) in ("trusted", "agent"):
            return "allow"
        return "ask"

    def share_verdict(self, who, tool, algorithm="", *, raw):
        """
        'allow', 'ask' or 'deny' for sending a result to the client. raw: rows, values, coordinates or pictures, which
        no mode sends by itself. The rest is structure: names, counts and totals.
        """
        rows = self._rows(who, "data", tool, algorithm)
        if policy.mode("data", self._read_only(who)) == "deny" or any(r.get("deny") for r in rows):
            return "deny"
        if raw:
            return "ask"
        if any(r.get("scope") in self.choices("data", who=who) for r in rows):
            return "allow"
        # A saved trust sends results only when nothing leaves this computer; agent mode is chosen anew each time.
        mode = self.mode(who) if who.startswith("assistant|") else ""
        return "allow" if mode == "agent" or (mode == "trusted" and is_local(who)) else "ask"

    # ---- changes by the user
    def scopes(self, row, deny=False):
        """How long a remembered choice may last when the user changes it. Saying never is always allowed."""
        if row.get("scope") == "trusted":
            return ()
        project = ("project",) if row.get("project") or project_key() else ()
        if deny:
            return ("session", *project, "tool")
        local, data = is_local(row.get("who", "")), row.get("tier") == "data"
        if data and not local:
            return ("session",)
        return ("session", *project, *(("tool",) if local and not data else ()))

    def change(self, row, scope, deny=False):
        if scope not in self.scopes(row, deny):
            raise ValueError("That cannot be remembered for this client.")
        project = "" if scope == "tool" else row.get("project") or project_key()
        new = {k: v for k, v in row.items() if k != "deny"}
        new.update(scope=scope, project=project,
                   name=(row.get("name") or _project_name()) if scope == "project" else "")
        if deny:
            new["deny"] = True
        self.revoke(row)
        if scope == "session":
            self._session.append(new)
        else:
            _store("grants", [*_load("grants"), new])

    # ---- answers
    def remember(self, who, client, choice, tier, tool, algorithm="", raw=False):
        if choice == "once" or choice not in self.choices(tier, raw, who):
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
        """Everything of a client, under whatever token it had."""
        for row in [r for r in self.saved() if f"{r.get('who')}|".startswith(f"{who}|")]:
            self.revoke(row)

    def revoke_all(self):
        self.forget_session()
        _store("grants", [])
        _store("trusted", [])
