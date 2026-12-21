import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install


class SetupTests(unittest.TestCase):
    def test_native_presets_differ_only_in_task_progress(self):
        items = ["model", "task-progress", "run-state", "thread-name"]
        changes = install.display_settings({"status_line": items, "presets": {"5": {"input": "/status"}}})
        self.assertNotIn("tui.status_line", changes)
        self.assertNotIn("tui.presets.5", changes)
        self.assertEqual(changes["tui.presets.1"]["input"],
                         "/statusline model task-progress run-state thread-name")
        self.assertEqual(changes["tui.presets.2"]["input"], "/statusline model run-state thread-name")
        self.assertEqual(install.display_settings({
            "status_line": items, "status_line_provider": install.PROVIDER,
            "presets": {k: changes[f"tui.presets.{k}"] for k in ("1", "2")},
        }), {})

    def test_missing_fields_and_conflicting_slots(self):
        self.assertIn("task-progress", install.display_settings({})["tui.status_line"])
        self.assertEqual(install.display_settings({"status_line": []})["tui.presets.2"]["input"],
                         "/statusline --clear")
        for key in ("1", "2"):
            with self.assertRaisesRegex(ValueError, "already in use"):
                install.display_settings({"presets": {key: {"input": "/review"}}})

    def test_existing_unrelated_commands_are_never_overwritten(self):
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "todo.cmd"
            with patch("shutil.which", return_value=os.path.join(td, "other.cmd")):
                with self.assertRaises(ValueError):
                    install.check_launcher(target)
            target.write_bytes(b"personal tool")
            with self.assertRaises(ValueError):
                install.check_launcher(target)
            self.assertEqual(target.read_bytes(), b"personal tool")

    def test_launcher_uses_only_fixed_quoted_paths(self):
        script = install.launcher_script(r"C:\Python 3\pythonw.exe", r"C:\Test %folder%\viewer.py")
        self.assertIn(r'"C:\Python 3\pythonw.exe"', script)
        self.assertIn(r'"C:\Test %%folder%%\viewer.py"', script)
        self.assertIn("if not defined CODEX_THREAD_ID", script)
        self.assertNotIn("%CODEX_THREAD_ID%", script)
        self.assertNotIn("%*", script)


if __name__ == "__main__":
    unittest.main()
