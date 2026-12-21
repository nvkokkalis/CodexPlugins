import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "codex-todo"))
from footer import render


def board(*statuses):
    return {
        "paused": False,
        "goal": "Refactor database",
        "tasks": [
            {"id": i, "title": f"Step {i}", "status": status, "note": ""}
            for i, status in enumerate(statuses, 1)
        ],
    }


def text(node):
    if isinstance(node, str):
        return node
    return "".join(text(child) for child in node["children"])


def lines(node):
    return [text(child) for child in node["children"]]


def spans(line):
    return {text(child): child["props"] for child in line["children"] if isinstance(child, dict)}


class FooterTests(unittest.TestCase):
    def test_two_task_rows_from_first_to_last_focus(self):
        state = board("active", *(["pending"] * 8))
        for i in range(9):
            with self.subTest(focus=i + 1):
                state["tasks"][i]["status"] = "active"
                tree = render({}, state)
                self.assertEqual(tree["type"], "col")
                header, neighbors = lines(tree)
                self.assertIn(f"{i}/9", header)
                self.assertIn("Refactor database", header)
                self.assertIn(f"▶ #{i + 1} Step {i + 1}", header)
                self.assertNotIn(f"#{i + 1} ", neighbors)
                self.assertEqual(neighbors.count("#"), 3)
                self.assertIn("+5 more", neighbors)
                if i == 0:
                    self.assertIn("○ #2 Step 2 · ○ #3 Step 3 · ○ #4 Step 4", neighbors)
                if i == 4:
                    self.assertIn("✓ #4 Step 4 · ○ #6 Step 6 · ○ #7 Step 7", neighbors)
                if i == 8:
                    self.assertIn("✓ #6 Step 6 · ✓ #7 Step 7 · ✓ #8 Step 8", neighbors)
                state["tasks"][i]["status"] = "done"

    def test_thin_bar_is_contiguous_and_colored(self):
        current = board("done", "active", "pending", "skipped")
        header, _ = render({}, current)["children"]
        self.assertIn("1/3 ━━────── ▶ #2 Step 2", text(header))
        self.assertEqual(spans(header)["━━"]["color"], "green")
        self.assertEqual(spans(header)["──────"]["color"], "status-metadata")
        self.assertEqual(spans(header)["▶ #2 Step 2"]["weight"], "bold")
        only, = lines(render({}, board("active")))
        self.assertIn("0/1 ──────── ▶ #1 Step 1", only)

    def test_reordered_tasks_keep_ids_and_styles(self):
        state = board("active", "done", "blocked", "skipped")
        state["tasks"].reverse()
        state["tasks"][1]["note"] = "Waiting for sample data"
        tree = render({}, state)
        header, nearby = lines(tree)
        self.assertIn("1/3", header)
        self.assertIn("1 skipped", header)
        self.assertIn("▶ #1 Step 1", header)
        self.assertEqual(nearby, "− #4 Step 4 · ! #3 Step 3 — Waiti… · ✓ #2 Step 2")
        props = spans(tree["children"][1])
        self.assertTrue(props["− #4 Step 4"]["italic"])
        self.assertEqual(props["! #3 Step 3 — Waiti…"]["color"], "yellow")
        self.assertEqual(props["✓ #2 Step 2"]["color"], "green")

    def test_blocked_or_paused_remains_visible(self):
        state = board("done", "blocked")
        state["tasks"][1]["note"] = "Waiting for CSV"
        self.assertIn("! #2 Step 2 — Waiting for CSV", lines(render({}, state))[0])
        state["paused"] = True
        self.assertIn("Paused", lines(render({}, state))[0])

    def test_native_visibility_overrides_old_saved_flags(self):
        state = {"thread": {"model": {"display_name": "GPT-6"}}}
        data = board("active") | {"visible": False}
        self.assertEqual(render(state, data)["type"], "col")
        items = ["model", "task-progress"]
        state["config"] = {"statusline_items": items}
        self.assertEqual(render(state, data)["type"], "col")
        items.remove("task-progress")
        data["visible"] = True
        self.assertEqual(lines(render(state, data)), ["GPT-6"])
        items.clear()
        self.assertIsNone(render(state, data))
        items.append("task-progress")
        self.assertEqual(len(render(state, data)["children"]), 1)

    def test_no_checklist_preserves_configured_status(self):
        state = {"thread": {"model": {"display_name": "GPT-6"}}}
        for data in (None, board(), board("done", "skipped"), board("skipped"), board("done")):
            tree = render(state, data)
            self.assertEqual(tree["type"], "row")
            self.assertEqual(lines(tree), ["GPT-6"])
        state["config"] = {"statusline_items": []}
        self.assertIsNone(render(state, None))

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
        fields = [
            "GPT-6 high", "Example", "Testing", "5h 93% left", "Week 0% left",
            "18,760 tokens", "Context 20%", "Working",
        ]
        data = board("done", "active", "pending")
        tree = render(snapshot, data)
        self.assertEqual(len(tree["children"]), 3)
        self.assertEqual(lines(tree)[-1], " · ".join(fields))
        self.assertEqual(tree["props"]["gap"], 0)
        for line in tree["children"]:
            self.assertEqual(line["type"], "text")
            self.assertEqual(line["props"]["maxLines"], 1)
            # A maxLines limit on an inner text span starts a new block in Codex.
            for props in spans(line).values():
                self.assertNotIn("maxLines", props)
        snapshot["config"]["statusline_items"].remove("task-progress")
        row = render(snapshot, data)
        self.assertEqual(lines(row), fields)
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
        content = text(tree)
        self.assertLess(len(content.encode("utf-8")), 16384)
        self.assertIn("▶ #1", content)
        self.assertIn("…", content)
        for bad in ("\x1b", "\n", "\u202e"):
            self.assertNotIn(bad, content)
        for child in tree["children"]:
            self.assertEqual(child["props"]["maxLines"], 1)


if __name__ == "__main__":
    unittest.main()
