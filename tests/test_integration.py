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

    def footer(self, thread):
        return ("resources/read", {
            "uri": server.URI, "_meta": {server.STATUS_KEY: {"thread": {"id": thread}}},
        })

    def event(self, name, **details):
        return {"hook_event_name": name, "session_id": "A", "turn_id": "turn1", **details}

    def hook(self, name, **details):
        return lifecycle.handle(self.event(name, **details))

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
        _, _, before, _, after, other, _, hidden, _, completed = self.session(
            self.write(START),
            self.write(dict(START, goal="Different goal"), thread="B"),
            self.footer("B"), self.write({"op": "done", "id": 1}), self.footer("A"),
            self.footer("B"), self.write({"op": "hide"}), self.footer("A"),
            self.write({"op": "show"}, {"op": "done", "id": 2}, {"op": "skip", "id": 3}),
            self.footer("A"),
        )
        self.assertIn("Different goal", before["contents"][0]["text"])
        self.assertEqual(before, other)
        self.assertIn("1/3", after["contents"][0]["text"])
        self.assertIn("▶ #2", after["contents"][0]["text"])
        self.assertEqual(hidden, completed)
        self.assertIsNone(json.loads(completed["contents"][0]["text"]))
        self.assertEqual(self.hook("Stop"), {})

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
        self.session(self.write({"op": "touch"}, {"op": "hide"}))
        self.assertEqual(self.hook("Stop")["decision"], "block")
        self.session(self.write({"op": "show"}, review=False))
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
        error, fallback = self.session(self.write(START), self.footer("A"))
        self.assertTrue(error["isError"])
        self.assertIn("unavailable", fallback["contents"][0]["text"])


if __name__ == "__main__":
    unittest.main()
