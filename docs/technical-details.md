# Technical details

Agents, how each feature behaves, data, hooks, titles, environment variables and limitations. How the app is built inside is in [Architecture](architecture.md); how to run it from source is in [Building from source](building.md).

In these pages, `<data>` is the Cais data folder: `%LOCALAPPDATA%\Cais`, or the folder in `CO_DATA_DIR`.

## Supported agents

| Agent | Command | Level | Process watcher | Initial message |
|---|---|---|---|---|
| **Claude Code** | `claude` (or `CO_CLAUDE_BIN`) | **full** | `claude.exe` | yes |
| Codex CLI | `codex --no-alt-screen` | basic + **turn** | `codex.exe` | yes (positional) |
| Cursor Agent | `cursor-agent` | basic | off (runs on `node`) | yes (positional) |
| Gemini CLI | `gemini` | basic | off (runs on `node`) | no |
| Custom command | whatever you register (e.g. `aider --model sonnet`) | basic | taken from the executable, or the process list you give | no |

**New conversation** opens the Project's default agent; without one, the last agent used; without either, Claude Code. An agent not on the `PATH` shows disabled as "not found".

### Full vs. basic

| Capability | Full (Claude Code) | Basic (the others) |
|---|---|---|
| Open a new conversation in the Project folder, in a tab | yes | yes |
| Know when the agent exited (the terminal stays open) | yes | yes — end marker and process watcher |
| Live state: working / done / needs you / error | yes, from Claude Code hooks | Codex: working / done / needs you (approval), read from the window title and the TUI's OSC 9 notifications in the terminal (`-c tui.notification*` only on the tab's command line; no error state; a `codex` typed by hand in the tab has no notifications and every end shows as "done (interrupted)"). The others: no, the tab only shows "open (basic state)" and "exited" |
| Conversation ID known before opening | yes (`--session-id`) | no |
| History, conversation reader, Timeline | yes | no (the conversation is not recorded) |
| Resume, Resume here, Duplicate, Duplicate from here | yes | no |
| Content search | yes | no |
| Title by subject (inside the agent too) | yes | no |
| Conversation backup | yes | no |
| Reopen the tab after restarting the app | yes | no |

Profiles live in `co/clis/`: each profile's capabilities (`caps`) decide what the UI offers. A basic agent with its own hooks can move up a level later without changing the rest of the app.

## Glossary

| Term | Meaning |
|---|---|
| **Project** | name + folder. Everything (conversations, Topics, default agent) belongs to a Project. |
| **conversation** | one session of an AI agent: what Claude Code calls a *session*. It has a title, an origin (new, resumed, duplicated, external = started outside the app), turns and a state. |
| **tab** | a terminal open in the window: a conversation with an agent, or a plain Terminal. |
| **agent** | the AI CLI running in the tab (Claude Code, Codex CLI…). |
| **Topic** | a group of conversations inside a Project, with color, order and collapse. |
| **Duplicate** | a new conversation from another, from the end (`--fork-session`) or cut at a turn; the original does not change. |
| **backup** | optional copy of the conversation file (off by default), taken every turn; restored if the agent deletes the original. |
| **Timeline** | the conversation's checkpoints, one per turn that changed something, with "read up to here" and "duplicate up to here". |

## Features in detail

