# Codex Todo 0.3

A live, ordered checklist for long-running work in the Codex terminal. Each conversation has its own list. Reopening the same conversation restores it, even when you start Codex from a different directory.

```text
1/5 ━─────── ▶ #2 Implement pooling · Refactor database module
✓ #1 Analyze · ○ #3 Update callers · ○ #4 Add tests · +1 more
GPT-6 high · MyProject · Context 38% · Working
← for agents · ? for shortcuts
```

The first three lines are the plugin's compact footer. The last line belongs to Codex. The footer prioritizes the current focus and shows up to three neighboring steps. Long lines truncate to fit. Skipped steps are excluded from the progress total. When all steps are done or skipped, only the status fields remain.

Use the default full-screen Codex layout for all four lines. Small terminals can show fewer rows. With `--no-alt-screen`, Codex 0.179 limits the footer to two rows including the shortcut hints. The focus stays on the first row and `!todo` still shows the whole list.

## Local controls

| In the Codex CLI | Result |
|---|---|
| Type `/presets`, press Enter, then `1` | Show the task panel for this session |
| Type `/presets`, press Enter, then `2` | Hide the panel and keep tracking |
| Type `!todo` and press Enter | Open the full checklist in a separate read-only window |

These controls run locally without asking the model. A preset may queue until the current turn finishes. Each preset runs a native `/statusline` command with your saved status items. The **Show tasks** preset includes `task-progress` and **Hide tasks** omits it. The next session uses the saved default. Changes to visibility never modify the checklist.

The viewer stays on the conversation that opened it, even when you switch chats. It refreshes once a second. Run `!todo` again to bring that conversation's window forward. Scroll with the mouse, arrow keys, Page Up/Down, Home or End. Press **F** to follow the current focus again and **Esc** to close. The viewer also works when the panel is hidden.

<img src="docs/viewer.png" width="460" alt="The Windows viewer with six tasks, highlighted focus and one blocker">

## Set up on Windows

Tested with Codex CLI 0.180.0 and Python 3.14. The plugin needs Python 3.10+ with Tkinter and `pythonw.exe`. Put `python` and the Codex CLI on PATH. The plugin uses only the Python standard library.

To install or refresh the plugin, run this from the source folder in PowerShell.

```powershell
python -I -B install.py
```

The installer registers this local marketplace, installs the plugin, selects **Codex Todo** as the statusline provider, and configures slots 1 and 2. It creates `%USERPROFILE%\.local\bin\todo.cmd`. If this directory is missing from your PATH, add it to your user PATH. The installer will report conflicts with existing commands or presets. If you change your saved status fields later, clear the two Todo presets and rerun setup to regenerate them.

1. Restart the Codex CLI. Open `/hooks` and review any pending **Codex Todo** hooks. They run the installed `lifecycle.py` on prompt submission, resume or context compaction, and turn completion.
2. Try “Create a checklist with Inspect, Implement, and Test. Focus on Implement and wait.” Then type `!todo` in the composer.
3. If the footer is missing, use `/statusline` → **Choose a status line provider** → **Codex Todo** and select preset 1.

