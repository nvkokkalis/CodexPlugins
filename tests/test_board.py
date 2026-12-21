import json
import os
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "codex-todo"))
import board


START = {"op": "start", "goal": "Check import", "tasks": ["Read", "Validate", "Save"]}


class BoardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "Todo # local"
        env = patch.dict(os.environ, CODEX_TODO_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def apply(self, *changes, **kwargs):
        return board.update("one", list(changes), **kwargs)

    def statuses(self):
        return {t["id"]: t["status"] for t in board.read("one")["tasks"]}

    def test_isolation_persistence_and_no_files_on_read(self):
        self.assertIsNone(board.read("one"))
        self.assertFalse(self.home.exists())
        first = self.apply(START, expected_revision=0, turn_id="t1")
        self.assertEqual(first["last_turn"], "t1")
        self.assertEqual(first["revision"], 1)
        self.assertIsNone(board.read("two"))
        second = board.update("two", [START, {"op": "pause"}])
        self.assertNotIn("visible", first)
        self.assertFalse(first["paused"])
        self.assertTrue(second["paused"])
        self.assertEqual(board.read("one"), first)
        self.assertIsNone(self.apply({"op": "clear"}))
        self.assertIsNone(board.read("one"))
        self.assertEqual(board.read("two"), second)

    def test_legacy_visibility_is_ignored_and_retired_on_next_edit(self):
        original = self.apply(START, {"op": "block", "id": 1, "note": "Waiting for CSV"},
                              {"op": "move", "id": 2}, {"op": "pause"})
        payload = dict(original, visible=False)
        revision = payload.pop("revision")
        legacy = json.dumps(payload)
        with closing(sqlite3.connect(self.home / "tasks.sqlite3")) as db:
            with db:
                db.execute("UPDATE boards SET payload = ? WHERE thread_id = 'one'", (legacy,))
            query = "SELECT payload FROM boards WHERE thread_id = 'one'"
            self.assertEqual(board.read("one"), original)
            self.assertEqual(db.execute(query).fetchone()[0], legacy)
            updated = self.apply({"op": "resume"}, expected_revision=revision)
            self.assertEqual(updated, dict(original, paused=False, revision=revision + 1))
            self.assertNotIn("visible", json.loads(db.execute(query).fetchone()[0]))

    def test_default_location_and_absolute_override_only(self):
        del os.environ["CODEX_TODO_HOME"]
        os.environ["LOCALAPPDATA"] = str(self.home)
        self.apply(START)
        self.assertTrue((self.home / "CodexTodo" / "tasks.sqlite3").is_file())
        os.environ["CODEX_TODO_HOME"] = "relative"
        with self.assertRaises(ValueError):
            board.read("one")

    def test_stable_ids_and_focus_across_moves(self):
        result = self.apply(START, {"op": "focus", "id": 2},
                            {"op": "add", "title": "   Probă 🧪   ", "before": 1},
                            {"op": "move", "id": 1}, {"op": "move", "id": 3, "before": 2},
                            {"op": "edit", "id": 2, "title": "Validate headers"})
        self.assertEqual([(t["id"], t["title"]) for t in result["tasks"]],
                         [(4, "Probă 🧪"), (3, "Save"), (2, "Validate headers"), (1, "Read")])
        self.assertEqual(self.statuses(), {4: "pending", 3: "pending", 2: "active", 1: "pending"})
        self.apply({"op": "done", "id": 2})
        self.assertEqual(self.statuses()[4], "active")

    def test_advancement_blocked_skipped_and_reopening(self):
        result = self.apply(START, {"op": "done", "id": 1},
                            {"op": "block", "id": 2, "note": "Waiting for CSV"})
        self.assertEqual(result["tasks"][1]["note"], "Waiting for CSV")
        self.assertEqual(self.statuses(), {1: "done", 2: "blocked", 3: "active"})
        self.apply({"op": "reopen", "id": 1})
        self.assertEqual(self.statuses(), {1: "pending", 2: "blocked", 3: "active"})
        self.apply({"op": "skip", "id": 3}, {"op": "done", "id": 1})
        self.assertEqual(self.statuses(), {1: "done", 2: "blocked", 3: "skipped"})
        with self.assertRaises(ValueError):
            self.apply(START)
        result = self.apply({"op": "focus", "id": 2})
        self.assertEqual(result["tasks"][1]["note"], "")
        self.apply({"op": "done", "id": 2})
        with self.assertRaises(ValueError):
            self.apply({"op": "focus", "id": 2})
        self.apply({"op": "reopen", "id": 3})
        self.assertEqual(self.statuses()[3], "active")
        self.apply({"op": "skip", "id": 3}, START)
        self.assertEqual(self.statuses(), {1: "active", 2: "pending", 3: "pending"})

    def test_replacement_and_stale_edits_after_clear(self):
        old = self.apply(START)
        with self.assertRaises(ValueError):
            self.apply(START)
        new = self.apply(dict(START, goal="Different task", replace=True))
        self.assertEqual(new["goal"], "Different task")
        self.apply({"op": "clear"})
        self.apply(START, expected_revision=0)
        for revision in (old["revision"], new["revision"], 0):
            with self.assertRaises(ValueError):
                self.apply({"op": "done", "id": 1}, expected_revision=revision)
        self.assertEqual(self.statuses()[1], "active")

    def test_paused_tracking_suppresses_review_until_work_continues(self):
        original = self.apply(START, turn_id="t1")
        paused = self.apply({"op": "pause"}, turn_id="t3")
        self.assertTrue(paused["paused"])
        self.assertEqual(paused["last_turn"], "")
        self.assertEqual(self.apply({"op": "touch"}, turn_id="t4")["last_turn"], "")
        resumed = self.apply({"op": "resume"}, turn_id="t5")
        self.assertFalse(resumed["paused"])
        self.assertEqual(resumed["last_turn"], "")
        touched = self.apply({"op": "touch"}, turn_id="t6")
        self.assertEqual(touched["last_turn"], "t6")
        self.assertEqual(touched["tasks"], original["tasks"])
        self.assertEqual(self.apply({"op": "done", "id": 1})["last_turn"], "")

    def test_atomic_validation(self):
        for bad in (None, "", " ", " id", 7, "a\x00b", "x" * 257):
            with self.subTest(thread_id=bad), self.assertRaises(ValueError):
                board.update(bad, [START])
            with self.assertRaises(ValueError):
                board.read(bad)
        with self.assertRaises(ValueError):
            self.apply({"op": "add", "title": "Unscoped"})
        old = self.apply(START)
        for bad in (
            1, {}, {"op": "unknown"}, {"op": []}, {"op": "clear", "thread_id": "two"},
            {"op": "hide"}, {"op": "show"}, {"op": "touch", "visible": True},
            {"op": "done", "id": True}, {"op": "focus", "id": 0}, {"op": "skip", "id": 1.0},
            {"op": "move", "id": 2, "before": 99}, {"op": "add", "title": " "},
            {"op": "edit", "id": 2, "title": "A\nB"}, {"op": "add", "title": "x" * 241},
            {"op": "block", "id": 1, "note": "x" * 501},
            dict(START, replace=True, tasks=[]), dict(START, replace=True, tasks=["x"] * 201),
        ):
            with self.subTest(change=bad):
                with self.assertRaises(ValueError):
                    self.apply({"op": "done", "id": 1}, bad, turn_id="t1")
                self.assertEqual(board.read("one"), old)

    def test_concurrent_edits_no_lost_updates(self):
        self.apply(START)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda n: self.apply({"op": "add", "title": str(n)}), range(8)))
        self.assertEqual({r["revision"] for r in results}, set(range(2, 10)))
        tasks = board.read("one")["tasks"]
        self.assertEqual([t["id"] for t in tasks], list(range(1, 12)))
        self.assertEqual({t["title"] for t in tasks[3:]}, {str(n) for n in range(8)})


if __name__ == "__main__":
    unittest.main()