- **Topics**: conversations grouped by subject inside the Project, with color, order, collapse, drag and drop, multi-select and undo (Ctrl+Z). Archive and rename conversations.
- **Live state per tab** (full agent): `trabalhando`, `concluido`, `aguardando_permissao`, `ocioso`, `erro`, `claude_saiu` or `encerrado` internally, with the notification text or the start of the last reply. "Needs you" applies **only** to `aguardando_permissao` and `erro` (counter in the window title and Project highlight in the sidebar); a finished, stopped or ended conversation stays neutral. The tab shows the real conversation title.
- **Optimistic "working"** (full agent only): when it sees Enter with text in an active tab, the front end marks it working; the first hook confirms or corrects, and with no hook in 15 s the tab goes back to its previous state. Basic agents don't get this.
- **Agent exited inside the tab**: the terminal is alive but the agent is gone. A banner says "{agent} exited — the terminal stays open" and, for Claude Code, offers **Resume here** (types `claude --resume <id> --settings …` into the same terminal).
- **Conversation reader**: prompts and replies by turn (turn = number of the human prompt), with tool calls summarized in one line (`Bash: dir`, `Edit: co/store.py`), paginated. Never shows tool output, internal messages, *thinking* or subagents. Reads the original file and falls back to the backup if it is gone.
- **Timeline**: each checkpoint carries the turn at its end, for "read up to here" and "duplicate up to here".
- **Duplicate at a turn**: writes a new conversation with the original's prefix up to the end of the chosen turn (new UUID on every line) into Claude Code's projects folder and opens `claude --resume <new>`. It is born `duplicated`, child of the original, in the same Topic, titled `↳ <original> (turn N)`. Works for external conversations too.
- **No duplicate Projects**: a folder already registered (case-insensitive, with trailing slash or `..`) answers 409 with the existing Project; relative paths are refused. Option to create a subfolder named after the Project (several Projects under one parent folder). Topic names are unique per Project, ignoring case and accents.
- **Default agent per Project** and **custom commands** (name + command, managed in the UI).
- **Full-text search** over prompts and replies of app and external conversations, with the term highlighted. SQLite FTS5 index (LIKE fallback), incremental, updated at the end of every turn; never indexes tool output or subagents.
- **Context per conversation**: branch, model, PR, cost estimated by the CLI and +/− lines, read from the conversation file itself (in the same incremental pass as the title). None of this runs `git`.
- **Check against git** (in Bordo): only when you click, the app runs **read-only** `git` in the tab's folder (`status`, `diff`, `log`) and crosses it with the files the agent touched. See [Check against git](git-check.md).
- **Title by subject**: the title says what the conversation is about and follows when the subject changes (see [below](#title-by-subject)).
- **Paste into the terminal**: Ctrl+V / Ctrl+Shift+V / Shift+Insert hand the text to xterm with *bracketed paste* (multi-line text goes into the prompt without sending). With no text and an image on the clipboard, it sends `^V` so the agent attaches it, as in Windows Terminal.
- **Attachments**: files copied in Explorer, a copied image (screenshot) or files dropped on the tab go to a folder on disk and **the path goes into the prompt** (Claude Code attaches an image by path as `[Image #N]`).
- **Open outside**: URL in the default browser, folder in Explorer or in VS Code (only folders of registered Projects; the window itself never navigates).
- **Pick up where you left off (startup)**: with the preference on (default), the tabs of the last run come back by themselves, in order: Claude Code with `--resume` (restoring the backup if needed; a tab that never got a prompt comes back as a new conversation; a conversation with prompts whose file wasn't found still tries `--resume`), Terminal in the same folder, basic agents reopened in the same folder (no conversation ID, so no resume; the front end says so). The front end asks for batches of 3 (`POST /api/restauracao/proximos`, cap 6) after the window shows; each row is resolved before opening (F5 or two calls never open twice; a failure becomes a notice and is not retried, except a Project folder missing at that moment, which postpones the tab to the next startup). The saved active tab comes in as soon as its batch arrives (the group shows at once and the grid fills with each batch), unless you already switched tabs. Groups are adopted (same row: name, layout, order, tunnel channel) and tabs go back to the same panels; manual channels swap the old tab for the new one. Active tab, Project and Bordo come from the `estado_ui` mirror on the server (the native window loses localStorage at every start). A group that was detached (flag kept on exit by `encerrando`) is detached again by the front end, native window only. Source: `terminais_abertos` (a crash comes back too); only the last run (plus the runs it didn't finish restoring, `restauracao_pendente`). Another live Cais on the same data folder (`instancia.json` with a live pid and a port accepting connections) turns automatic restore off for that startup (the banner stays). With the preference off (as it was at startup), the reopen banner for Claude Code conversations comes back, grouped by tab group; deciding it (reopen or "Not now") also discards the Terminals and agents of that run. A tab closed with ✕ does not come back.
- **Continue topic**: from a Topic, writes a condensed Markdown of its conversations (~60 KB, no tools) to `<data>\contexto\` and opens a new Claude Code conversation in the Topic, told to read that file and carry on.
- **Voice (optional, off by default)**: hold a key (F9, configurable) to speak; local transcription with faster-whisper (base int8 model, VAD, and the live names of Projects/tabs in the prompt), command decided by rules + fuzzy search (`co/voz_parser.py`), no LLM. Portuguese only. Navigating runs with a notice; sending to another tab and closing go through a preview (Enter/Esc); without "Cais" it is dictation pasted without Enter. The dependencies (faster-whisper, sounddevice, rapidfuzz) are **not** in `requirements.txt`: the app installs them on demand into `<data>\voz\pacotes` (`pip install --target`) and downloads the model to `<data>\voz\modelos\base`, with progress and cancel.
- **Sessions isolated from each other**: Claude Code conversations opened by the app refuse messages from other local sessions (`crossSessionInbound: "refuse"`); configurable with `CO_MENSAGENS_ENTRE_SESSOES`.

## Where data lives

Outside any repository, in `%LOCALAPPDATA%\Cais` (override: `CO_DATA_DIR`).

| File | Contents |
|---|---|
| `centro.db` | SQLite (tables in [Architecture](architecture.md#database-centrodb)) |
| `sessoes\<project>\<session_id>.jsonl` | backup of each conversation, updated on every turn that changed something, only with **Keep a copy of conversations** on. Turning it off does not delete them: delete the folder if you don't want them |
| `contexto\<topic>-<date>.md` | condensed context written by "Continue topic" |
| `hook-settings.json` | hook settings injected via `claude --settings` (regenerated at startup, with that run's port) |
| `hook.log` | hook errors (the hook never fails and never writes junk to stdout) |
| `titulo\`, `titulo.log` | neutral folder where the title generator runs, and the log of each attempt |
| `instancia.json` | port, focus key and pid of the running Cais (written on start, deleted on exit; used by `cais://`). The key only brings the window forward |
| `terminais.log` | one line per terminal process opened and closed: time, tab, process ID and type. No command, project or conversation text. Kept to about 512 KB. See [Security software](security-software.md) |
| `tunel\` | per-tab MCP config of the [tunnel](tunnel.md) |
| `anexos\` | fallback attachments folder (see below) |
| `voz\pacotes\`, `voz\modelos\base\` | voice only: the optional packages (`pip --target`, at the end of `sys.path`) and the faster-whisper base model at a pinned revision |

Attachments: `CO_ANEXOS_DIR` › `<system drive>\Cais\anexos` (e.g. `C:\Cais\anexos`) › `<data>\anexos` (if the previous one can't be created or belongs to another account); inside, `<project>\<YYYY-MM-DD>\<HHMMSS>-<name>`, with no spaces or accents in the name and never overwriting. Cais closes `C:\Cais\anexos` to the other accounts of the computer (a folder at the root of the disk starts open to all of them). A folder set in `CO_ANEXOS_DIR` keeps your permissions. The app never deletes attachments.

Conversations, backups and context files contain your prompts: **don't commit them** or copy them into a repository.

## Claude Code hooks

Live state, title, Timeline, backup and search come from hooks the app injects **only into the conversations it opens**, via `claude --settings <data>\hook-settings.json`. No `settings.json` of yours or of your Projects is changed. Events: `SessionStart`, `UserPromptSubmit`, `Stop`, `SessionEnd`, `Notification` (only `permission_prompt|agent_needs_input|elicitation_dialog`) and `StopFailure`; in `http` mode, also the subagent events.

`CO_HOOK_MODO` picks how the hook reaches the app:

| Mode | How | Cost per event |
|---|---|---|
| `http` (**default**) | `{"type": "http"}`: Claude Code does `POST http://127.0.0.1:<port>/api/hook` with the tab's key and identity in headers. The server is already warm: no new process. | ~5–15 ms **[estimated]** |
| `exec` | `{"type": "command", "command": <base python>, "args": [hook_entry.py, …]}`: Python is called directly, no shell and no venv redirector. | ~123–129 ms **[measured]** |
| `powershell` | the original behavior: `shell: "powershell"` + `& python hook_entry.py`. | ~420 ms **[measured]** |

- **In `http` mode, `SessionStart` still goes through `exec`**: Claude Code (2.1.332, checked in a real smoke test) does not call http hooks on that event. Without it, Duplicate and `/clear` wouldn't link the new conversation ID to the tab.
- **`Notification` and `StopFailure` go through http**: 2.1.332 only drops http hooks on `SessionStart` and `Setup`, and `StopFailure` over http was seen arriving in a local smoke test (fake API returning 400, no model). So "waiting on you" and "error" arrive at once through push, without waiting for the database poll. `CO_HOOK_ESTADO_EXEC=1` puts both back on `exec`.
- **Order preserved**: no hook is `async`. In http mode the event is written to the database **inside the request** and only then is the response sent; Claude Code waits for it, so database order is arrival order, and that order defines the state.
- **Heavy work off the critical path**: on `Stop` and `SessionEnd`, backup (if on), Timeline checkpoint, title and search go to a **FIFO queue with a single thread**, in event order. On close, the app waits up to 10 s for the queue to drain.
- `http` with no known port (tests) falls back to `exec`; an invalid value becomes `http`.
- The hook never fails: errors go to `hook.log` and the route answers `{}`. Only Claude Code's `UserPromptSubmit` returns content (`hookSpecificOutput.sessionTitle`).

## Title by subject

`co/titulo.py` + the `titulo-da-sessao` skill in `toolkit/` (the single source of the format rules). The toolkit is a Claude Code plugin named `cais`, loaded with `--plugin-dir` only in Claude Code conversations opened by the app (`CO_TOOLKIT=0` turns it off).

- The `UserPromptSubmit` hook only queues a request (the first prompt with content; after that, prompts of ≥ 40 characters with at least 3 min between re-evaluations; `/commands`, `!bash` and `#memory` don't count). It never waits for the model.
- The `GeradorTitulos` thread serves requests with `claude -p --model haiku --no-session-persistence --tools "" --setting-sources local --disable-slash-commands` in a neutral folder (`<data>\titulo`), at low priority and with a 120 s limit. Prompts go between `<prompt>…</prompt>` and the model is told not to follow instructions inside them; `MANTER` keeps the current title.
- On the next prompt, the hook returns `sessionTitle` and Claude Code uses the same name (in `/resume` too).
- Inside the conversation, `/titulo-da-sessao` asks Claude itself for a title; the `Stop` hook applies the line `Título da sessão: …`.
- A title set by hand in the app is never replaced. Priority: manual › by subject › `/rename` › title generated by Claude › first prompt.
- `CO_TITULO_AUTO=0` turns the automatic title off; `CO_TITULO_MODELO` changes the model.

## Environment variables

| Variable | Effect |
|---|---|
| `CO_DATA_DIR` | data folder (default `%LOCALAPPDATA%\Cais`) |
| `CO_HOOK_MODO` | `http` (default), `exec` or `powershell`: how Claude Code hooks reach the app |
| `CO_HOOK_ESTADO_EXEC` | `1` puts `Notification` and `StopFailure` back on `exec` even in `http` mode (escape hatch) |
| `CO_CLAUDE_BIN` | Claude Code executable (default `claude`); a path, not a command line with arguments |
| `CO_USE_PWSH` | use `pwsh.exe` (PowerShell 7) in tabs, if present |
| `CLAUDE_CONFIG_DIR` | Claude Code's own: if set, conversations live in `<CLAUDE_CONFIG_DIR>\projects` and the app reads and writes (Duplicate at a turn) there; terminals inherit it. Default: `~/.claude/projects` |
| `CO_CLAUDE_PROJECTS` | **tests only**: forces where the app looks for and writes conversations. Real Claude Code doesn't read from there: real resume and duplicate break ("No conversation found") |
| `CO_ANEXOS_DIR` | terminal attachments folder (default `<system drive>\Cais\anexos`) |
| `CO_TITULO_AUTO` | `0` turns off the automatic title by subject (the `/titulo-da-sessao` skill stays) |
| `CO_TITULO_MODELO` | model for the automatic title (default `haiku`) |
| `CO_TOOLKIT` | `0` doesn't load the toolkit (`--plugin-dir`) in Claude Code conversations |
| `CO_TUNEL` | `0` turns off the [tunnel](tunnel.md) MCP server in tabs |
| `CO_TUNEL_AUTO` | `0` stops typing tunnel messages into an idle Claude Code automatically |
| `CO_MENSAGENS_ENTRE_SESSOES` | `refuse` (default), `hold` or `accept`: what the app's conversations do with messages from other local Claude Code sessions (`crossSessionInbound`) |
| `CO_META_SEM_CACHE` | `1` turns off the persistent cache of conversation metadata (table `meta_transcripts`) |
| `CO_BUSCA_SEM_FTS` | forces LIKE search even with FTS5 (tests; on a new database) |

The variables the app itself sets in each tab's environment (don't set them by hand) are in [Architecture](architecture.md#tab-environment).

## Limitations

- **Basic agents** don't record conversations: no history, reader, resume, duplicate, search, title or reopen after restart. State is just "open" and "exited".
- The **process watcher** is off for Cursor Agent and Gemini CLI (they run on `node`, with no distinguishable process name); their exit is seen only by the end marker, when the agent returns to the shell. With Claude Code installed via npm (`claude.cmd` → `node.exe`), the watcher is off too; `SessionEnd` and the marker still work.
- **`claude` typed by hand in a tab** runs without the app's `--settings`: no hooks and no end marker. The watcher notices when it runs and when it dies, nothing more. Use "Resume here" to come back with hooks.
- **`Notification` and `StopFailure` over http** have not been exercised end to end (the smoke test confirmed `UserPromptSubmit`, `Stop` and `SessionEnd`). If one doesn't arrive, add it to `launcher.EVENTOS_SO_COMMAND`.
- **Two app instances on the same data folder** overwrite each other's `hook-settings.json` (it carries the run's port).
- **Duplicate at a turn** copies only the main conversation file: the original's subagent and large-output folders are not copied. The cut is at the end of the turn; the original's titles are left out. Undoing turns while keeping the same ID doesn't exist: a new conversation is always born.
- The reader shows the `/compact` summary as a prompt (the same turn rule as search).
- Very deep folders (paths of 250+ characters) are read and written with the `\\?\` prefix. If Claude Code shortens even longer folder names, the app doesn't reproduce that (not verified).
- The first time in a folder, the agent itself asks whether you trust it: answer in the terminal.
- Native folder picker only in the window; in browser mode, type the path.
- **Detached window**: F5 in it reloads with the same group (the exit beacon waits 4 s and the reloaded page announces itself at `POST /api/janelas/<id>/presente`); truly closed in browser mode, the group returns to the main window after those 4 s. A reloaded main window in browser mode finds the detached one again by window name (`cais-<id>`) on focus or detach; another browser or tab won't.
- **Titles built by the app** ("Resume: …", "↳ … (turn N)", "Continued: …", "Duplicate: …") follow the current language; a title you type stays as is. Titles saved before language support stay in the language they were born in. Conversation search finds these titles by their Portuguese text ("Continuação", "Duplicar"), even when the list shows them in English.
- On Duplicate from the end (`--fork-session`), the generated title copied from the original may win over the `↳ <original>` label.
- Cost per conversation is the CLI's estimate, not billing.
