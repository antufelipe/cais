# Cais

> Where your AI agents dock.

![Cais overview: a conversation starts, works with a subagent while other tabs wait or finish](docs/img/visao-geral.gif)

## The problem

You run three, five, ten terminal AI agents at once: Claude Code in one window, Codex in another, Cursor Agent and Gemini CLI somewhere behind them. Soon you lose the thread. Which one is stuck on a permission prompt? Which one finished ten minutes ago? Which folder was that one in? What did it actually change? And when two agents work on parts that touch, you become the messenger, copying questions from one terminal into the other.

## What Cais does

Cais is a Windows desktop app that docks all those conversations in one window. You register **Projects** (a name and a folder) and open **conversations** with the agent of your choice, each in a **tab** with a real terminal (ConPTY) already in the Project folder. Tabs group into grids of up to six panels, and every tab shows its **live state**, so the one that needs you is always on top. History, search, backups and a full session restore come along.

Cais does not replace your agents or wrap their output. It runs the real CLIs and listens to them.

## What makes it work

### Tunnel between tabs

![The store agent asks the API agent a question through the tunnel and gets the answer](docs/img/tunel.gif)

Agents in different tabs talk to each other, even across CLIs. Cais injects a local MCP server named `cais` into each agent tab, with four tools: `pares()` (who is on my channels), `enviar(para, texto)` (send to a peer or to everyone), `mensagens()` (read what arrived) and `aguardar()` (wait up to 120 s). A tab group is a channel automatically; you can also link tabs by dragging a line between terminals.

- **Auto-delivery:** an idle Claude Code gets the message typed in for it when the prompt box is empty and you are not typing; a busy one gets it at the end of its turn. Codex, Cursor and Gemini read it when they check the tunnel, or when you click **Deliver now**.
- **Loop guards:** at most 30 agent messages per minute per channel, 10 per minute from one agent to the same peer, 12 agent-to-agent replies in a row (a message from you resets it), 8 KB per message.
- **Local only:** messages go through the Cais server on `127.0.0.1` with a token. Claude Code and Codex get the MCP config on their command line; Cursor and Gemini only read global config files, so Cais touches those only when you click **Register** (with a backup first).

More in [Tunnel](docs/tunnel.md).

### Live state from hooks and terminal signals

- **Claude Code:** Cais injects HTTP hooks only into the conversations it opens (`claude --settings`, your own `settings.json` is never touched). The hook posts to the already-running local server in an estimated ~5–15 ms instead of spawning a process. Tabs show `WAIT` (needs you), `ERROR`, `READY`, `ACTIVE`, `AGENTS` (main turn done, subagents still running), `IDLE`, `OPEN` and `ENDED`; the Portuguese UI shows `AGUARDA`, `PRONTO`, `ATIVO`, `SUBAG` and so on.
- **Codex CLI:** working / done / approval is read from the terminal itself: the window title (OSC 0) and the TUI notifications (OSC 9), turned on only in that tab's command line.
- **Any agent:** an invisible end marker (OSC 633) and a process watcher tell when the agent exited, even if the terminal stays open.

