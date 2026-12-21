"""Render a Codex statusline UI tree using only the displayed thread's snapshot."""

import ntpath
import re
from collections import Counter


_ROWS = 4
_STYLE = {
    "done": ("✓", "green"),
    "active": ("▶", "accent"),
    "pending": ("○", "status-metadata"),
    "blocked": ("!", "yellow"),
    "skipped": ("−", "status-metadata"),
}
_DEFAULT_ITEMS = ("model-with-reasoning", "current-dir", "context-used", "run-state")
_UNSAFE = re.compile(r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def _text(value, color, *, limit=160, **style):
    # Keep even very long Unicode input within Codex's aggregate leaf-text limit.
    value = " ".join(_UNSAFE.sub(" ", value).split())
    if len(value) > limit:
        value = value[:limit - 1].rstrip() + "…"
    return {
        "type": "text",
        "props": {"maxLines": 1, "color": color, **style},
        "children": [value],
    }


def _checklist(board):
    if not board or not board.get("visible", True):
        return []
    tasks = board.get("tasks", [])
    counts = Counter(task["status"] for task in tasks)
    total = len(tasks) - counts["skipped"]
    done = counts["done"]
    if done == total:
        return []

    # Keep a little prior context, then fill the viewport with upcoming tasks.
    anchor = next(key for key in ("active", "pending", "blocked") if counts[key])
    focus = next(i for i, t in enumerate(tasks) if t["status"] == anchor)
    start = max(0, min(focus - 1, len(tasks) - _ROWS))
    after = len(tasks) - start - _ROWS
    filled = done * 8 // total
    header = [f"{done}/{total}", "█" * filled + "░" * (8 - filled)]
    if board.get("paused"):
        header.insert(0, "Paused")
    if start:
        header.append(f"↑{start}")
    if after > 0:
        header.append(f"↓{after}")
    if counts["skipped"]:
        header.append(f"{counts['skipped']} skipped")
    header.append(board["goal"])
    result = [_text("  ".join(header), "status-progress", weight="bold")]
    for task in tasks[start:start + _ROWS]:
        status = task["status"]
        symbol, color = _STYLE[status]
        label = f"{symbol} #{task['id']}  {task['title']}"
        if status == "blocked" and task.get("note"):
            label += " — " + task["note"]
        result.append(_text(label, color, weight="bold" if status == "active" else "normal",
                            italic=status == "skipped"))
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


def _status_row(state):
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
    for key in dict.fromkeys(config.get("statusline_items", _DEFAULT_ITEMS)):
        if key in fields:
            value, color = fields[key]
            if value:
                items.append(_text(value, color, limit=40))
    if items:
        return {"type": "row", "props": {"gap": 2, "rowGap": 0, "wrap": "wrap"}, "children": items}
    return None


def render(state: dict, board: dict | None) -> dict | None:
    """Use one clamped line per task and let the client wrap the status fields."""
    rows = _checklist(board)
    status = _status_row(state)
    if not rows:
        return status
    if status:
        rows.append(status)
    return {"type": "col", "props": {"gap": 0}, "children": rows}
