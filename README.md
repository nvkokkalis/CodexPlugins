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

### Activate the task panel

The panel needs both the **Codex Todo** provider and the **`task-progress`** item. The [optional Windows setup](plugins/codex-todo/README.md#optional-windows-setup) configures both automatically, so you can skip steps 3–6 if you ran it.

1. Restart Codex.
2. Open `/hooks` and review any pending **Codex Todo** hooks.
3. Enter `/statusline`.
4. Select **Choose a status line provider** → **Codex Todo**.
5. Back in the same menu, highlight **`task-progress`**. If it’s unchecked, press **Space** to enable it.
6. Press **Enter** to save.

The panel appears when the conversation has unfinished tasks. To test it, ask “Create a checklist with Inspect, Implement, and Test. Focus on Implement and wait.” The panel should show **Implement** as the current task.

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
