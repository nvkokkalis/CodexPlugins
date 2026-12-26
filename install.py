"""Install the local Codex plugin, its two native presets and the Windows viewer."""

import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import threading
from contextlib import contextmanager


ROOT = Path(__file__).resolve().parent
MARKETPLACE = "nvkokkalis-plugins"
LEGACY_MARKETPLACE = "local-todos"
PLUGIN_NAME = "codex-todo"
PLUGIN = f"{PLUGIN_NAME}@{MARKETPLACE}"
LEGACY_PLUGIN = f"{PLUGIN_NAME}@{LEGACY_MARKETPLACE}"
PROVIDER = {"server": "todo", "tool": "todo_footer"}
MARKER = "@rem Codex Todo viewer launcher"
DEFAULT_ITEMS = ["model-with-reasoning", "current-dir", "context-used", "run-state"]


def display_settings(tui):
    """Keep the other configured fields in order in both session-only overrides."""
    items = tui.get("status_line")
    shown = list(DEFAULT_ITEMS if items is None else items)
    if "task-progress" not in shown:
        shown.append("task-progress")
    hidden = [item for item in shown if item != "task-progress"]
    changes = {"tui.status_line_provider": PROVIDER}
    if shown != items:
        changes["tui.status_line"] = shown
    for digit, label, fields in (("1", "Show tasks", shown), ("2", "Hide tasks", hidden)):
        preset = {"label": label, "input": "/statusline " + (" ".join(fields) or "--clear")}
        old = tui.get("presets", {}).get(digit)
        if old and old != preset:
            raise ValueError(f"Preset {digit} is already in use. Move it in /presets before installing.")
        if old != preset:
            changes[f"tui.presets.{digit}"] = preset
    if tui.get("status_line_provider") == PROVIDER:
        del changes["tui.status_line_provider"]
    return changes


def launcher_script(pythonw, viewer):
    # Neither a thread ID nor any task text is interpolated into a shell command.
    def quoted(path):
        return '"' + str(path).replace("%", "%%") + '"'

    return "\r\n".join([
        MARKER, "@echo off", "setlocal DisableDelayedExpansion",
        "if not defined CODEX_THREAD_ID (",
        "  echo Run !todo inside a local Codex CLI conversation. 1>&2",
        "  exit /b 1",
        ")",
        f'start "" {quoted(pythonw)} -I -B -X utf8 {quoted(viewer)} <nul >nul 2>&1',
        "",
    ])


def check_launcher(target):
    if target.is_symlink() or (target.exists() and not target.read_bytes().startswith(MARKER.encode())):
        raise ValueError(f"Refusing to overwrite an unrelated file at {target}.")
    existing = shutil.which("todo")
    if existing and (not target.exists() or not Path(existing).samefile(target)):
        raise ValueError(f"Another todo command is already installed at {existing}.")


def check_marketplaces(config, user, root):
    """Only retire the old ID when this checkout owns the entire registration."""
    for name in (MARKETPLACE, LEGACY_MARKETPLACE):
        for layer in (config, user):
            entry = (layer.get("marketplaces") or {}).get(name)
            if entry is None:
                continue
            source = Path(entry.get("source") or "")
            if (entry.get("source_type") != "local" or not source.is_absolute()
                    or not source.is_dir() or not root.samefile(source)):
                raise ValueError(f"Marketplace {name} has a different or unavailable source. "
                                 "See Manual migration in README.md.")

    def legacy_plugins(layer):
        return {key for key in layer.get("plugins") or {} if key.endswith("@" + LEGACY_MARKETPLACE)}

    configured = legacy_plugins(config)
    owned = legacy_plugins(user)
    sources = [LEGACY_MARKETPLACE in (layer.get("marketplaces") or {}) for layer in (config, user)]
    if not configured and not owned and not any(sources):
        return False
    # Allow retry after plugin removal if only the old marketplace remains.
    retry = not owned and PLUGIN in (user.get("plugins") or {})
    if not all(sources) or configured != owned or (owned != {LEGACY_PLUGIN} and not retry):
        raise ValueError(f"Cannot safely migrate {LEGACY_MARKETPLACE}. See Manual migration in README.md.")
    return True


def read_settings(request):
    config = request("config/read", {"includeLayers": True})
    user = next((layer for layer in config["layers"] if layer["name"]["type"] == "user"), None)
    return config["config"], user