More in [Tab states](docs/tab-states.md) and [Technical details](docs/technical-details.md#claude-code-hooks).

### Its own toolkit inside your Claude sessions

Every Claude Code conversation opened by Cais loads a small plugin named `cais` (`--plugin-dir`, from `toolkit/`). Today it carries the `titulo-da-sessao` skill. Titles follow the subject, not the first line of your first prompt: a background `claude -p --model haiku` run (no tools, neutral folder) proposes a short title, and the next hook hands it back to Claude Code, so the same name shows up in Cais and in `/resume`. A title you set by hand is never replaced. See [Technical details](docs/technical-details.md#title-by-subject).

### Tower mode: every tab on one screen

![Tower mode: requests with their buttons, a timeline per tab and what happened](docs/img/torre.png)

Permission requests, questions and failed turns with the buttons to answer them, a timeline of what each agent did, and topic cards the agents keep across compactions. You answer without switching tabs, and messages to a busy agent wait in a queue that is only cleared when Claude Code confirms them. The same Tower, cut down to the open conversation, is a tab of the side panel. See [Tower mode](docs/tower.md).

### Bordo: the conversation at a glance

A side panel that follows the active tab: what the agent is doing now, the **crew** of subagents and background commands, a recap of recent turns, the **files** it touched (with +/− lines and which other tab also edited them), attachments, context use and estimated cost. Everything comes from the conversation file; no model is called. **Check against git** runs read-only `git` only when you click, and shows what the agent changed, what changed outside it and the commits since the conversation started. See [Bordo](docs/bordo.md) and [Check against git](docs/git-check.md).

### Pick up where you left off

Reboot, update or crash: on launch, tabs come back in small batches, Claude Code conversations with `--resume` (restoring the backup if Claude Code deleted the original), groups with their layout, panels and tunnel channel, plus the active tab, Project and Bordo. Every Claude conversation is also backed up incrementally each turn. See [Pick up where you left off](docs/restore-session.md).

### And also

- **Offline voice commands:** hold F9 and speak. Transcription runs on your PC (faster-whisper) and commands are matched by rules and fuzzy search, with no LLM. Portuguese only for now. See [Voice](docs/voice.md).
- **Windows notifications and the `cais://` protocol:** taskbar flash, badge, grouped toasts and short sounds when you are not looking; clicking a toast brings Cais forward on the tab that called. See [Notifications](docs/notifications.md) and [`cais://`](docs/protocol.md).
- **History and search:** read any conversation without starting the agent, Resume, Duplicate from the end or from any turn, organize in Topics, full-text search across everything. See the [User guide](docs/user-guide.md).

## Why Cais

| | Separate terminal windows | Cais |
|---|---|---|
| Who needs you | check each window | `WAIT` sorted to the top, toast, taskbar badge |
| Agents coordinating | you copy and paste | the tunnel, with loop guards |
| What changed | scroll back, run `git status` | files per turn, read-only git check |
| After a reboot | rebuild every window | tabs, groups and conversations come back |
| Different CLIs | different habits | one tab model for Claude Code, Codex, Cursor, Gemini or any command |

Claude Code gets the full feature set. Codex, Cursor Agent, Gemini CLI and custom commands are "basic": Cais opens them in the Project folder and knows when they exit (Codex also shows working / done / approval). Full table in [Technical details](docs/technical-details.md#supported-agents).

## Download

Get the installer **`Cais-Setup-2.2.19.exe`** from [GitHub Releases](https://github.com/antufelipe/cais/releases/latest). It installs per user, without admin rights, into `%LOCALAPPDATA%\Programs\Cais`, bundles its own Python runtime, and can add a desktop icon and register the [`cais://`](docs/protocol.md) link.

Requirements: Windows 10 or 11 (x64) with WebView2 (built into Windows 11 and Edge), and at least one agent on your `PATH`: `claude`, `codex`, `cursor-agent` or `gemini`. `git` is optional (only Check against git uses it).

Your data lives outside any repository, in `%LOCALAPPDATA%\Cais`, and is kept on uninstall. When running from source, `Iniciar-Cais.cmd` also copies, on first run, the database of an older "Centro de Operações" install (`%LOCALAPPDATA%\CentroOperacoes\centro.db`) into the Cais folder, leaving the original untouched.

## Build from source

```powershell
git clone https://github.com/antufelipe/cais
cd cais
```

You need Python 3.12+. Setup, running, tests and the launchers are in [Building from source](docs/building.md).

## Documentation

- [User guide](docs/user-guide.md): first steps, history, Topics, search, shortcuts, troubleshooting.
- [Features](docs/README.md): one page per feature, with a GIF.
- [Technical details](docs/technical-details.md): agents, data, hooks, titles, `CO_*` variables, limitations.
- [Architecture](docs/architecture.md): how it works, security, API, database, modules.
- [Building from source](docs/building.md).
- [Cais and security software](docs/security-software.md): what runs on the machine, for antivirus and IT teams.

## License

Cais is released under the **[PolyForm Noncommercial License 1.0.0](./LICENSE)**. In short:

- **You may** use, study, modify and share Cais (including modified versions) for **noncommercial** purposes: personal use, study, research, hobby projects, and use by nonprofits, schools and public bodies.
- **You may not, without permission,** use or sell Cais or a modified version commercially. Contact the author ([antufelipe](https://github.com/antufelipe)).
- **When sharing,** pass on the license terms (or a link) and the line `Required Notice: Copyright (c) 2026 antufelipe (https://github.com/antufelipe/cais)`.
- It is source-available, not open source under the OSI definition, and comes **as is, without warranty**.

The full text in [`LICENSE`](./LICENSE) is what counts. Third-party components keep their own licenses, e.g. xterm.js in `static/vendor/` ([`LICENSE-xterm.txt`](./static/vendor/LICENSE-xterm.txt), MIT).
