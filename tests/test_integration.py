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

    def read(self, **args):
        return ("tools/call", {"name": "todo_read", "arguments": args, "_meta": {"threadId": "A"}})

    def checklist(self, reply):
        self.assertFalse(reply["isError"], reply)
        payload = reply["structuredContent"]
        self.assertEqual(json.loads(reply["content"][0]["text"]), payload)
        self.assertNotIn("last_turn", reply["content"][0]["text"])
        return payload["checklist"]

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
        self.assertEqual(self.hook("UserPromptSubmit", prompt="Hello"), {})
        for source in ("startup", "compact", "resume"):
            ctx = self.hook("SessionStart", source=source)["hookSpecificOutput"]
            self.assertIn("track-work", ctx["additionalContext"])
            self.assertLess(len(ctx["additionalContext"]), 100)
        self.assertFalse(self.data.exists())
        self.session(self.write(START, {"op": "block", "id": 1, "note": "Waiting on CSV"}))
        prompt = self.hook("UserPromptSubmit")["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("Waiting on CSV", prompt)
        self.assertNotIn("Check imports", prompt)
        state = json.loads(prompt.splitlines()[-1])
        self.assertEqual((state["revision"], state["blocked"], state["total"]), (1, 1, 3))
        self.assertEqual(state["focus"], {"id": 2, "title": "Fix"})
        read, = self.session(self.read(mode="full"))
        tasks = read["structuredContent"]["checklist"]["tasks"]
        self.assertEqual([t["status"] for t in tasks], ["blocked", "active", "pending"])
        for source in ("compact", "resume"):
            event = self.event("SessionStart", source=source)
            output = json.loads(self.run_script("lifecycle.py", json.dumps(event)))
            context = output["hookSpecificOutput"]["additionalContext"]
            for value in ("Check imports", "Fix", "Waiting on CSV", "fișier"):
                self.assertIn(value, context)
        self.assertEqual(self.hook("SessionStart", source="fork"), {})
        self.assertNotIn("Check imports", str(self.hook("SessionStart", source="resume", session_id="B")))
        self.assertEqual(self.hook("UserPromptSubmit", session_id="B"), {})
        self.assertEqual(self.hook("UserPromptSubmit", agent_id="child"), {})
        self.assertEqual(self.hook("UserPromptSubmit", permission_mode="plan"), {})
        self.session(self.write({"op": "done", "id": 2}, {"op": "skip", "id": 3}))
        blocked = self.hook("UserPromptSubmit")["hookSpecificOutput"]["additionalContext"]
        self.assertIsNone(json.loads(blocked.splitlines()[-1])["focus"])
        self.assertEqual(self.hook("Stop"), {})
        self.session(self.write({"op": "done", "id": 1}))
        self.assertEqual(self.hook("UserPromptSubmit"), {})
        self.assertNotIn("Check imports", str(self.hook("SessionStart", source="resume")))

    def test_read_modes_and_bounded_changes(self):
        note = "Ș" * 500
        start = dict(START, tasks=[f"Step {n}" for n in range(1, 10)])
        replies = self.session(
            self.read(), self.read(mode="full"), self.write(start, expected_revision=0),
            self.write(*[{"op": "block", "id": n, "note": note} for n in range(1, 7)],
                       expected_revision=1),
            self.read(), self.read(mode="summary"), self.read(mode="full"),
            self.read(mode="invalid"), self.read(thread_id="B"),
        )
        empty, full_empty, initial, ack, brief, explicit, full = map(self.checklist, replies[:7])
        self.assertIsNone(empty)
        self.assertIsNone(full_empty)
        self.assertEqual(len(initial["changed"]), 5)
        self.assertEqual(initial["more_changed"], 4)
        self.assertEqual(ack["changed"], [{"id": n, "status": "blocked"} for n in range(1, 6)])
        self.assertEqual(ack["more_changed"], 2)
        self.assertEqual(ack["focus"], {"id": 7, "title": "Step 7"})
        self.assertNotIn("Ș", str(ack))
        self.assertNotIn("Step 9", str(ack))
        self.assertEqual(brief, explicit)
        self.assertNotIn("tasks", brief)
        self.assertEqual(brief["goal"], START["goal"])
        self.assertEqual(brief["blocked"], 6)
        self.assertEqual([b["id"] for b in brief["blockers"]], [1, 2, 3])
        self.assertEqual(brief["blockers"][0]["reason"], note[:140])
        self.assertEqual([t["title"] for t in full["tasks"]], start["tasks"])
        self.assertEqual(full["tasks"][5]["note"], note)
        self.assertTrue(all(r["isError"] for r in replies[7:]))

    def test_acknowledgements_follow_committed_state(self):
        replies = self.session(
            self.write(START), self.write({"op": "done", "id": 1, "note": "Private detail"}),
            self.write({"op": "edit", "id": 3, "title": "Last"},
                       {"op": "move", "id": 3, "before": 1}),
            self.write({"op": "focus", "id": 3}), self.write({"op": "touch"}),
            self.write({"op": "pause"}), self.read(), self.write({"op": "resume"}),
            self.write({"op": "skip", "id": 3}, {"op": "block", "id": 2}),
            self.read(), self.write({"op": "done", "id": 2}), self.read(),
            self.read(mode="full"), self.write({"op": "clear"}), self.read(),
        )
        (_, done, moved, focused, touched, paused, paused_read, resumed, blocked,
         blocked_read, completed, final, full, cleared, empty) = map(self.checklist, replies)
        self.assertEqual(done, {
            "revision": 2, "paused": False, "done": 1, "total": 3, "blocked": 0, "skipped": 0,
            "focus": {"id": 2, "title": "Fix"},
            "changed": [{"id": 1, "status": "done"}, {"id": 2, "status": "active"}],
        })
        self.assertEqual(moved["changed"], [{"id": 3, "status": "pending"}])
        self.assertEqual(focused["changed"], [{"id": 3, "status": "active"}, {"id": 2, "status": "pending"}])
        self.assertEqual(focused["focus"]["title"], "Last")
        for result in (touched, paused, resumed):
            self.assertEqual(result["changed"], [])
        self.assertTrue(paused["paused"] and paused_read["paused"])
        self.assertFalse(resumed["paused"])
        for result in (blocked, blocked_read, completed, final):
            self.assertIsNone(result["focus"])
            self.assertEqual((result["skipped"], result["total"]), (1, 2))
        self.assertEqual(blocked_read["blocked"], 1)
        self.assertEqual(final["done"], 2)
        self.assertEqual([t["id"] for t in full["tasks"]], [3, 1, 2])
        self.assertEqual(full["tasks"][1]["note"], "Private detail")
        self.assertIsNone(cleared)
        self.assertIsNone(empty)

    def test_moves_and_additions_only_report_net_changes(self):
        replies = self.session(
            self.write(START),
            self.write({"op": "move", "id": 3, "before": 1}),
            self.write({"op": "add", "title": "New", "before": 3}),
            self.write({"op": "move", "id": 3}, {"op": "move", "id": 3, "before": 1}),
            self.write({"op": "clear"}, START),
        )
        initial, moved, added, restored, replaced = map(self.checklist, replies)
        self.assertEqual(moved["changed"], [{"id": 3, "status": "pending"}])
        self.assertEqual(added["changed"], [{"id": 4, "status": "pending"}])
        self.assertEqual(restored["changed"], [])
        self.assertEqual(replaced["changed"], initial["changed"])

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
