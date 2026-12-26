"""Atomic, thread-scoped storage for the Codex Todo checklist."""

import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path


MAX_TASKS = 200
MAX_CHANGES = 200
TITLE_LIMIT = 240
NOTE_LIMIT = 500
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")
_TERMINAL = {"done", "skipped"}
_TRANSITIONS = {
    "focus": "active", "done": "done", "reopen": "pending",
    "skip": "skipped", "block": "blocked",
}
_FIELDS = {
    "start": {"goal", "tasks", "replace"},
    "add": {"title", "before"},
    "edit": {"id", "title"},
    "move": {"id", "before"},
    **{op: {"id", "note"} for op in _TRANSITIONS},
    **{op: set() for op in ("pause", "resume", "clear", "touch")},
}
OPERATIONS = tuple(_FIELDS)


def _database() -> Path:
    override = os.environ.get("CODEX_TODO_HOME")
    if override is not None:
        home = Path(override)
        if not home.is_absolute():
            raise ValueError("CODEX_TODO_HOME must be an absolute path")
    else:
        base = Path(os.environ.get("LOCALAPPDATA", ""))
        if not base.is_absolute():
            suffix = "AppData/Local" if os.name == "nt" else ".local/share"
            base = Path.home() / suffix
        home = base / "CodexTodo"
    return home / "tasks.sqlite3"


def _identifier(value, label):
    if (not isinstance(value, str) or not 1 <= len(value) <= 256
            or value != value.strip() or _CONTROL.search(value)):
        raise ValueError(f"Missing or invalid {label}")


def _text(value, label, limit=TITLE_LIMIT):
    if (not isinstance(value, str) or len(value) > limit or _CONTROL.search(value)
            or (label != "note" and not value.strip())):
        raise ValueError(f"Invalid {label}. Provide one line of at most {limit} characters")
    return value.strip()


def _task(number, title):
    return {"id": number, "title": _text(title, "title"), "status": "pending", "note": ""}


def _index(tasks, number):
    if type(number) is not int or number < 1:
        raise ValueError("Expected a positive integer task ID")
    for pos, task in enumerate(tasks):
        if task["id"] == number:
            return pos
    raise ValueError(f"Unknown task #{number}")


def _start(board, change):
    replace = change.get("replace", False)
    if type(replace) is not bool:
        raise ValueError("replace must be a boolean")
    if board and not replace and any(t["status"] not in _TERMINAL for t in board["tasks"]):
        raise ValueError("Unfinished work remains. Confirm replacement before using replace=true")
    titles = change.get("tasks")
    if not isinstance(titles, list) or not 1 <= len(titles) <= MAX_TASKS:
        raise ValueError(f"Provide 1 to {MAX_TASKS} task titles")
    return {
        "goal": _text(change.get("goal"), "goal"),
        "tasks": [_task(i, title) for i, title in enumerate(titles, 1)],
        "paused": False,
    }


def _transition(tasks, change):
    task = tasks[_index(tasks, change.get("id"))]
    status = _TRANSITIONS[change["op"]]
    if status == "active":
        if task["status"] in _TERMINAL:
            raise ValueError("Reopen a finished task before focusing it")
        for other in tasks:
            if other["status"] == "active" and other is not task:
                other["status"] = "pending"
    if status != task["status"] or "note" in change:
        task["note"] = _text(change.get("note", ""), "note", NOTE_LIMIT)
    task["status"] = status


