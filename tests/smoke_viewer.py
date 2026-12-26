"""Opt-in Windows desktop tests. Sample windows close automatically."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from smoke_codex import PLUGIN, ROOT, isolated_environment, plugin_cli, setup_installed

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "plugins" / "codex-todo"))
import board
import setup_windows
from viewer_ui import TaskViewer


def wait_for(predicate, seconds=6):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"Timed out waiting for {predicate}")


@unittest.skipUnless(os.name == "nt", "Windows viewer")
class DesktopSmoke(unittest.TestCase):
    def test_scrolling_and_live_updates(self):
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, CODEX_TODO_HOME=td):
            root = tk.Tk()
            root.attributes("-alpha", 0)
            errors = []
            root.report_callback_exception = lambda *exc: errors.append(exc)
            try:
                view = TaskViewer(root, "sample")
                root.update()
                self.assertIsNone(view.snapshot)
                self.assertFalse(list(Path(td).iterdir()))
                tasks = [f"Step {i} — fișier" for i in range(1, 201)]
                tasks[1] = "Check wrapping " * 15
                first = board.update("sample", [
                    {"op": "start", "goal": "Check imports", "tasks": tasks},
                    {"op": "block", "id": 1, "note": "Waiting for a sample"},
                    {"op": "focus", "id": 181},
                ])
                root.after(1600, root.quit)
                root.mainloop()
                self.assertEqual(view.snapshot, first)
                self.assertEqual(len(view.canvas.find_withtag("task-title")), 200)
                self.assertEqual(len(view.canvas.find_withtag("task-note")), 1)
                self.assertGreater(view.canvas.yview()[0], 0.5)
                view.canvas.focus_force()
                root.update()
                view.canvas.event_generate("<Home>")
                root.update()
                self.assertEqual(view.canvas.yview()[0], 0)
                board.update("sample", [{"op": "done", "id": 181}, {"op": "focus", "id": 190}])
                view.refresh()
                self.assertEqual(view.canvas.yview()[0], 0)
                view.canvas.event_generate("<f>")
                self.assertGreater(view.canvas.yview()[0], 0.5)
                view.canvas.event_generate("<End>")
                self.assertEqual(view.canvas.yview()[1], 1)
                final = board.update("sample", [{"op": "done", "id": i} for i in range(1, 201)])
                view.refresh()
                self.assertEqual(view.snapshot, final)
                self.assertEqual(board.read("sample"), final)
                board.update("sample", [{"op": "clear"}])
                view.refresh()
                self.assertFalse(view.canvas.find_withtag("task-title"))
                self.assertFalse(errors)
                view.canvas.event_generate("<Escape>")
                self.assertFalse(root.children)
            finally:
                if root.children:
                    root.destroy()

    def test_installed_shell_command(self):
        ui = ctypes.WinDLL("user32")
        ui.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        ui.FindWindowW.restype = wintypes.HWND
        ui.IsIconic.argtypes = [wintypes.HWND]
        ui.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        ui.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

        with tempfile.TemporaryDirectory(prefix="todo desktop ") as td:
            root = Path(td)
            env = isolated_environment(root)
            workspace = root / "other project"
            workspace.mkdir()
            plugin_cli(workspace, env, "marketplace", "add", str(ROOT))
            added = plugin_cli(workspace, env, "add", PLUGIN)
            setup_installed(workspace, env, Path(added["installedPath"]))
            launcher = root / "HOME/.local/bin/todo.cmd"
            self.assertTrue(launcher.samefile(shutil.which("todo", path=env["PATH"])))
            with setup_windows.app_server(setup_windows.codex_cli(), workspace, env) as (request, home):
                self.assertTrue(home.samefile(env["CODEX_HOME"]))
                ids = [request("thread/start", {"ephemeral": True})["thread"]["id"] for _ in range(2)]

                def find(thread):
                    return ui.FindWindowW("TkTopLevel", f"Codex Todo · {thread[-8:]}")

                def launch(thread):
                    request("thread/shellCommand", {"threadId": thread, "command": "todo"})
                    return wait_for(lambda: find(thread))

                self.assertFalse(any(find(i) for i in ids))
                try:
                    first = launch(ids[0])
                    second = launch(ids[1])
                    self.assertNotEqual(first, second)
                    ui.ShowWindow(first, 6)  # SW_MINIMIZE
                    wait_for(lambda: ui.IsIconic(first))
                    launch(ids[0])
                    wait_for(lambda: not ui.IsIconic(first))
                    self.assertEqual(find(ids[0]), first)
                    self.assertEqual(find(ids[1]), second)
                finally:
                    for thread in ids:
                        if hwnd := find(thread):
                            ui.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE, test window only
                    wait_for(lambda: not any(find(i) for i in ids))
            self.assertFalse((root / "LOCALAPPDATA/CodexTodo/tasks.sqlite3").exists())


if __name__ == "__main__":
    unittest.main()
