"""Viewer behavior without needing a display or touching a live checklist."""

import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "codex-todo"))
import viewer_ui


def snapshot(*statuses, paused=False):
    return {
        "goal": "Review import",
        "tasks": [{"id": i, "title": f"Task {i}", "status": s, "note": ""}
                  for i, s in enumerate(statuses, 1)],
        "paused": paused,
    }


class ViewerTests(unittest.TestCase):
    def test_completion_and_blocker_counts(self):
        counts, label, ratio = viewer_ui.progress(
            snapshot("done", "done", "active", "pending", "blocked", "skipped")
        )
        self.assertEqual(counts, {"done": 2, "active": 1, "pending": 1, "blocked": 1, "skipped": 1})
        self.assertEqual(label, "2 of 5 completed")
        self.assertEqual(ratio, .4)
        self.assertIn("Paused", viewer_ui.progress(snapshot("active", paused=True))[1])
        self.assertIn("Blocked", viewer_ui.progress(snapshot("done", "blocked"))[1])
        self.assertEqual(viewer_ui.progress(snapshot("done", "skipped"))[2], 1)
        self.assertEqual(viewer_ui.progress(snapshot("skipped"))[1:], ("All tasks skipped", 0))

    def test_goal_fits_a_resized_header(self):
        def measure(text):
            return sum(2 if ch.isupper() else 1 for ch in text)

        self.assertEqual(viewer_ui._fit("Valid", 6, measure), "Valid")
        self.assertEqual(viewer_ui._fit("ABC def", 7, measure), "ABC…")
        self.assertEqual(viewer_ui._fit("W" * 240, 13, measure), "WWWWWW…")

    def test_follow_keeps_context_and_handles_tall_rows(self):
        self.assertEqual(viewer_ui._focus_offset(100, 400, 280, 410), 100)
        self.assertEqual(viewer_ui._focus_offset(0, 400, 810, 950), 710)
        self.assertEqual(viewer_ui._focus_offset(810, 400, 10, 100), 0)
        self.assertEqual(viewer_ui._focus_offset(0, 400, 850, 1500), 850)

    @patch("viewer_ui.board.read")
    def test_refresh_only_redraws_changes_and_recovers(self, read):
        view = Mock(thread_id="thread-A", snapshot=None, _failed=False)
        first = snapshot("active", "pending")
        second = snapshot("done", "active")
        read.side_effect = [first, first, second, sqlite3.OperationalError(), second, None]
        for expected, draws, failed in [
            (first, 1, False), (first, 1, False), (second, 2, False),
            (None, 3, True), (second, 4, False), (None, 5, False),
        ]:
            viewer_ui.TaskViewer.refresh(view)
            self.assertEqual(view.snapshot, expected)
            self.assertEqual(view._failed, failed)
            self.assertEqual(view._draw.call_count, draws)
        self.assertEqual([call.args for call in read.call_args_list], [("thread-A",)] * 6)


if __name__ == "__main__":
    unittest.main()
