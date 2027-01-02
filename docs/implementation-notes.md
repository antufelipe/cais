# Implementation notes

How specific features behave inside, for people changing the code. The big picture is in [Architecture](architecture.md).

## Conversations and tabs

- **Live state per tab** (full agent): `trabalhando`, `concluido`, `aguardando_permissao`, `ocioso`, `erro`, `claude_saiu` or `encerrado` internally, with the notification text or the start of the last reply. "Needs you" applies **only** to `aguardando_permissao` and `erro` (counter in the window title and Project highlight in the sidebar); a finished, stopped or ended conversation stays neutral. The tab shows the real conversation title.
- **Optimistic "working"** (full agent only): when it sees Enter with text in an active tab, the front end marks it working; the first hook confirms or corrects, and with no hook in 15 s the tab goes back to its previous state. Basic agents don't get this.
- **Agent exited inside the tab**: the terminal is alive but the agent is gone. A banner says "{agent} exited — the terminal stays open" and, for Claude Code, offers **Resume here** (types `claude --resume <id> --settings …` into the same terminal).
- **Conversation reader**: prompts and replies by turn (turn = number of the human prompt), with tool calls summarized in one line (`Bash: dir`, `Edit: co/store.py`), paginated. Never shows tool output, internal messages, *thinking* or subagents. Reads the original file and falls back to the backup if it is gone.
- **Timeline**: each checkpoint carries the turn at its end, for "read up to here" and "duplicate up to here".
- **Duplicate at a turn**: writes a new conversation with the original's prefix up to the end of the chosen turn (new UUID on every line) into Claude Code's projects folder and opens `claude --resume <new>`. It is born `duplicated`, child of the original, in the same Topic, titled `↳ <original> (turn N)`. Works for external conversations too.
- **No duplicate Projects**: a folder already registered (case-insensitive, with trailing slash or `..`) answers 409 with the existing Project; relative paths are refused. Option to create a subfolder named after the Project (several Projects under one parent folder). Topic names are unique per Project, ignoring case and accents.
- **Full-text search** over prompts and replies of app and external conversations, with the term highlighted. SQLite FTS5 index (LIKE fallback), incremental, updated at the end of every turn; never indexes tool output or subagents.
- **Context per conversation**: branch, model, PR, cost estimated by the CLI and +/− lines, read from the conversation file itself (in the same incremental pass as the title). None of this runs `git`.
- **Title by subject**: the title says what the conversation is about and is made once per conversation (see [Title by subject](architecture.md#title-by-subject)).
- **Paste into the terminal**: Ctrl+V / Ctrl+Shift+V / Shift+Insert hand the text to xterm with *bracketed paste* (multi-line text goes into the prompt without sending). With no text and an image on the clipboard, it sends `^V` so the agent attaches it, as in Windows Terminal.
- **Attachments**: files copied in Explorer, a copied image (screenshot) or files dropped on the tab go to a folder on disk and **the path goes into the prompt** (Claude Code attaches an image by path as `[Image #N]`).
- **Pick up where you left off (startup)**: with the preference on (default), the tabs of the last run come back by themselves, in order: Claude Code with `--resume` (restoring the backup if needed; a tab that never got a prompt comes back as a new conversation; a conversation with prompts whose file wasn't found still tries `--resume`), Terminal in the same folder. Agents that can't resume (Codex, Cursor, Gemini, custom) come back **parked**: `GerenciadorTerminais.estacionar` puts a tab with no process in the list (`vivo: false`, `parada: true`), so the rest of the app treats it as an ended tab, and its row is the one of a normal tab, so it comes back parked again if nobody opens it. `POST /api/terminais/{tid}/abrir` starts the agent in the same `tid`, which keeps group, order, channels and window. Before 2.3.0 they were started again, empty, all at once. The front end asks for batches of 3 (`POST /api/restauracao/proximos`, cap 6) after the window shows; each row is resolved before opening (F5 or two calls never open twice; a failure becomes a notice and is not retried, except a Project folder missing at that moment, which postpones the tab to the next startup). The saved active tab comes in as soon as its batch arrives (the group shows at once and the grid fills with each batch), unless you already switched tabs. Groups are adopted (same row: name, layout, order, tunnel channel) and tabs go back to the same panels; manual channels swap the old tab for the new one. Active tab, Project and Bordo come from the `estado_ui` mirror on the server (the native window loses localStorage at every start). A group that was detached (flag kept on exit by `encerrando`) is detached again by the front end, native window only. Source: `terminais_abertos` (a crash comes back too); only the last run (plus the runs it didn't finish restoring, `restauracao_pendente`). Another live Cais on the same data folder (`instancia.json` with a live pid and a port accepting connections) turns automatic restore off for that startup (the banner stays). With the preference off (as it was at startup), the reopen banner for Claude Code conversations comes back, grouped by tab group; deciding it (reopen or "Not now") also discards the Terminals and agents of that run. A tab closed with ✕ does not come back.
- **Continue topic**: from a Topic, writes a condensed Markdown of its conversations (~60 KB, no tools) to `<data>\contexto\` and opens a new Claude Code conversation in the Topic, told to read that file and carry on.
- **Sessions isolated from each other**: Claude Code conversations opened by the app refuse messages from other local sessions (`crossSessionInbound: "refuse"`); configurable with `CO_MENSAGENS_ENTRE_SESSOES`.

## Chat mode

- **Live updates:** the server follows the conversation file and pushes only what is new over a WebSocket. A reply appears when each block finishes (Claude Code writes the file per block, not token by token). When you open the chat you see the last 12 turns. **Load earlier messages** pages back, and **Reader** opens the whole conversation.
- **Live, without polling in the page:** the server reads the session folder at most once a second and sends only the chips that changed, over the same chat WebSocket. When the subagent you are looking at changes, the page fetches only its new lines.
- **How the state is known:**
  - A workflow is done when Claude Code writes its final record.
  - A subagent is done when its metadata says it finished, or when its foreground call returns.
  - A background-task notice can also mark one as stopped or failed.
  - An interrupted agent counts as stopped.
  - Something with no end record and no activity for 30 minutes counts as stopped. A workflow killed together with Claude leaves no other trace.
  - When Claude exits in the tab, anything still marked as running shows as stopped.
- **While the chat is open,** Cais holds Claude's permission request (a `PermissionRequest` hook) and **Allow** / **Deny** go straight to Claude, with no key press. If nobody answers within 5 minutes, or you type in the terminal, or you close the chat, Cais lets go. Nothing is decided for you: the menu in the terminal decides, as usual.
- **Without the hook** (the request is no longer held, or the agent's state comes only from notifications), the buttons send the keys `1` (allow) and Esc (deny) to the terminal, as if you pressed them there.
- **Allow and don't ask again** shows only when Claude offered that option. It sends the key `2`.
- "Load earlier" pages by turns, but never reads more than 4 MB of the file at once: in a long run with few prompts a page may start in the middle of a turn.
- Preferences, snippets and history live in the Cais database (`/api/preferencias/compositor`). The queue lives in the database too. Drafts live only in the open window.

## Read-only git

[Check against git](bordo.md#check-against-git) follows these rules:

- Runs only when you click: never polling, never from a hook.
- Uses only read commands (`rev-parse`, `config --list`, `status`, `diff-index`, `log`), with `--no-optional-locks`, no pager, no external diff and no textconv. `diff-index` is used instead of `git diff` because the latter rewrites `.git/index`. Nothing is written to the repository.
- Each command is an argument list, never a shell line. Variables that would redirect git (`GIT_DIR`, `GIT_WORK_TREE`, `GIT_EXTERNAL_DIFF`…) are removed from the environment.
- The folder comes from the tab launch, never from the UI. The diff path must be relative, inside the repository and outside `.git`.
- Output is capped (2 MB and 500 entries per command) with a 5 s timeout per command.
- Only programs from your own git configuration (system or user level) are used, so Git LFS works as usual. Filters defined in the folder's configuration are not started: each one goes back to your own setting, or is left out, and then Bordo says that a filtered file may show as changed. The one exception is the standard `git-lfs` commands, as `git lfs install --local` writes them. Cais then asks git for the resulting configuration and, if a filter of the folder is still active or has a name that isn't valid UTF-8, it doesn't compare the folder and says so. This needs git 2.31 or newer; with an older one nothing is compared. The `@` list in the message box only asks git for file names (`ls-files`), which starts no filter, so it skips these checks and works with an older git. Submodules are compared only by the commit they point to, and an object missing from a partial clone is not downloaded.

## Known gaps

- **Basic agents** don't record conversations: no history, reader, resume, duplicate, search or title, and after a restart their tabs come back parked. State is just "open" and "exited".
- The **process watcher** is off for Cursor Agent and Gemini CLI (they run on `node`, with no distinguishable process name); their exit is seen only by the end marker, when the agent returns to the shell. With Claude Code installed via npm (`claude.cmd` → `node.exe`), the watcher is off too; `SessionEnd` and the marker still work.
- **`claude` typed by hand in a tab** runs without the app's `--settings`: no hooks and no end marker. The watcher notices when it runs and when it dies, nothing more. Use "Resume here" to come back with hooks.
- **`Notification` and `StopFailure` over http** have not been exercised end to end (the smoke test confirmed `UserPromptSubmit`, `Stop` and `SessionEnd`). If one doesn't arrive, add it to `launcher.EVENTOS_SO_COMMAND`.
- **Two app instances on the same data folder** overwrite each other's `hook-settings.json` (it carries the run's port).
- **Duplicate at a turn** copies only the main conversation file: the original's subagent and large-output folders are not copied. The cut is at the end of the turn; the original's titles are left out. Undoing turns while keeping the same ID doesn't exist: a new conversation is always born.
- The reader shows the `/compact` summary as a prompt (the same turn rule as search).
- Very deep folders (paths of 250+ characters) are read and written with the `\\?\` prefix. If Claude Code shortens even longer folder names, the app doesn't reproduce that (not verified).
- **Detached window**: F5 in it reloads with the same group (the exit beacon waits 4 s and the reloaded page announces itself at `POST /api/janelas/<id>/presente`); truly closed in browser mode, the group returns to the main window after those 4 s. A reloaded main window in browser mode finds the detached one again by window name (`cais-<id>`) on focus or detach; another browser or tab won't.
- **Titles built by the app** ("Resume: …", "↳ … (turn N)", "Continued: …", "Duplicate: …") follow the current language; a title you type stays as is. Titles saved before language support stay in the language they were born in. Conversation search finds these titles by their Portuguese text ("Continuação", "Duplicar"), even when the list shows them in English.
- On Duplicate from the end (`--fork-session`), the generated title copied from the original may win over the `↳ <original>` label.
