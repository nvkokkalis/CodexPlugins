# Codex Todo

A live, ordered checklist for long-running work in the Codex terminal. Each conversation has its own list. Reopening the same conversation restores it, even when you start Codex from a different directory.

```text
2/5 ███░░░░░ ↑1 Refactor database module
✓ #2 Design connection interface
▶ #3 Implement pooling
○ #4 Update callers
! #5 Run integration tests — Waiting for a test database
GPT-6 high  MyProject  Context 38%  Working
```

The arrows count steps above or below the four visible rows. Skipped steps are excluded from the progress total. When all steps are done or skipped, only the status fields remain. The full list is still available in chat.

## Set up on Windows

Tested with Codex CLI 0.179.0 and Python 3.14. The plugin needs Python 3.10+ as `python` on your PATH. It uses only the standard library.

For a fresh install, run these commands from this folder in PowerShell.

```powershell
codex.cmd plugin marketplace add .
codex.cmd plugin add codex-todo@local-todos
```

1. Start a new Codex CLI session. Use `/hooks` to review and trust the three **Codex Todo** hooks. They run the installed `lifecycle.py` on prompt submission, resume or context compaction, and turn completion. Codex skips untrusted hooks.
2. In `/statusline`, select **Choose a status line provider** → **Codex Todo** if it is not already selected. This sets the user-level footer. Choose **Default status line** to switch back.
3. Try “Create a checklist with Inspect, Implement, and Test. Focus on Implement and wait.” Then ask “Move #3 before #1” or “Show tasks.”

Codex runs an installed copy. After editing the source, run `codex.cmd plugin add codex-todo@local-todos` again, restart Codex, and review any changed hooks. See the [Codex hook review guide](https://learn.chatgpt.com/docs/hooks) and [CLI statusline guide](https://github.com/openai/codex/blob/rust-v0.179.0/codex-rs/skills/src/assets/samples/create-statusline/SKILL.md).

## Working with a checklist

The skill asks Codex to start a list for jobs with at least three meaningful steps. Codex decides how to divide the work, updates the list at milestones, and verifies results before marking steps done. You can also explicitly ask to track a smaller job. The plugin does not run tasks in the background.

| Ask in chat | Result |
|---|---|
| Show tasks | List all tasks, IDs, statuses and blockers |
| Hide tasks / Show task panel | Collapse or restore this conversation's checklist while tracking continues |
| Focus on #4 | Switch focus, keeping other unfinished steps |
| Add a test step before #4 | Insert a step without renumbering |
| Move #5 before #2 | Change the order without changing focus |
| Block #2 until the fixture arrives | Record the blocker and focus the next actionable step |
| Reopen #3 | Return a step to the queue |
| Pause tracking / Resume tracking | Suspend or resume automatic updates and reminders |
| Clear tasks | Remove the current conversation's checklist |

Quick side questions leave the list alone. On resumed work, Codex can recover the goal, focus and blockers. The completion hook asks for at most one review when the current turn tracked work and actionable steps remain. Paused, blocked-only and management-only turns do not need a review.

## Local data and controls

- The SQLite database lives at `%LOCALAPPDATA%\CodexTodo\tasks.sqlite3`. There are no task files in your projects. The database survives a plugin update or removal.
- One checklist per thread supports up to 200 tasks. The server takes thread identity from Codex. The display follows the visible thread even if another thread updates its own list.
- The plugin makes no network requests and reads no transcripts. Task text and notes can enter the Codex conversation through tool results and recovery context. The footer uses the status snapshot locally and does not store it.
- The custom provider renders the available configured fields, including model, working directory, thread name, usage, and run state. The checklist supplies progress because Codex does not expose its built-in task progress value in the snapshot.
- To uninstall, choose **Default status line** first. Then run `codex.cmd plugin remove codex-todo@local-todos` and `codex.cmd plugin marketplace remove local-todos`.

## Verification

```powershell
python -B -m unittest discover -s tests -v
python -B tests/smoke_codex.py
```

The first command exercises storage, the footer, stdio tool requests, and hook events. The second installs the plugin in a temporary Codex profile, creates a local thread, and checks tool discovery, storage, and the footer from an unrelated workspace. Neither test sends a model prompt or changes your normal Codex settings.
