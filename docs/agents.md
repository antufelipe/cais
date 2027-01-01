# Supported agents

Cais opens any agent that runs in a terminal. How much it can show depends on what each one reports.

| | Claude Code | Codex CLI | Cursor Agent | Gemini CLI | Custom command |
|---|:---:|:---:|:---:|:---:|:---:|
| Opens in a tab, in the Project folder | ✓ | ✓ | ✓ | ✓ | ✓ |
| Knows when the agent exited | ✓ | ✓ | ✓ | ✓ | ✓ |
| [Tunnel](tunnel.md) and [topic cards](tower.md#topic-cards) | ✓ | ✓ | ✓ ¹ | ✓ ¹ | – |
| Working and done | ✓ | ✓ | – | – | – |
| Asking for approval | ✓ | ✓ | – | – | – |
| Errors and usage limit | ✓ | – | – | – | – |
| [Chat mode and queue](chat.md) | ✓ | – | – | – | – |
| [History, search, resume and duplicate](history.md) | ✓ | – | – | – | – |
| Automatic titles | ✓ | – | – | – | – |
| Returns to the same conversation after a restart | ✓ | – | – | – | – |
| First message when opening the tab | ✓ | ✓ | ✓ | – | – |
| [Distribute](chat.md#distribute-a-list) a list | sends and confirms | inserts without sending ² | copy | copy | copy |

¹ After you [register it once](tunnel.md#cursor-and-gemini).
² On Windows, checked with Codex CLI 0.162. On a Mac it wasn't checked, so Cais offers only **Copy**.

The app calls Claude Code's support **full** and the others **basic**.

## Commands

| Agent | Command Cais runs |
|---|---|
| Claude Code | `claude`, or the path in `CO_CLAUDE_BIN` |
| Codex CLI | `codex --no-alt-screen` |
| Cursor Agent | `cursor-agent` |
| Gemini CLI | `gemini` |
| Custom command | whatever you register in **New conversation ▾ › Custom command…** |

Cais looks for them on your `PATH`. An agent it doesn't find appears as "not found". **New conversation** opens the Project's default agent, or the last one you used, or Claude Code.

## How each one is followed

- **Claude Code** tells Cais what it is doing through [hooks](architecture.md#claude-code-hooks), added only to the conversations Cais opens.
- **Codex** shows it in the terminal's title and notifications, which Cais reads. If you type `codex` by hand in a tab, there are no notifications, so every end shows as "done (interrupted)".
- **Cursor, Gemini and custom commands** report nothing, so Cais only knows whether they are open.
