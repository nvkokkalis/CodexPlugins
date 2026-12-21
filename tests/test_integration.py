"""Exercise the same stdio boundaries used by the Codex plugin host."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "codex-todo"
sys.path.insert(0, str(PLUGIN))
import board
import lifecycle
import server


START = {"op": "start", "goal": "Check imports", "tasks": ["Read fișier", "Fix", "Test"]}


def footer_text(reply):
    """Read the displayed text without relying on inline styles or node positions."""
    def flatten(node):
        if isinstance(node, str):
            return node
        return "".join(flatten(child) for child in (node or {}).get("children", []))

    return flatten(json.loads(reply["contents"][0]["text"]))


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name) / "task data"
        self.cwd = Path(temp.name) / "clean project"
        self.cwd.mkdir()
        override = patch.dict(os.environ, CODEX_TODO_HOME=str(self.data))
        override.start()
        self.addCleanup(override.stop)

    def run_script(self, filename, stdin):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(PLUGIN / filename)],
            cwd=self.cwd, input=stdin, encoding="utf-8", capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(list(self.cwd.iterdir()), [])
        return result.stdout

    def session(self, *messages):
        lines = [json.dumps({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                             "params": {"protocolVersion": "2025-06-18"}}),
                 '{"jsonrpc":"2.0","method":"notifications/initialized"}']
        for i, (method, params) in enumerate(messages, 1):
            lines.append(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}))
        output = self.run_script("server.py", "\n".join(lines) + "\n")
        replies = [json.loads(line) for line in output.splitlines()]
        self.assertEqual([r["id"] for r in replies], list(range(len(messages) + 1)))
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        return [r["result"] for r in replies[1:]]

    def write(self, *changes, thread="A", turn="turn1", **options):
        return ("tools/call", {
            "name": "todo_update", "arguments": {"changes": list(changes), **options},
            "_meta": {"threadId": thread, "x-codex-turn-metadata": {"turn_id": turn}},
        })

    def footer(self, thread, items=("task-progress",)):
        state = {"thread": {"id": thread, "model": {"display_name": "TestModel"}},
                 "config": {"statusline_items": list(items)}}
        return ("resources/read", {
            "uri": server.URI, "_meta": {server.STATUS_KEY: state},
        })

    def event(self, name, **details):
        return {"hook_event_name": name, "session_id": "A", "turn_id": "turn1", **details}

    def hook(self, name, **details):
        return lifecycle.handle(self.event(name, **details))

    def test_server_reports_the_installed_plugin_version(self):
        manifest = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        info = server.respond("initialize", {})["serverInfo"]
        self.assertEqual(info["version"], manifest["version"])

    def test_idle_prompt_and_recovery_after_restart(self):
        ctx = self.hook("UserPromptSubmit", prompt="Hello")["hookSpecificOutput"]
        self.assertIn("track-work", ctx["additionalContext"])
        self.assertFalse(self.data.exists())
        self.session(self.write(START, {"op": "block", "id": 1, "note": "Waiting on CSV"}))
        read, = self.session(("tools/call", {"name": "todo_read", "_meta": {"threadId": "A"}}))
        tasks = read["structuredContent"]["checklist"]["tasks"]
        self.assertEqual([t["status"] for t in tasks], ["blocked", "active", "pending"])
        for source in ("compact", "resume"):
            event = self.event("SessionStart", source=source)
            output = json.loads(self.run_script("lifecycle.py", json.dumps(event)))
            context = output["hookSpecificOutput"]["additionalContext"]
            for value in ("Check imports", "Fix", "Waiting on CSV", "fișier"):
                self.assertIn(value, context)
        self.assertEqual(self.hook("SessionStart", source="fork"), {})
        self.assertEqual(self.hook("SessionStart", source="resume", session_id="B"), {})
        self.assertNotIn("Check imports", str(self.hook("UserPromptSubmit", session_id="B")))

    def test_switching_threads_does_not_redirect_background_updates(self):
        _, _, before, _, after, other, _, completed = self.session(
            self.write(START),
            self.write(dict(START, tasks=["Inspect hardware"]), thread="B"),
            self.footer("B"), self.write({"op": "done", "id": 1}), self.footer("A"),
            self.footer("B"),
            self.write({"op": "done", "id": 2}, {"op": "skip", "id": 3}),
            self.footer("A"),
        )
        self.assertIn("Inspect hardware", footer_text(before))
        self.assertEqual(before, other)
        self.assertIn("1/3", footer_text(after))
        self.assertIn("▶ #2 Fix", footer_text(after))
        self.assertIsNone(json.loads(completed["contents"][0]["text"]))
        self.assertEqual(self.hook("Stop"), {})

    def test_native_visibility_preserves_tracking_and_review(self):
        self.session(self.write(START))
        original = board.read("A")
        show = self.footer("A", ["model", "task-progress"])
        hide = self.footer("A", ["model"])
        visible, hidden, restored = self.session(show, hide, show)
        self.assertIn("Read fișier", footer_text(visible))
        self.assertEqual(footer_text(hidden), "TestModel")
        self.assertEqual(visible, restored)
        self.assertEqual(board.read("A"), original)
        _, _, hidden, latest = self.session(
            hide, self.write({"op": "done", "id": 1}, expected_revision=original["revision"]),
            hide, show,
        )
        self.assertEqual(footer_text(hidden), "TestModel")
        self.assertIn("1/3", footer_text(latest))
        self.assertEqual(self.hook("Stop")["decision"], "block")

    def test_visibility_is_not_a_tool_operation(self):
        inventory, initial, hide, show = self.session(
            ("tools/list", {}), self.write(START), self.write({"op": "hide"}), self.write({"op": "show"}),
        )
        update = next(t for t in inventory["tools"] if t["name"] == "todo_update")
        change = update["inputSchema"]["properties"]["changes"]["items"]
        self.assertFalse({"hide", "show"}.intersection(change["properties"]["op"]["enum"]))
        self.assertNotIn("visible", initial["structuredContent"]["checklist"])
        self.assertTrue(hide["isError"])
        self.assertTrue(show["isError"])
        self.assertEqual(board.read("A")["revision"], 1)

    def test_once_only_review_and_side_requests(self):
        self.session(self.write(START))
        result = json.loads(self.run_script("lifecycle.py", json.dumps(self.event("Stop"))))
        self.assertEqual(result["decision"], "block")
        for case in ({"turn_id": "another"}, {"agent_id": "child"}, {"stop_hook_active": True},
                     {"permission_mode": "plan"}, {"turn_id": ""}, {"session_id": "B"}):
            self.assertEqual(self.hook("Stop", **case), {})
        self.assertEqual(self.hook("Interrupt"), {})
        self.session(self.write({"op": "move", "id": 3, "before": 2}, review=False))
        self.assertEqual(self.hook("Stop"), {})
        self.session(self.write({"op": "touch"}))
        self.assertEqual(self.hook("Stop")["decision"], "block")
        self.session(self.write({"op": "touch"}, review=False))
        self.assertEqual(self.hook("Stop"), {})
        self.session(self.write({"op": "pause"}))
        self.assertIn("paused", str(self.hook("UserPromptSubmit")))
        self.assertEqual(self.hook("Stop"), {})
        self.session(self.write({"op": "resume"}))
        self.assertEqual(self.hook("Stop"), {})
        self.session(self.write(*[{"op": "block", "id": n} for n in (1, 2, 3)]))
        self.assertEqual(self.hook("Stop"), {})

    def test_unknown_thread_or_bad_call_never_guesses_a_checklist(self):
        no_thread = self.write(START)
        no_thread[1]["_meta"] = {"sessionId": "A"}
        invalid = self.write({"op": "clear"}, thread_id="A")
        no_turn = self.write(START)
        no_turn[1]["_meta"] = {"threadId": "A"}
        a, b, good, stale = self.session(no_thread, invalid, no_turn,
                                         self.write({"op": "clear"}, expected_revision=0))
        for reply in (a, b, stale):
            self.assertTrue(reply["isError"])
        self.assertFalse(good["isError"])
        self.assertEqual(self.hook("Stop"), {})
        self.assertEqual(board.read("A")["revision"], 1)

    def test_protocol_recovers_and_hooks_fail_open(self):
        output = self.run_script("server.py", 'malformed\n{"jsonrpc":"2.0","method":"ping","id":9}\n')
        one, two = map(json.loads, output.splitlines())
        self.assertEqual(one["error"]["code"], -32700)
        self.assertEqual(two["result"], {})
        self.assertEqual(json.loads(self.run_script("lifecycle.py", "bad")), {})
        self.data.mkdir()
        (self.data / "tasks.sqlite3").write_bytes(b"invalid database")
        self.assertEqual(json.loads(self.run_script("lifecycle.py", json.dumps(self.event("Stop")))), {})
        error, fallback, hidden = self.session(
            self.write(START), self.footer("A"), self.footer("A", ["model"]),
        )
        self.assertTrue(error["isError"])
        self.assertIn("unavailable", footer_text(fallback))
        self.assertEqual(footer_text(hidden), "TestModel")


if __name__ == "__main__":
    unittest.main()
