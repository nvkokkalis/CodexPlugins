"""Codex Todo's dependency-free, newline-delimited stdio MCP server."""

import json
import sqlite3
import sys

import board
import footer
import summary


URI = "ui://codex-todo/footer"
STATUS_KEY = "com.openai/codex-statusline-state"
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
RESOURCE = {"uri": URI, "name": "Codex Todo", "mimeType": "application/json"}
EMPTY = {"type": "object", "properties": {}, "additionalProperties": False}
LABEL = {"type": "string", "minLength": 1, "maxLength": board.TITLE_LIMIT}
ID = {"type": "integer", "minimum": 1}
CHANGE = {
    "type": "object",
    "properties": {
        "op": {"type": "string", "enum": list(board.OPERATIONS)},
        "goal": LABEL,
        "tasks": {"type": "array", "items": LABEL, "minItems": 1, "maxItems": board.MAX_TASKS},
        "replace": {"type": "boolean", "description": "Only after the user authorizes replacing unfinished work."},
        "title": LABEL,
        "id": ID,
        "before": ID,
        "note": {"type": "string", "maxLength": board.NOTE_LIMIT},
    },
    "required": ["op"],
    "additionalProperties": False,
}
READ_ONLY = {"readOnlyHint": True, "openWorldHint": False}
TOOLS = [
    {
        "name": "todo_read",
        "title": "Read current checklist",
        "description": "Read goal, progress, focus, revision and up to three blockers. Use full for all ordered tasks and notes.",
        "inputSchema": {
            "type": "object",
            "properties": {"mode": {"type": "string", "enum": ["summary", "full"], "default": "summary"}},
            "additionalProperties": False,
        },
        "annotations": READ_ONLY,
    },
    {
        "name": "todo_update",
        "title": "Update current checklist",
        "description": (
            "Update this conversation's local checklist atomically. Start with goal and tasks (titles). "
            "Add takes title, edit takes id and title, move takes id. Add/move accept before (task id). "
            "Focus, done, block, skip, reopen take id and optional note. Mark done after verification. "
            "Touch marks continuation of existing work. Pause, resume, clear or touch take no fields. "
            "Only clear on explicit request. Returns progress, revision, automatic focus and up to five changed IDs/statuses."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "changes": {"type": "array", "items": CHANGE, "minItems": 1, "maxItems": board.MAX_CHANGES},
                "expected_revision": {"type": "integer", "minimum": 0, "description": "Use 0 for an empty thread."},
                "review": {"type": "boolean", "description": "Default true for active work. Use false for list management, waiting or stopping."},
            },
            "required": ["changes"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": False},
    },
    {
        "name": "todo_footer",
        "title": "Codex Todo",
        "description": "Display the live checklist in the Codex terminal footer. Select the provider in /statusline.",
        "inputSchema": EMPTY,
        "annotations": READ_ONLY,
        "_meta": {"openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}},
    },
]


def _object(value):
    if not isinstance(value, dict):
        raise ValueError("Expected an object")
    return value


def _turn_id(meta):
    turn = meta.get("x-codex-turn-metadata")
    if isinstance(turn, str):
        try:
            turn = json.loads(turn)
        except ValueError:
            turn = None
    return meta.get("turnId") or (turn.get("turn_id") if isinstance(turn, dict) else None) or ""


def _text(value, error=False):
    return {"content": [{"type": "text", "text": value}], "isError": error}


def call_tool(params):
    name = params.get("name")
    args = _object(params.get("arguments", {}))
    meta = _object(params.get("_meta", {}))
    # A shared server can receive writes from a background conversation. Never
    # use the currently displayed thread, the working directory or a tool argument.
    thread_id = meta.get("threadId")
    if name not in ("todo_update", "todo_read", "todo_footer"):
        raise ValueError("Unknown tool")
    try:
        if name == "todo_footer":
            if args:
                raise ValueError("This tool takes no arguments")
            return _text("Select Codex Todo in /statusline to see the current checklist.")
        if name == "todo_read":
            mode = args.get("mode", "summary")
            if args.keys() - {"mode"} or mode not in ("summary", "full"):
                raise ValueError("Expected only an optional mode of summary or full")
            current = board.read(thread_id)
            if current is not None:
                if mode == "full":
                    current.pop("last_turn", None)
                else:
                    current = summary.overview(current)
        else:
            if args.keys() - {"changes", "review", "expected_revision"}:
                raise ValueError("Unexpected update arguments")
            review = args.get("review", True)
            if type(review) is not bool:
                raise ValueError("review must be a boolean")
            current, changed = board.update_with_changes(
                thread_id, args.get("changes"),
                turn_id=_turn_id(meta) if review else "",
                expected_revision=args.get("expected_revision"),
            )
            if current is not None:
                current = summary.acknowledgement(current, changed)
        payload = {"checklist": current}
        result = _text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        result["structuredContent"] = payload
        return result
    except ValueError as exc:
        return _text(str(exc), error=True)
    except (OSError, sqlite3.Error) as exc:
        return _text(f"Local checklist storage is unavailable. {exc}", error=True)


def read_footer(params):
    if params.get("uri") != URI:
        raise ValueError("Unknown resource")
    state = _object(params.get("_meta", {})).get(STATUS_KEY, {})
    state = state if isinstance(state, dict) else {}
    try:
        thread_id = _object(state.get("thread", {})).get("id")
        current = board.read(thread_id) if thread_id and footer.wants_tasks(state) else None
        tree = footer.render(state, current)
    except (ValueError, KeyError, TypeError, AttributeError, OSError, sqlite3.Error):
        # A failed resources/read disables the provider until it is reselected.
        tree = {"type": "text", "children": ["Codex Todo unavailable"]}
    return {"contents": [{"uri": URI, "mimeType": "application/json", "text": json.dumps(tree, ensure_ascii=False)}]}


def respond(method, params):
    if method == "initialize":
        protocol = params.get("protocolVersion")
        return {
            "protocolVersion": protocol if protocol in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "codex-todo", "version": "0.3.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": TOOLS}
    if method == "tools/call":
        return call_tool(params)
    if method == "resources/list":
        return {"resources": [RESOURCE]}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        return read_footer(params)
    raise KeyError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                    or not isinstance(request.get("method"), str)):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(request["method"], _object(request.get("params", {})))
        except (json.JSONDecodeError, UnicodeDecodeError):
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Unknown method"}
        except (ValueError, TypeError) as exc:
            reply["error"] = {"code": -32602, "message": str(exc)}
        except Exception:
            reply["error"] = {"code": -32603, "message": "Internal checklist error"}
        print(json.dumps(reply, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
