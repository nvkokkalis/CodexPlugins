"""Offline installation and discovery check. Run with python tests/smoke_codex.py."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from install import LEGACY_MARKETPLACE, LEGACY_PLUGIN, MARKETPLACE, PLUGIN, PLUGIN_NAME
from setup_windows import app_server, codex_cli, launcher_script


VERSION = "0.3.0"
STATUS_ITEMS = ["model", "current-dir", "run-state"]


def isolated_environment(root):
    # Do not forward credentials, profile paths or the invoking Codex thread.
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC"}
    env = {key.upper(): value for key, value in os.environ.items() if key.upper() in keep}
    # Leave CODEX_TODO_HOME unset to exercise the installed plugin's default storage.
    for key in ("CODEX_HOME", "HOME", "APPDATA", "LOCALAPPDATA", "TMP"):
        directory = root / key
        directory.mkdir()
        env[key] = str(directory)
    env["USERPROFILE"] = env["HOME"]
    env["TEMP"] = env["TMPDIR"] = env["TMP"]
    env["HTTP_PROXY"] = env["HTTPS_PROXY"] = "http://127.0.0.1:9"
    # Avoid discovering the actual user's launcher, including on repeated runs.
    real_bin = (Path.home() / ".local" / "bin").resolve()
    test_bin = Path(env["HOME"]) / ".local" / "bin"
    test_bin.mkdir(parents=True)
    paths = [entry for entry in env["PATH"].split(os.pathsep)
             if entry and Path(entry.strip('"')).resolve() != real_bin]
    env["PATH"] = os.pathsep.join([str(test_bin), *paths])
    return env


def install_plugin(workspace, env, checkout=ROOT):
    """Run the developer installer in a disposable profile."""
    subprocess.run([sys.executable, "-I", "-B", str(checkout / "install.py")],
                   env=env, cwd=workspace, timeout=90, check=True)
    return Path(env["CODEX_HOME"]) / "plugins" / "cache" / MARKETPLACE / PLUGIN_NAME / VERSION


def plugin_cli(workspace, env, *args):
    output = subprocess.check_output([*codex_cli(), "plugin", *args, "--json"],
                                     cwd=workspace, env=env, timeout=30)
    return json.loads(output)


def setup_installed(workspace, env, installed):
    subprocess.run(["python", "-I", "-B", str(installed / "setup_windows.py")],
                   cwd=workspace, env=env, timeout=90, check=True)


def display_text(tree):
    if isinstance(tree, str):
        return tree
    return "".join(display_text(child) for child in (tree or {}).get("children", []))


def clean_checkout(root):
    """Copy the documented installation inputs without local Git or profile data."""
    checkout = root / "CodexPlugins"
    checkout.mkdir()
    for path in ("install.py", "README.md", "LICENSE"):
        shutil.copyfile(ROOT / path, checkout / path)
    for path in (".agents/plugins", "plugins"):
        shutil.copytree(ROOT / path, checkout / path, ignore=shutil.ignore_patterns("__pycache__"))
    return checkout


def add_sample_plugin(checkout):
    """Put a second plugin before Todo in this disposable catalog only."""
    name = "sample-neighbor"
    directory = checkout / "plugins" / name
    (directory / ".codex-plugin").mkdir(parents=True)
    (directory / ".codex-plugin/plugin.json").write_text(json.dumps({
        "name": name, "version": "1.0.0", "description": "Smoke test neighbor",
        "skills": "./skills/",
    }), encoding="utf-8")
    skill = directory / "skills/sample/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: sample\ndescription: Smoke test fixture\n---\n\nExample.\n", encoding="utf-8")
    manifest = checkout / ".agents/plugins/marketplace.json"
    catalog = json.loads(manifest.read_text(encoding="utf-8"))
    catalog["plugins"].insert(0, {
        "name": name, "source": {"source": "local", "path": f"./plugins/{name}"},
        "policy": {"installation": "AVAILABLE", "authentication": "ON_INSTALL"},
        "category": "Productivity",
    })
    manifest.write_text(json.dumps(catalog), encoding="utf-8")
    return f"{name}@{MARKETPLACE}"


@unittest.skipUnless(os.name == "nt", "The Codex Todo viewer installer requires Windows")
class CodexSmokeTest(unittest.TestCase):
    def test_native_install_setup_update_and_remove_with_neighbor(self):
        with tempfile.TemporaryDirectory(prefix="shared catalog ") as tmp:
            root = Path(tmp)
            env = isolated_environment(root)
            checkout = clean_checkout(root)
            other = add_sample_plugin(checkout)
            workspace = root / "unrelated project"
            workspace.mkdir()

            def plugin(*args):
                return plugin_cli(workspace, env, *args)

            plugin("marketplace", "add", str(checkout))
            available = plugin("list", "--marketplace", MARKETPLACE, "--available")["available"]
            self.assertTrue({PLUGIN, other} <= {p["pluginId"] for p in available})
            neighbor = Path(plugin("add", other)["installedPath"])
            skill = neighbor / "skills/sample/SKILL.md"
            original = skill.read_bytes()

            def check_neighbor():
                listing = plugin("list", "--marketplace", MARKETPLACE)["installed"]
                self.assertIn(other, {p["pluginId"] for p in listing if p["enabled"]})
                self.assertEqual(skill.read_bytes(), original)
                return {p["pluginId"] for p in listing}

            # Native installation alone supplies tools, skill and hooks.
            installed = Path(plugin("add", PLUGIN)["installedPath"])
            self.assertIn(PLUGIN, check_neighbor())
            self.assertFalse((root / "HOME/.local/bin/todo.cmd").exists())
            with app_server(codex_cli(), workspace, env) as (request, _):
                self.check_discovery(request, installed)
                tui = request("config/read", {})["config"].get("tui") or {}
                self.assertFalse(tui.get("presets"))
                self.assertFalse(tui.get("status_line_provider"))

            # The cache must contain everything required for optional setup.
            self.assertTrue((installed / "docs/viewer.png").is_file())
            self.assertTrue((installed / "README.md").is_file())
            setup_installed(workspace, env, installed)
            self.check_installation(installed, env)
            self.assertEqual(install_plugin(workspace, env, checkout), installed)
            check_neighbor()

            # Simulate the contents of a refreshed snapshot in the temporary source.
            path = checkout / "plugins" / PLUGIN_NAME / ".codex-plugin/plugin.json"
            metadata = json.loads(path.read_text(encoding="utf-8"))
            metadata["version"] = "0.3.1"
            path.write_text(json.dumps(metadata), encoding="utf-8")
            updated = Path(plugin("add", PLUGIN)["installedPath"])
            self.assertNotEqual(updated, installed)
            setup_installed(workspace, env, updated)
            self.check_installation(updated, env, "0.3.1")
            self.assertIn(PLUGIN, check_neighbor())
            plugin("remove", PLUGIN)
            self.assertNotIn(PLUGIN, check_neighbor())
            self.assertIn(MARKETPLACE, {m["name"] for m in plugin("marketplace", "list")["marketplaces"]})

    def test_clean_checkout_commands_and_conflict(self):
        with tempfile.TemporaryDirectory(prefix="todo clean ") as tmp:
            root = Path(tmp)
            env = isolated_environment(root)
            checkout = clean_checkout(root)
            command = ["python", "-I", "-B", "install.py"]
            for attempt in range(2):
                with self.subTest(attempt=attempt):
                    subprocess.run(command, cwd=checkout, env=env, timeout=90, check=True)
            config = Path(env["CODEX_HOME"]) / "config.toml"
            original = config.read_bytes()
            launcher = root / "HOME/.local/bin/todo.cmd"
            script = launcher.read_bytes()
            # A second checkout must never silently take over the registration.
            conflict = subprocess.run(command, cwd=ROOT, env=env, timeout=90, capture_output=True)
            self.assertNotEqual(conflict.returncode, 0)
            self.assertIn(b"different or unavailable source", conflict.stderr)
            self.assertEqual(config.read_bytes(), original)
            self.assertEqual(launcher.read_bytes(), script)
            for args in (["remove", PLUGIN], ["marketplace", "remove", MARKETPLACE]):
                subprocess.run([*codex_cli(), "plugin", *args], cwd=checkout, env=env, timeout=30, check=True)

    def test_migrate_same_checkout(self):
        with tempfile.TemporaryDirectory(prefix="todo upgrade ") as tmp:
            root = Path(tmp)
            env = isolated_environment(root)
            checkout = clean_checkout(root)
            home = Path(env["CODEX_HOME"])
            manifest = checkout / ".agents/plugins/marketplace.json"
            public = manifest.read_bytes()
            legacy = json.loads(public)
            legacy["name"] = LEGACY_MARKETPLACE
            legacy["interface"]["displayName"] = "Local Todos"
            manifest.write_text(json.dumps(legacy), encoding="utf-8")
            show = STATUS_ITEMS + ["task-progress"]
            (home / "config.toml").write_text(
                'cli_auth_credentials_store = "file"\n[tui]\n'
                f'status_line = {json.dumps(show)}\n'
                'status_line_provider = {server = "todo", tool = "todo_footer"}\n'
                '[tui.presets.1]\nlabel = "Show tasks"\ninput = "/statusline ' + " ".join(show) + '"\n'
                '[tui.presets.2]\nlabel = "Hide tasks"\ninput = "/statusline ' + " ".join(STATUS_ITEMS) + '"\n'
                '[tui.presets.8]\nlabel = "My status"\ninput = "/status"\n', encoding="utf-8")
            for args in (["marketplace", "add", "."], ["add", LEGACY_PLUGIN]):
                subprocess.run([*codex_cli(), "plugin", *args], cwd=checkout, env=env, timeout=30, check=True)
            old = home / "plugins/cache" / LEGACY_MARKETPLACE / PLUGIN_NAME / VERSION
            launcher = root / "HOME/.local/bin/todo.cmd"
            launcher.write_bytes(launcher_script(Path(sys.executable).with_name("pythonw.exe"),
                                                 old / "viewer.py").encode("mbcs"))
            with app_server(codex_cli(), checkout, env) as (request, _):
                prior = request("config/read", {})["config"]["tui"]
                self.check_footer(request, "ui://codex-todo/footer", show, STATUS_ITEMS)
            database = root / "LOCALAPPDATA/CodexTodo/tasks.sqlite3"
            saved = database.read_bytes()
            manifest.write_bytes(public)
            installed = install_plugin(checkout, env, checkout)
            self.check_installation(installed, env)
            self.assertFalse((old / "viewer.py").exists())
            with app_server(codex_cli(), checkout, env) as (request, _):
                self.assertEqual(request("config/read", {})["config"]["tui"], prior)
                self.check_config(request, checkout)
                self.check_discovery(request, installed)
                hooks = request("hooks/list", {})["data"][0]["hooks"]
                self.assertEqual([h["pluginId"] for h in hooks if h["enabled"] and
                                  h["pluginId"] in (PLUGIN, LEGACY_PLUGIN)], [PLUGIN] * 3)
            self.assertEqual(database.read_bytes(), saved)

    def test_installed_plugin(self):
        with tempfile.TemporaryDirectory(prefix="todo smoke ") as tmp:
            root = Path(tmp)
            env = isolated_environment(root)
            workspace = root / "unrelated project"
            workspace.mkdir()

            home = Path(env["CODEX_HOME"])
            (home / "config.toml").write_text(
                'cli_auth_credentials_store = "file"\n[tui]\n'
                f'status_line = {json.dumps(STATUS_ITEMS)}\n'
                '[tui.presets.8]\nlabel = "My status"\ninput = "/status"\n', encoding="utf-8"
            )
            self.assertIsNone(shutil.which("todo", path=env["PATH"]))
            installed = install_plugin(workspace, env)
            self.check_installation(installed, env)

            with app_server(codex_cli(), workspace, env) as (request, codex_home):
                self.assertTrue(home.samefile(codex_home))
                shown, hidden = self.check_config(request)
                uri = self.check_discovery(request, installed)
                thread_id = self.check_footer(request, uri, shown, hidden)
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

    def check_installation(self, installed, env, version=VERSION):
        self.assertTrue(installed.resolve().is_relative_to(Path(env["CODEX_HOME"]).resolve()))
        manifest = json.loads((installed / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], version)
        viewer = installed / "viewer.py"
        self.assertTrue(viewer.is_file())
        self.assertTrue((installed / "viewer_ui.py").is_file())
        launcher = Path(env["HOME"]) / ".local" / "bin" / "todo.cmd"
        resolved = shutil.which("todo", path=env["PATH"])
        self.assertIsNotNone(resolved, "The installed todo launcher is absent from the test PATH")
        self.assertTrue(launcher.samefile(resolved))
        script = launcher.read_text(encoding="mbcs")
        self.assertIn(f'"{viewer}"', script)
        self.assertIn("pythonw.exe", script)
        self.assertIn("CODEX_THREAD_ID", script)

    def check_config(self, request, checkout=ROOT):
        config = request("config/read", {})["config"]
        self.assertTrue(config["plugins"][PLUGIN]["enabled"])
        self.assertTrue(checkout.samefile(config["marketplaces"][MARKETPLACE]["source"]))
        self.assertNotIn(LEGACY_MARKETPLACE, config["marketplaces"])
        self.assertNotIn(LEGACY_PLUGIN, config["plugins"])
        tui = config["tui"]
        self.assertEqual(tui["status_line_provider"], {"server": "todo", "tool": "todo_footer"})
        self.assertEqual(tui["status_line"], STATUS_ITEMS + ["task-progress"])
        presets = tui["presets"]
        self.assertEqual(presets["8"], {"label": "My status", "input": "/status"})
        self.assertEqual(presets["1"]["label"], "Show tasks")
        self.assertEqual(presets["2"]["label"], "Hide tasks")
        show, hide = (presets[slot]["input"].split() for slot in ("1", "2"))
        self.assertEqual(show, ["/statusline", *STATUS_ITEMS, "task-progress"])
        self.assertEqual(hide, ["/statusline", *STATUS_ITEMS])
        return show[1:], hide[1:]

    def check_discovery(self, request, installed):
        skills = request("skills/list", {})["data"][0]
        self.assertFalse(skills["errors"])
        self.assertIn("track-work", {
            s["name"].split(":")[-1] for s in skills["skills"]
            if s["pluginId"] == PLUGIN and s["enabled"]
        })
        hooks = request("hooks/list", {})["data"][0]
        self.assertFalse(hooks["errors"])
        enabled = [h for h in hooks["hooks"] if h["pluginId"] == PLUGIN and h["enabled"]]
        self.assertEqual(
            {h["eventName"] for h in enabled}, {"userPromptSubmit", "sessionStart", "stop"}
        )
        self.assertTrue((installed / "lifecycle.py").is_file())
        for hook in enabled:
            self.assertIn(str(installed), hook["command"])

        servers = request("mcpServerStatus/list", {"serverName": "todo"})
        self.assertEqual(len(servers["data"]), 1)
        server = servers["data"][0]
        self.assertEqual(server["pluginId"], PLUGIN)
        self.assertIsNone(server["toolsError"])
        tools = server["tools"]
        self.assertTrue({"todo_read", "todo_update", "todo_footer"} <= tools.keys(), tools.keys())
        entry, = tools["todo_footer"]["_meta"]["openai/ui"]["entrypoints"]
        self.assertEqual(entry["type"], "statusline")
        return entry["resourceUri"]

    def check_footer(self, request, uri, shown, hidden):
        # A local thread provides the real MCP routing metadata. No model turn is started.
        started = request("thread/start", {
            "ephemeral": True, "sandbox": "read-only",
        })
        thread_id = started["thread"]["id"]

        def call(name, **arguments):
            result = request("mcpServer/tool/call", {
                "threadId": thread_id, "server": "todo", "tool": name,
                "arguments": arguments,
            })
            self.assertFalse(result.get("isError"), result)
            payload = json.loads(result["content"][0]["text"])
            self.assertEqual(payload, result["structuredContent"])
            return payload["checklist"]

        def footer(items, displayed_id=thread_id):
            state = {"thread": {"id": displayed_id, "model": {"display_name": "SmokeModel"},
                                "agent": {"state": "working"}, "workspace": {"cwd": r"C:\SmokeProject"}},
                     "config": {"statusline_items": items}}
            result = request("mcpServer/resource/read", {
                "server": "todo", "uri": uri,
                "_meta": {"com.openai/codex-statusline-state": state},
            })
            content, = result["contents"]
            self.assertEqual(content["mimeType"], "application/json")
            self.assertEqual(content["uri"], uri)
            return json.loads(content["text"])

        start = {"op": "start", "goal": "Smoke test", "tasks": ["Install", "Inspect"]}
        initial = call("todo_update", changes=[start], expected_revision=0)
        self.assertNotIn("tasks", initial)
        self.assertEqual(initial["focus"]["title"], "Install")
        self.assertIn("▶ #1 Install", display_text(footer(shown)))
        row = footer(hidden)
        self.assertEqual(row["type"], "row")
        self.assertNotIn("Install", display_text(row))
        for field in ("SmokeModel", "SmokeProject", "Working"):
            self.assertIn(field, display_text(row))
        result = call("todo_update", changes=[{"op": "done", "id": 1, "note": "Details"}],
                      expected_revision=initial["revision"])
        self.assertNotIn("Details", str(result))
        brief = call("todo_read")
        self.assertNotIn("tasks", brief)
        self.assertEqual(brief["focus"], result["focus"])
        self.assertEqual(brief["revision"], result["revision"])
        full = call("todo_read", mode="full")
        self.assertEqual(full["tasks"][0]["note"], "Details")
        self.assertEqual([task["title"] for task in full["tasks"]], start["tasks"])
        self.assertEqual(row, footer(hidden))
        tree = footer(shown)
        self.assertEqual(tree["type"], "col")
        self.assertLessEqual(len(tree["children"]), 3)
        self.assertIn("1/2", display_text(tree))
        self.assertIn("▶ #2 Inspect", display_text(tree))
        self.assertEqual(row, footer(shown, "00000000-0000-4000-8000-000000000001"))
        return thread_id


if __name__ == "__main__":
    unittest.main()