Codex runs an installed copy. Upgrading from 0.1 or 0.2 preserves tasks, notes and focus without a database migration. The old visibility flag is ignored. See the [Codex hook review guide](https://learn.chatgpt.com/docs/hooks) and [CLI statusline guide](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/skills/src/assets/samples/create-statusline/SKILL.md).

## Working with a checklist

The skill asks Codex to start a list for jobs with at least three meaningful steps. Codex decides how to divide the work, updates the list at milestones, and verifies results before marking steps done. You can also explicitly ask to track a smaller job. The plugin does not run tasks in the background.

| Ask in chat | Result |
|---|---|
| Show tasks | List all tasks, IDs, statuses and blockers |
| Focus on #4 | Switch focus, keeping other unfinished steps |
| Add a test step before #4 | Insert a step without renumbering |
| Move #5 before #2 | Change the order without changing focus |
| Block #2 until the fixture arrives | Record the blocker and focus the next actionable step |
| Reopen #3 | Return a step to the queue |
| Pause tracking / Resume tracking | Suspend or resume automatic updates and reminders |
| Clear tasks | Remove the current conversation's checklist |

Quick side questions leave the list alone. On resumed work, Codex can recover the goal, focus and blockers. The completion hook asks for at most one review when the current turn tracked work and actionable steps remain. Paused, blocked-only and management-only turns do not need a review.

## Context usage in 0.3

The session hook supplies one short tracking reminder on startup, resume or compaction when idle. Ordinary prompts add no Todo text for empty or finished lists. With open work they include focus, revision and counts. Recovery adds the goal and up to three blockers. Paused lists get a short pause reminder.

**MCP clients upgrading from 0.2** should request the full view explicitly if they need `checklist.tasks`. The text and structured tool results carry the same data.

| Tool call | Result |
|---|---|
| `todo_read()` or `todo_read(mode="summary")` | Goal, revision, pause state, progress, focus and up to three blockers with abbreviated reasons |
| `todo_read(mode="full")` | Ordered tasks, complete notes and the other saved checklist fields |
| `todo_update(...)` | Revision, pause state, progress, focus and up to five changed IDs and statuses. `more_changed` counts any additional changes |

Use the returned revision for the next edit. On a conflict, refresh and reconcile before retrying. An empty or cleared list returns `{"checklist":null}`. Start an empty list with `expected_revision=0`. The footer and viewer continue to read the complete local data.

### Measured update sizes

Each run created a checklist with short titles and no notes, then completed one task per call. Counts measure JSON characters in the text result. The full run includes creation and all completions. Actual token use and prompt cache hits depend on the Codex session.

| Tasks | First completion in 0.2 | First completion in 0.3 | Full run in 0.2 | Full run in 0.3 |
|---:|---:|---:|---:|---:|
| 5 | 438 | 200 | 2,602 | 1,223 |
| 20 | 1,525 | 201 | 31,471 | 4,329 |
| 100 | 7,367 | 202 | 729,315 | 20,997 |
| 200 | 14,867 | 202 | 2,928,865 | 42,398 |

Run `python -B tests/test_context.py` to reproduce the comparison using the full view as the 0.2 baseline. The measured baseline matches the original 0.2 plugin. Longer focus titles and larger batches can increase individual response sizes.

## Local data and controls

- The SQLite database lives at `%LOCALAPPDATA%\CodexTodo\tasks.sqlite3`. There are no task files in your projects. The database survives a plugin update or removal.
- One checklist per thread supports up to 200 tasks. The server takes thread identity from Codex. The display follows the visible thread even if another thread updates its own list.
- The plugin makes no network requests and reads no transcripts. Task text and notes can enter the Codex conversation through tool results and recovery context. The footer uses the status snapshot locally and does not store it.
- The custom provider renders the available configured fields, including model, working directory, thread name, usage, and run state. The checklist supplies progress because Codex does not expose its built-in task progress value in the snapshot.
- `!todo` is a local shell command. It launches the installed viewer using the conversation's `CODEX_THREAD_ID` and never prints checklist text to the shell. Launch it from Codex on the Windows computer where the database lives.
- To uninstall, close the viewer, choose **Default status line** in `/statusline`, remove the two Todo presets from `/presets` and remove the installed `todo.cmd` launcher. Then run `codex.cmd plugin remove codex-todo@local-todos` and `codex.cmd plugin marketplace remove local-todos`.

## Verification

```powershell
python -B -m unittest discover -s tests -v
python -B tests/smoke_codex.py
python -B tests/smoke_viewer.py
```

The first command exercises storage, the footer, stdio tools, hooks, and viewer logic. The second checks installation and native presets in a temporary Codex profile. The third needs a Windows desktop. It briefly opens sample windows through the Codex shell, verifies thread isolation, keyboard scrolling and live updates, and closes them. These checks use disposable data and send no model prompts.
