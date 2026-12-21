import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "codex-todo"))
from footer import render


def board(*statuses):
    return {
        "visible": True,
        "paused": False,
        "goal": "Refactor database",
        "tasks": [
            {"id": i, "title": f"Step {i}", "status": status, "note": ""}
            for i, status in enumerate(statuses, 1)
        ],
    }


def lines(node):
    return [child["children"][0] for child in node["children"]]


class FooterTests(unittest.TestCase):
    def test_from_first_to_last_focus_with_hidden_counts(self):
        state = board("active", *(["pending"] * 8))
        for i in range(9):
            with self.subTest(focus=i + 1):
                state["tasks"][i]["status"] = "active"
                tree = render({}, state)
                self.assertEqual(tree["type"], "col")
                header, *rows = lines(tree)
                self.assertEqual(len(rows), 4)
                self.assertIn(f"{i}/9", header)
                self.assertIn("Refactor database", header)
                self.assertIn(f"▶ #{i + 1} Step {i + 1}", rows)
                if i == 4:
                    self.assertIn("↑3", header)
                    self.assertIn("↓2", header)
                state["tasks"][i]["status"] = "done"

    def test_reordered_tasks_keep_ids_and_styles(self):
        state = board("active", "done", "blocked", "skipped")
        state["tasks"].reverse()
        state["tasks"][1]["note"] = "Waiting for sample data"
        tree = render({}, state)
        header, *rows = lines(tree)
        self.assertIn("1/3", header)
        self.assertIn("1 skipped", header)
        self.assertEqual(rows, ["− #4 Step 4", "! #3 Step 3 — Waiting for sample data",
                                "✓ #2 Step 2", "▶ #1 Step 1"])
        props = [child["props"] for child in tree["children"][1:]]
        self.assertTrue(props[0]["italic"])
        self.assertEqual(props[1]["color"], "yellow")
        self.assertEqual(props[2]["color"], "green")
        self.assertEqual(props[3]["weight"], "bold")

    def test_blocked_or_paused_remains_visible(self):
        state = board("done", "blocked")
        self.assertIn("! #2 Step 2", lines(render({}, state)))
        state["paused"] = True
        self.assertIn("Paused", lines(render({}, state))[0])

    def test_no_checklist_preserves_configured_status(self):
        state = {"thread": {"model": {"display_name": "GPT-6"}}}
        for data in (None, board(), board("done", "skipped"), board("pending") | {"visible": False}):
            tree = render(state, data)
            self.assertEqual(tree["type"], "row")
            self.assertEqual(lines(tree), ["GPT-6"])
        state["config"] = {"statusline_items": []}
        self.assertIsNone(render(state, None))
        self.assertEqual(len(render(state, board("active"))["children"]), 2)

    def test_status_fields_follow_snapshot_and_user_order(self):
        snapshot = {
            "config": {"statusline_items": [
                "model-with-reasoning", "current-dir", "thread-name", "five-hour-limit",
                "weekly-limit", "used-tokens", "context-used", "run-state", "task-progress",
            ]},
            "thread": {
                "name": "Testing",
                "workspace": {"cwd": r"C:\My Projects\Example"},
                "model": {"display_name": "GPT-6", "reasoning_level": "high"},
                "agent": {"state": "working"},
                "usage": {"context": {"used_tokens": 18760, "used_percentage": 20}},
            },
            "account": {"rate_limits": [{
                "limit_id": "codex",
                "primary_limit": {"window_minutes": 300, "used_percent": 7},
                "secondary_limit": {"window_minutes": 10080, "used_percent": 102},
            }]},
        }
        row = render(snapshot, board("active"))["children"][-1]
        self.assertEqual(lines(row), [
            "GPT-6 high", "Example", "Testing", "5h 93% left", "Week 0% left",
            "18,760 tokens", "Context 20%", "Working",
        ])
        self.assertEqual(row["props"]["wrap"], "wrap")
        self.assertEqual(row["props"]["rowGap"], 0)
        snapshot.pop("account")
        snapshot["thread"].pop("usage")
        snapshot["thread"]["name"] = None
        self.assertEqual(lines(render(snapshot, None)), ["GPT-6 high", "Example", "Working"])

    def test_long_titles_single_line_and_within_protocol_budget(self):
        data = board("active", "pending", "pending", "pending")
        data["goal"] = "\x1b[31m\n\u202e " + "🔥" * 10000
        for task in data["tasks"]:
            task["title"] = data["goal"]
        tree = render({}, data)
        self.assertLess(len(json.dumps(tree)), 65536)
        text = "".join(lines(tree))
        self.assertLess(len(text.encode("utf-8")), 16384)
        for bad in ("\x1b", "\n", "\u202e"):
            self.assertNotIn(bad, text)
        for child in tree["children"]:
            self.assertEqual(child["props"]["maxLines"], 1)