def _apply(board, change, turn_id):
    if not isinstance(change, dict):
        raise ValueError("Each change must be an object")
    change = {k: v for k, v in change.items() if v is not None}
    op = change.get("op")
    if not isinstance(op, str) or op not in _FIELDS:
        raise ValueError("Unknown or missing checklist operation")
    if change.keys() - _FIELDS[op] - {"op"}:
        raise ValueError(f"Unexpected fields for {op}")
    if op == "clear":
        return None
    if op == "start":
        board = _start(board, change)
    if board is None:
        raise ValueError("No checklist in this thread. Start one first")
    if op in ("pause", "resume"):
        board["paused"] = op == "pause"
        board["last_turn"] = ""
        return board

    tasks = board["tasks"]
    if op in ("add", "move"):
        if op == "add":
            if len(tasks) >= MAX_TASKS:
                raise ValueError(f"At most {MAX_TASKS} tasks per list")
            task = _task(len(tasks) + 1, change.get("title"))
        else:
            task = tasks.pop(_index(tasks, change.get("id")))
        pos = _index(tasks, change["before"]) if "before" in change else len(tasks)
        tasks.insert(pos, task)
    elif op == "edit":
        task = tasks[_index(tasks, change.get("id"))]
        task["title"] = _text(change.get("title"), "title")
    elif op in _TRANSITIONS:
        _transition(tasks, change)

    # Keep one focus when actionable work remains, including after a reopen.
    if not any(t["status"] == "active" for t in tasks):
        for task in tasks:
            if task["status"] == "pending":
                task["status"] = "active"
                break
    board["last_turn"] = "" if board["paused"] else turn_id
    return board


def _load(db, thread_id):
    row = db.execute(
        "SELECT revision, payload FROM boards WHERE thread_id = ?", (thread_id,)
    ).fetchone()
    if row is None:
        return 0, None
    revision, payload = row
    if payload is None:
        return revision, None
    board = json.loads(payload)
    # v0.1 saved visibility with the tasks. The terminal now owns that setting.
    # Leave existing rows untouched until the next checklist edit.
    board.pop("visible", None)
    board["revision"] = revision
    return revision, board


def read(thread_id: str) -> dict | None:
    """Fetch one snapshot. Polling the footer never initializes a database."""
    _identifier(thread_id, "thread ID")
    path = _database()
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        # A concurrent first write may still be creating the schema.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'boards'").fetchone():
            return None
        return _load(db, thread_id)[1]


def update(thread_id: str, changes: list[dict], *, turn_id: str = "",
           expected_revision: int | None = None) -> dict | None:
    """Apply one all-or-nothing batch. Revision zero means no current checklist."""
    current, _ = update_with_changes(thread_id, changes, turn_id=turn_id,
                                     expected_revision=expected_revision)
    return current


def update_with_changes(thread_id: str, changes: list[dict], *, turn_id: str = "",
                        expected_revision: int | None = None) -> tuple[dict | None, list[dict]]:
    """Return the committed snapshot and final task changes from the same transaction."""
    _identifier(thread_id, "thread ID")
    if turn_id != "":
        _identifier(turn_id, "turn ID")
    if not isinstance(changes, list) or not 1 <= len(changes) <= MAX_CHANGES:
        raise ValueError(f"Provide 1 to {MAX_CHANGES} changes")
    if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 0):
        raise ValueError("expected_revision must be a nonnegative integer")

    path = _database()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(path, timeout=2)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS boards (
            thread_id TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT
        )""")
        revision, board = _load(db, thread_id)
        if expected_revision is not None and expected_revision != (revision if board else 0):
            raise ValueError("Checklist changed. Read the current revision and retry")
        # Compare final task values to catch automatic focus changes without
        # reporting intermediate states or every neighbor shifted by a move.
        before = {t["id"]: (i, t.copy()) for i, t in enumerate(board["tasks"])} if board else {}
        moved = set()
        for change in changes:
            board = _apply(board, change, turn_id)
            if change["op"] in ("start", "clear"):
                before.clear()
                moved.clear()
            elif change["op"] == "move":
                moved.add(change["id"])

        # A clear removes all task data but keeps the counter to reject old edits
        # if a new list starts in this same thread.
        revision += 1
        payload = None
        changed = []
        if board is not None:
            for index, task in enumerate(board["tasks"]):
                old_index, old_task = before.get(task["id"], (None, None))
                if task != old_task or (task["id"] in moved and index != old_index):
                    changed.append(task)
            board.pop("revision", None)
            payload = json.dumps(board, ensure_ascii=False, separators=(",", ":"))
            board["revision"] = revision
        db.execute("INSERT OR REPLACE INTO boards VALUES (?, ?, ?)", (thread_id, revision, payload))
        return board, changed
