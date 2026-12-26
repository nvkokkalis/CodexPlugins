"""Compare compact update text with the full snapshot returned by v0.2."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "codex-todo"))
import lifecycle
import server


SIZES = (5, 20, 100, 200)


def measure(size):
    """Count JSON characters for creation and one completion per task."""
    meta = {"threadId": "benchmark", "turnId": "sample"}

    def call(name, **args):
        response = server.call_tool({"name": name, "_meta": meta, "arguments": args})
        if response["isError"]:
            raise AssertionError(response["content"])
        text = response["content"][0]["text"]
        if json.loads(text) != response["structuredContent"]:
            raise AssertionError("Mismatched MCP representations")
        return len(text)

    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, CODEX_TODO_HOME=td):
        start = {"op": "start", "goal": "Refactor database module",
                 "tasks": [f"Check database query {i}" for i in range(1, size + 1)]}
        updates = [call("todo_update", changes=[start], expected_revision=0)]
        snapshots = [call("todo_read", mode="full")]
        read_size = call("todo_read")
        event = {"session_id": "benchmark", "hook_event_name": "UserPromptSubmit"}
        prompt = lifecycle.handle(event)["hookSpecificOutput"]["additionalContext"]
        for i in range(1, size + 1):
            updates.append(call("todo_update", changes=[{"op": "done", "id": i}], expected_revision=i))
            # The full view has the same fields and serialization as v0.2.
            snapshots.append(call("todo_read", mode="full"))
        return {
            "tasks": size, "old_first_done": snapshots[1], "first_done": updates[1],
            "max_update": max(updates), "old_total": sum(snapshots), "total": sum(updates),
            "summary": read_size, "active_prompt": len(prompt),
        }


class ContextTests(unittest.TestCase):
    def test_cost_of_routine_progress(self):
        measurements = [measure(size) for size in SIZES]
        for row in measurements:
            with self.subTest(tasks=row["tasks"]):
                self.assertLess(row["max_update"], 350)
                self.assertLess(row["total"], 350 * (row["tasks"] + 1))
                self.assertLess(row["total"], row["old_total"])
        for field in ("first_done", "max_update", "summary", "active_prompt"):
            values = [row[field] for row in measurements]
            self.assertLess(max(values) - min(values), 50, field)


if __name__ == "__main__":
    for size in SIZES:
        print(json.dumps(measure(size)))
