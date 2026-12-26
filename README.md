# NVKokkalis Plugins

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A [Codex CLI](https://developers.openai.com/codex/cli/) plugin marketplace. Register the marketplace once, then install the plugins you want individually.

## Available plugins

| Plugin | Version | Description |
|---|---|---|
| [Codex Todo](plugins/codex-todo/README.md) | 0.3.0 | Persistent task tracking, live terminal progress and an optional Windows checklist viewer. |

## Install from GitHub

With Git and Codex CLI on PATH, register this repository as a marketplace.

```powershell
codex plugin marketplace add nvkokkalis/CodexPlugins
```

Browse the catalog, including plugins you haven't installed.

```powershell
codex plugin list --marketplace nvkokkalis-plugins --available --json
```

To install **Codex Todo**, make sure Python 3.10+ is on PATH as `python`, then run the following command.

```powershell
codex plugin add codex-todo@nvkokkalis-plugins
```

Restart Codex and review any pending hooks in `/hooks`. The [Todo guide](plugins/codex-todo/README.md) covers the optional Windows setup for the footer, presets and `!todo` viewer.

## Update

Refresh the GitHub marketplace snapshot, then run `plugin add` for each plugin you want to update. These commands update Todo.

```powershell
codex plugin marketplace upgrade nvkokkalis-plugins
codex plugin add codex-todo@nvkokkalis-plugins
```

Check each plugin's guide for any extra steps. If you use Todo's Windows launcher, follow its [update instructions](plugins/codex-todo/README.md#update) to point it at the installed version.

## Remove

Follow the plugin's cleanup instructions first. After [cleaning up Todo's optional shortcuts](plugins/codex-todo/README.md#uninstall), remove Todo and keep the marketplace available for other plugins.

```powershell
codex plugin remove codex-todo@nvkokkalis-plugins
```

Only remove the marketplace itself when you have finished using **all** its plugins.

```powershell
codex plugin marketplace remove nvkokkalis-plugins
```

## Local development

If you already registered the GitHub source, use a separate `CODEX_HOME` directory for local development. Both sources use the same marketplace ID.

```powershell
git clone https://github.com/nvkokkalis/CodexPlugins.git
Set-Location CodexPlugins
codex plugin marketplace add .
```

Keep the checkout in place. Install individual plugins by ID as above. For Todo development on Windows, `python -I -B install.py` registers the checkout, installs Todo and applies its Windows integration. After pulling changes, rerun the installer to refresh the installed copy.

To add a plugin, create a directory under `plugins/` with its own `.codex-plugin/plugin.json`, version and README. Add its relative source path to the [marketplace manifest](.agents/plugins/marketplace.json) and list it in the table above.

## License

Copyright (c) 2026 Nikos Kokkalis. Released under the [MIT License](LICENSE).