@contextmanager
def app_server(cli, cwd, env=None):
    """Use Codex's own config reader and atomic batch editor, retaining unrelated settings."""
    with subprocess.Popen(
        [*cli, "app-server", "--stdio"], cwd=cwd, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8",
    ) as process:
        replies = queue.Queue()

        def listen():
            for line in process.stdout:
                replies.put(line)
            replies.put(None)

        threading.Thread(target=listen, daemon=True).start()
        number = 0

        def request(method, params):
            nonlocal number
            number += 1
            process.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
            process.stdin.flush()
            while True:
                try:
                    line = replies.get(timeout=20)
                except queue.Empty as exc:
                    raise TimeoutError(f"Codex did not answer {method}") from exc
                if line is None:
                    raise RuntimeError(f"Codex closed stdout during {method}")
                response = json.loads(line)
                if response.get("id") != number:
                    continue
                if "error" in response:
                    raise RuntimeError(f"{method} failed. {response['error']['message']}")
                return response["result"]

        try:
            init = request("initialize", {
                "clientInfo": {"name": "codex-todo-setup", "version": "0.3.0"},
                "capabilities": {"experimentalApi": True},
            })
            process.stdin.write('{"method":"initialized"}\n')
            yield request, Path(init["codexHome"])
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                raise


def codex_cli():
    exe = shutil.which("codex.cmd" if os.name == "nt" else "codex")
    if not exe:
        raise ValueError("Install the Codex CLI first.")
    return [
        exe, "--disable", "remote_plugin", "--disable", "apps", "--disable", "daemon_auto_start",
        "-c", "check_for_update_on_startup=false", "-c", "analytics.enabled=false",
    ]


def install():
    if os.name != "nt":
        raise ValueError("This viewer installer requires Windows.")
    import tkinter  # noqa: F401 - verify Tk before changing settings

    cli = codex_cli()
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.is_file():
        raise ValueError("The viewer needs pythonw.exe alongside python.exe.")
    target = Path.home() / ".local" / "bin" / "todo.cmd"
    check_launcher(target)
    manifest = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8"))
    if (manifest["name"] != MARKETPLACE
            or [item["name"] for item in manifest["plugins"]] != [PLUGIN_NAME]):
        raise ValueError("This checkout does not contain the expected Codex Todo marketplace.")

    # Check before adding anything. Codex can register two names for the same
    # directory, even when marketplace list only shows the new manifest name.
    with app_server(cli, ROOT) as (request, home):
        before, user = read_settings(request)
        migrating = check_marketplaces(before, user["config"] if user else {}, ROOT)
        if not migrating:
            display_settings(before.get("tui") or {})

    def plugin(*args):
        output = subprocess.check_output([*cli, "plugin", *args, "--json"], cwd=ROOT, timeout=30)
        return json.loads(output)

    catalog = plugin("marketplace", "add", ".")
    if catalog["marketplaceName"] != MARKETPLACE or not ROOT.samefile(catalog["installedRoot"]):
        raise ValueError(f"The {MARKETPLACE} marketplace points to another directory.")
    result = plugin("add", PLUGIN)
    installed = Path(result["installedPath"])
    viewer = installed / "viewer.py"
    cache = home / "plugins" / "cache" / MARKETPLACE / PLUGIN_NAME
    if (result["pluginId"] != PLUGIN or not installed.resolve().is_relative_to(cache.resolve())
            or not viewer.is_file() or not (installed / "server.py").is_file()
            or not (installed / "hooks/hooks.json").is_file()):
        raise ValueError("The installed Codex Todo plugin or viewer could not be verified.")
    script = launcher_script(pythonw, viewer).encode("mbcs", errors="strict")
    with app_server(cli, ROOT) as (request, current_home):
        config, user = read_settings(request)
        if (not home.samefile(current_home) or not user
                or MARKETPLACE not in user["config"].get("marketplaces", {})
                or MARKETPLACE not in (config.get("marketplaces") or {})
                or not (config.get("plugins") or {}).get(PLUGIN, {}).get("enabled")
                or check_marketplaces(config, user["config"], ROOT) != migrating):
            raise ValueError("Could not verify the new registration. See Manual migration in README.md.")
        # A rename must preserve the user's current provider, presets and layout.
        changes = {} if migrating else display_settings(config.get("tui") or {})
        if changes:
            response = request("config/batchWrite", {
                "expectedVersion": user["version"],
                "edits": [{"keyPath": k, "value": v, "mergeStrategy": "replace"}
                          for k, v in changes.items()],
            })
            if response["status"] != "ok":
                raise RuntimeError("The local settings were overridden by another config layer.")
    target.parent.mkdir(parents=True, exist_ok=True)
    check_launcher(target)
    target.write_bytes(script)
    if migrating:
        if LEGACY_PLUGIN in (config.get("plugins") or {}):
            plugin("remove", LEGACY_PLUGIN)
        plugin("marketplace", "remove", LEGACY_MARKETPLACE)
        print(f"Migrated {LEGACY_MARKETPLACE} to {MARKETPLACE}. Display settings preserved.")
    print(f"Installed {PLUGIN} {result['version']}.")
    print(f"Viewer launcher installed at {target}")
    if not shutil.which("todo"):
        print(f"Add {target.parent} to your user PATH to use !todo.")
    print("Restart Codex and check /hooks for any pending reviews.")


if __name__ == "__main__":
    try:
        install()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ImportError) as exc:
        sys.exit(f"Setup failed. {exc}")
