"""Install Codex Todo from a developer checkout of the shared marketplace."""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "plugins" / "codex-todo"))
import setup_windows as setup
from setup_windows import MARKETPLACE, PLUGIN, PLUGIN_NAME


LEGACY_MARKETPLACE = "local-todos"
LEGACY_PLUGIN = f"{PLUGIN_NAME}@{LEGACY_MARKETPLACE}"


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
                                 "Check codex plugin marketplace list and use the registered source.")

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
        raise ValueError(f"Cannot safely migrate {LEGACY_MARKETPLACE}. Check the existing plugin registrations.")
    return True


def check_catalog(manifest):
    entries = [item for item in manifest.get("plugins", []) if item.get("name") == PLUGIN_NAME]
    if manifest.get("name") != MARKETPLACE or len(entries) != 1:
        raise ValueError(f"Expected exactly one {PLUGIN} entry in this checkout.")
    source = entries[0].get("source", {})
    if source.get("source") != "local" or source.get("path") != f"./plugins/{PLUGIN_NAME}":
        raise ValueError(f"Unexpected source for {PLUGIN}.")


def install():
    setup.prerequisites()
    cli = setup.codex_cli()
    check_catalog(json.loads((ROOT / ".agents/plugins/marketplace.json").read_text(encoding="utf-8")))

    # Check before adding anything. Codex can register two names for the same
    # directory, even when marketplace list only shows the new manifest name.
    with setup.app_server(cli, ROOT) as (request, home):
        before, user = setup.read_settings(request)
        migrating = check_marketplaces(before, user["config"] if user else {}, ROOT)
        if not migrating:
            setup.display_settings(before.get("tui") or {})

    def plugin(*args):
        output = subprocess.check_output([*cli, "plugin", *args, "--json"], cwd=ROOT, timeout=30)
        return json.loads(output)

    catalog = plugin("marketplace", "add", ".")
    if catalog["marketplaceName"] != MARKETPLACE or not ROOT.samefile(catalog["installedRoot"]):
        raise ValueError(f"The {MARKETPLACE} marketplace points to another directory.")
    result = plugin("add", PLUGIN)
    installed = Path(result["installedPath"])
    with setup.app_server(cli, ROOT) as (request, current_home):
        config, user = setup.read_settings(request)
        if (result["pluginId"] != PLUGIN or not home.samefile(current_home) or not user
                or MARKETPLACE not in user["config"].get("marketplaces", {})
                or MARKETPLACE not in (config.get("marketplaces") or {})
                or check_marketplaces(config, user["config"], ROOT) != migrating):
            raise ValueError(f"Could not verify the registration of {PLUGIN}.")
        setup.configure(installed, request, home, config, user, preserve_display=migrating)
    if migrating:
        if LEGACY_PLUGIN in (config.get("plugins") or {}):
            plugin("remove", LEGACY_PLUGIN)
        plugin("marketplace", "remove", LEGACY_MARKETPLACE)
        print(f"Migrated {LEGACY_MARKETPLACE} to {MARKETPLACE}. Display settings preserved.")
    print(f"Installed {PLUGIN} {result['version']}.")


if __name__ == "__main__":
    try:
        install()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ImportError) as exc:
        sys.exit(f"Setup failed. {exc}")
