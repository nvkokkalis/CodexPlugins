"""Render a Codex statusline UI tree using only the displayed thread's snapshot."""

import ntpath
import re
from collections import Counter


_NEIGHBORS = 3
_BAR_WIDTH = 8
_STYLE = {
    "done": ("✓", "green"),
    "active": ("▶", "accent"),
    "pending": ("○", "status-metadata"),
    "blocked": ("!", "yellow"),
    "skipped": ("−", "status-metadata"),
}
_DEFAULT_ITEMS = ("model-with-reasoning", "current-dir", "context-used", "run-state", "task-progress")
_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def _text(value, color, *, limit=160, **style):
    # Keep even very long Unicode input within Codex's aggregate leaf-text limit.
    value = " ".join(_UNSAFE.sub(" ", value).split())
    if len(value) > limit:
        value = value[:limit - 1].rstrip() + "…"
    return {
        "type": "text",
        "props": {"color": color, **style},
        "children": [value],
    }


def _line(parts, separator=""):
    # Clamp the entire line, not just individual fields. Codex does not report
    # terminal dimensions in the provider snapshot.
    children = []
    for part in parts:
        if children and separator:
            children.append(separator)
        children.append(part)
    return {"type": "text", "props": {"maxLines": 1}, "children": children}


def _task(task, limit):
    status = task["status"]
    symbol, color = _STYLE[status]
    label = f"{symbol} #{task['id']} {task['title']}"
    if status == "blocked" and task.get("note"):
        label += " — " + task["note"]
    return _text(label, color, limit=limit, weight="bold" if status == "active" else "normal",
                 italic=status == "skipped")


def _checklist(board):
    if not board:
        return []
    tasks = board.get("tasks", [])
    counts = Counter(task["status"] for task in tasks)
    total = len(tasks) - counts["skipped"]
    done = counts["done"]
    if done == total:
        return []

    # If everything left is blocked, lead with the first blocker.
    anchor = next(key for key in ("active", "pending", "blocked") if counts[key])
    focus = next(i for i, t in enumerate(tasks) if t["status"] == anchor)
    filled = done * _BAR_WIDTH // total
    header = [_text(f"{done}/{total}", "status-progress", weight="bold"), " "]
    if filled:
        header.append(_text("━" * filled, "green"))
    header.append(_text("─" * (_BAR_WIDTH - filled), "status-metadata"))
    if board.get("paused"):
        header.extend([" ", _text("Paused", "yellow")])
    header.extend([" ", _task(tasks[focus], 72)])
    if counts["skipped"]:
        header.extend([" · ", _text(f"{counts['skipped']} skipped", "status-metadata")])
    if board["goal"] != tasks[focus]["title"]:
        header.extend([" · ", _text(board["goal"], "status-metadata", limit=60)])
    result = [_line(header)]

    # Show one predecessor and two successors when possible. Keep list order
    # even when task IDs have been reordered.
    start = max(0, min(focus - 1, len(tasks) - _NEIGHBORS - 1))
    window = tasks[start:start + _NEIGHBORS + 1]
    if len(window) > 1:
        limit = 60 // (len(window) - 1)
        nearby = [_task(task, limit) for i, task in enumerate(window, start) if i != focus]
        if len(tasks) > len(window):
            nearby.append(_text(f"+{len(tasks) - len(window)} more", "status-metadata"))
        result.append(_line(nearby, " · "))
    return result


def _limits(account):
    windows = account.get("rate_limits") or []
    limits = next((w for w in windows if w.get("limit_id") == "codex"), None)
    if limits is None and len(windows) == 1:
        limits = windows[0]
    fields = {}
    for key in ("primary_limit", "secondary_limit"):
        window = (limits or {}).get(key) or {}
        minutes = window.get("window_minutes")
        used = window.get("used_percent")
        if minutes in (300, 10080) and used is not None:
            item, name = ("five-hour-limit", "5h") if minutes == 300 else ("weekly-limit", "Week")
            fields[item] = (f"{name} {max(0, 100 - used):.0f}% left", "status-limit")
    return fields


