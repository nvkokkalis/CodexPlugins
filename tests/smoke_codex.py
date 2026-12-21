"""Offline installation and discovery check. Run with python tests/smoke_codex.py."""

import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = "codex-todo@local-todos"


def isolated_environment(root):
    # Do not forward credentials, profile paths or the invoking Codex thread.
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC"}
    env = {key: value for key, value in os.environ.items() if key.upper() in keep}
    # Leave CODEX_TODO_HOME unset to exercise the installed plugin's default storage.
    for key in ("CODEX_HOME", "HOME", "APPDATA", "LOCALAPPDATA", "TMP"):
        directory = root / key
        directory.mkdir()
        env[key] = str(directory)
    env["USERPROFILE"] = env["HOME"]
    env["TEMP"] = env["TMPDIR"] = env["TMP"]
    env["HTTP_PROXY"] = env["HTTPS_PROXY"] = "http://127.0.0.1:9"
    return env


def read_responses(stream, replies):
    for line in stream:
        replies.put(line)
    replies.put(None)


def request(process, replies, number, method, params):
    message = {"method": method, "params": params, "id": number}
    process.stdin.write(json.dumps(message) + "\n")
    process.stdin.flush()
    while True:
        try:
            line = replies.get(timeout=20)
        except Empty as exc:
            raise TimeoutError(f"Codex did not answer {method}") from exc
        if line is None:
            raise RuntimeError(f"Codex closed stdout during {method}")
        reply = json.loads(line)
        if reply.get("id") != number:
            continue  # Unrelated app-server notifications
        if "error" in reply:
            raise RuntimeError(f"{method} failed: {reply['error']}")
        return reply["result"]


