"""
Earlier conversations, as files on this computer: what was shown, never the data that a tool returned. Nothing here
is read by the assistant or a tool.
"""
import json
import re
import time

from ..paths import user_dir

KEPT = 50
_NAME = re.compile(r"\d{8}-\d{6}-\d{6}")


def new_id():
    now = time.time()
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + f"-{int(now * 1e6) % 1_000_000:06d}"


def _folder():
    folder = user_dir() / "chats"
    folder.mkdir(exist_ok=True)
    return folder


def _path(chat):
    if not _NAME.fullmatch(chat):
        raise ValueError(f"Not a conversation: {chat}")
    return _folder() / f"{chat}.json"


def save(chat, entries):
    """entries: [[kind, text]]. A conversation in which the user wrote nothing is not kept."""
    title = next((text for kind, text in entries if kind == "user"), "")
    if not title:
        return
    data = {"title": " ".join(title.split())[:60], "entries": entries}
    _path(chat).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    for old in sorted(_folder().glob("*.json"), reverse=True)[KEPT:]:
        old.unlink(missing_ok=True)


def load(chat):
    """(title, entries); ([], []) when it cannot be read."""
    try:
        data = json.loads(_path(chat).read_text(encoding="utf-8"))
        return str(data["title"]), [[str(kind), str(text)] for kind, text in data["entries"]]
    except (OSError, ValueError, KeyError, TypeError):
        return "", []


def chats():
    """[(id, title)], newest first."""
    found = [p.stem for p in sorted(_folder().glob("*.json"), reverse=True) if _NAME.fullmatch(p.stem)]
    return [(chat, title) for chat in found for title in [load(chat)[0]] if title]


def delete(chat):
    _path(chat).unlink(missing_ok=True)


def delete_all():
    for path in _folder().glob("*.json"):
        path.unlink(missing_ok=True)