def _selected_items(state):
    return (state.get("config") or {}).get("statusline_items", _DEFAULT_ITEMS)


def wants_tasks(state: dict) -> bool:
    """Use the current CLI preset, independent of persisted task data."""
    return "task-progress" in _selected_items(state)


def _status_row(state, compact):
    """Recreate the requested built-in fields that Codex supplies to providers."""
    thread = state.get("thread") or {}
    account = state.get("account") or {}
    config = state.get("config") or {}
    app = state.get("app") or {}
    usage = thread.get("usage") or {}
    context = usage.get("context") or {}
    total = usage.get("total") or {}
    cost = usage.get("cost") or {}
    model = thread.get("model") or {}
    name = model.get("display_name") or model.get("id")
    level = model.get("reasoning_level")
    cwd = (thread.get("workspace") or {}).get("cwd", "")
    directory = ntpath.basename(cwd.rstrip("\\/")) or cwd
    fields = {
        "model": (name, "status-model"),
        "model-with-reasoning": (" ".join(filter(None, (name, level))), "status-model"),
        "reasoning": (level, "status-model"),
        "provider": (model.get("provider"), "status-model"),
        "current-dir": (directory, "status-path"),
        "thread-id": (thread.get("id"), "status-thread"),
        "thread-name": (thread.get("name"), "status-thread"),
        "thread-title": (thread.get("name"), "status-thread"),
        "run-state": (((thread.get("agent") or {}).get("state") or "").capitalize(), "status-state"),
        "workspace-headline": ((account.get("workspace") or {}).get("headline"), "status-thread"),
        "permissions": ((thread.get("permissions") or {}).get("display_name"), "status-mode"),
        "approval-mode": ((thread.get("approval") or {}).get("policy"), "status-mode"),
        "profile": (config.get("profile"), "status-metadata"),
        "codex-version": (app.get("cli_version"), "status-metadata"),
        "raw-output": ("Raw" if app.get("display_mode") == "raw" else None, "status-mode"),
        **_limits(account),
    }
    used = context.get("used_percentage")
    if used is not None:
        fields["context-used"] = (f"Context {used:.0f}%", "status-usage")
        fields["context-remaining"] = (f"Context {max(0, 100 - used):.0f}% left", "status-usage")
    for item, number, unit in (
        ("used-tokens", context.get("used_tokens"), "tokens"),
        ("context-window-size", context.get("context_window_size"), "window"),
        ("total-input-tokens", total.get("total_input_tokens"), "in"),
        ("total-output-tokens", total.get("output_tokens"), "out"),
        ("thread-credits", cost.get("total_credits"), "credits"),
    ):
        if number is not None:
            fields[item] = (f"{number:,} {unit}", "status-usage")
    if cost.get("total_cost_usd") is not None:
        fields["estimated-thread-cost"] = (f"${cost['total_cost_usd']:.2f}", "status-usage")

    items = []
    for key in dict.fromkeys(_selected_items(state)):
        if key in fields:
            value, color = fields[key]
            if value:
                if compact:
                    items.append(_text(value, color, limit=20))
                else:
                    items.append(_text(value, color, limit=40, maxLines=1))
    if items:
        if compact:
            return _line(items, " · ")
        return {"type": "row", "props": {"gap": 2, "rowGap": 0, "wrap": "wrap"}, "children": items}
    return None


def render(state: dict, board: dict | None) -> dict | None:
    """Reserve a row for Codex hints by limiting the active footer to three lines."""
    rows = _checklist(board) if wants_tasks(state) else []
    status = _status_row(state, compact=bool(rows))
    if not rows:
        return status
    if status:
        rows.append(status)
    return {"type": "col", "props": {"gap": 0}, "children": rows}