class CodexSmokeTest(unittest.TestCase):
    def test_installed_plugin(self):
        executable = shutil.which("codex.cmd" if os.name == "nt" else "codex")
        self.assertIsNotNone(executable, "Install the Codex CLI to run this smoke test")
        cli = [
            executable, "--disable", "remote_plugin", "--disable", "apps",
            "--disable", "daemon_auto_start", "-c", "check_for_update_on_startup=false",
            "-c", "analytics.enabled=false", "-c", "cli_auth_credentials_store=file",
        ]
        with tempfile.TemporaryDirectory(prefix="todo smoke ") as tmp:
            root = Path(tmp)
            env = isolated_environment(root)
            workspace = root / "unrelated project"
            workspace.mkdir()

            def install(cwd, *args):
                result = subprocess.check_output(
                    [*cli, "plugin", *args, "--json"], env=env, cwd=cwd, timeout=30
                )
                return json.loads(result)

            marketplace = install(ROOT, "marketplace", "add", ".")
            self.assertEqual(marketplace["marketplaceName"], "local-todos")
            plugin = install(workspace, "add", PLUGIN)
            self.assertEqual(plugin["pluginId"], PLUGIN)
            home = Path(env["CODEX_HOME"])
            installed = Path(plugin["installedPath"])
            self.assertTrue(installed.resolve().is_relative_to(home.resolve()))

            with subprocess.Popen(
                [*cli, "app-server", "--stdio"], cwd=workspace, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
            ) as process:
                replies = Queue()
                threading.Thread(
                    target=read_responses, args=(process.stdout, replies), daemon=True
                ).start()
                try:
                    init = request(process, replies, 1, "initialize", {
                        "clientInfo": {"name": "todo-smoke", "version": "1.0"},
                        "capabilities": {"experimentalApi": True},
                    })
                    self.assertTrue(home.samefile(init["codexHome"]))
                    process.stdin.write('{"method":"initialized"}\n')
                    uri = self.check_discovery(process, replies, installed)
                    thread_id = self.check_footer(process, replies, uri)
                finally:
                    process.stdin.close()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        raise
            self.assertEqual(process.returncode, 0)
            if os.name == "nt":
                self.assertTrue((root / "LOCALAPPDATA/CodexTodo/tasks.sqlite3").is_file())
            # Exercise the installed script after the server exits. Use the same
            # local profile, without trusting any hooks in the user's configuration.
            for source in ("resume", "compact"):
                event = {"session_id": thread_id, "hook_event_name": "SessionStart", "source": source}
                output = subprocess.check_output(
                    [sys.executable, "-B", "-X", "utf8", str(installed / "lifecycle.py")],
                    input=json.dumps(event), encoding="utf-8", cwd=workspace, env=env, timeout=5,
                )
                context = json.loads(output)["hookSpecificOutput"]["additionalContext"]
                self.assertIn("Smoke test", context)
                self.assertIn("Inspect", context)
            self.assertFalse(any(workspace.rglob("tasks.sqlite3")))

    def check_discovery(self, process, replies, installed):
        skills = request(process, replies, 2, "skills/list", {})["data"][0]
        self.assertFalse(skills["errors"])
        self.assertIn("track-work", {
            s["name"].split(":")[-1] for s in skills["skills"]
            if s["pluginId"] == PLUGIN and s["enabled"]
        })
        hooks = request(process, replies, 3, "hooks/list", {})["data"][0]
        self.assertFalse(hooks["errors"])
        enabled = [h for h in hooks["hooks"] if h["pluginId"] == PLUGIN and h["enabled"]]
        self.assertEqual(
            {h["eventName"] for h in enabled}, {"userPromptSubmit", "sessionStart", "stop"}
        )
        self.assertTrue((installed / "lifecycle.py").is_file())
        for hook in enabled:
            self.assertIn(str(installed), hook["command"])

        servers = request(process, replies, 4, "mcpServerStatus/list", {"serverName": "todo"})
        self.assertEqual(len(servers["data"]), 1)
        server = servers["data"][0]
        self.assertEqual(server["pluginId"], PLUGIN)
        self.assertIsNone(server["toolsError"])
        tools = server["tools"]
        self.assertTrue({"todo_read", "todo_update", "todo_footer"} <= tools.keys(), tools.keys())
        entry, = tools["todo_footer"]["_meta"]["openai/ui"]["entrypoints"]
        self.assertEqual(entry["type"], "statusline")
        return entry["resourceUri"]

    def check_footer(self, process, replies, uri):
        # A local thread provides the real MCP routing metadata. No model turn is started.
        started = request(process, replies, 5, "thread/start", {
            "ephemeral": True, "sandbox": "read-only",
        })
        thread_id = started["thread"]["id"]
        update = request(process, replies, 6, "mcpServer/tool/call", {
            "threadId": thread_id, "server": "todo", "tool": "todo_update",
            "arguments": {"changes": [
                {"op": "start", "goal": "Smoke test", "tasks": ["Install", "Inspect"]},
                {"op": "done", "id": 1},
            ]},
        })
        self.assertFalse(update.get("isError"), update)

        def footer(number, displayed_id):
            state = {"thread": {"id": displayed_id, "model": {"display_name": "SmokeModel"}}}
            result = request(process, replies, number, "mcpServer/resource/read", {
                "server": "todo", "uri": uri,
                "_meta": {"com.openai/codex-statusline-state": state},
            })
            content, = result["contents"]
            self.assertEqual(content["mimeType"], "application/json")
            self.assertEqual(content["uri"], uri)
            return json.loads(content["text"])

        tree = footer(7, thread_id)
        self.assertEqual(tree["type"], "col")
        self.assertIn("1/2", tree["children"][0]["children"][0])
        self.assertIn("Inspect", tree["children"][2]["children"][0])
        row = footer(8, "00000000-0000-4000-8000-000000000001")
        self.assertEqual(row["type"], "row")
        self.assertEqual(row["children"][0]["children"], ["SmokeModel"])
        return thread_id


if __name__ == "__main__":
    unittest.main()
