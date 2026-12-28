# Cais user guide

> Where your AI agents dock.

Cais is a Windows desktop app that organizes, in one window, the conversations you have with terminal AI agents while you develop:

- **opens conversations** with the agent you choose (Claude Code, Codex CLI, Cursor Agent, Gemini CLI or a command of your own), each in a tab with a real terminal, already in the Project folder — many tabs at once, across Projects;
- shows **each tab's state** (working, finished, needs you) and alerts you when a background tab needs attention;
- keeps each Project's **history**, with a conversation reader, Resume, Duplicate and a per-turn Timeline;
- **organizes conversations into Topics**, with drag and drop and a context menu;
- **searches** everything that was said;
- keeps a **backup** of every conversation.

Technical reference (agents, data, variables, limitations): [Technical details](technical-details.md). One page per feature: [Features](README.md).

## 1. Words the app uses

| Term | Meaning |
|---|---|
| **Project** | a name + a folder. It's where conversations are born. |
| **conversation** | a session with an AI agent, with a title, turns and a state. |
| **tab** | a terminal open in the window: a conversation with an agent, or a plain Terminal. |
| **agent** | the AI program running in the tab (Claude Code, Codex CLI…). |
| **Topic** | a group of conversations in a Project ("New login", "Queue incident"). |
| **Duplicate** | create a new conversation from another, from the end or from a turn; the original doesn't change. |
| **backup** | optional copy of each Claude Code conversation, taken every turn (**Preferences → Terminal → Keep a copy of conversations**, off by default); the app restores it if the agent deletes the original. |
| **Timeline** | a conversation's checkpoints, one per turn. Opens from **Go back to a point…**. |

## 2. Supported agents

| Agent | Level |
|---|---|
| **Claude Code** | **full** |
| Codex CLI | basic (+ working / done / approval) |
| Cursor Agent | basic |
| Gemini CLI | basic |
| Custom command (any CLI: `aider`, a script of yours…) | basic |

**Full** means the app knows what the agent is doing: the tab shows working, finished, needs you or error; the conversation goes into history, with reader, Resume, Duplicate, Timeline, search, title by subject, optional backup and reopen after restarting the app.

**Basic** means the app opens the agent in the Project folder, in a tab, and knows when it exited — that's it. The tab shows "open (basic state)" and, at the end, "{agent} exited — the terminal stays open". The conversation doesn't go into the app's history (the agent may keep its own). Codex also shows working / done / approval, read from its terminal.

## 3. Requirements

| What | For | How to check |
|---|---|---|
| Windows 10/11 with WebView2 (built into Windows 11 and Edge) | the app window and the embedded terminal (ConPTY) | — |
| At least one agent on the `PATH` | opening conversations | `claude --version`, `codex --version`, `cursor-agent --version`, `gemini --version` |
| Python 3.12 or newer on the `PATH` (`python` or `py`) | only when running from source | `python --version` |

Nothing else is needed. `git` is **optional**: only Bordo's **Check against git** uses it, and only when you click (read-only: `status`, `diff`, `log`). Without it, that section says so and everything else works the same.

## 4. Install and open

- **Installer:** download `Cais-Setup-2.2.19.exe` from [GitHub Releases](https://github.com/antufelipe/cais/releases/latest) and run it. It installs for your user only (no admin), brings its own Python, and offers a desktop icon and the `cais://` registration. No Python install is needed.
- **From source:** clone the repository and follow [Building from source](building.md). For everyday use from source, double-click `Iniciar-Cais.cmd` in the repository root: the first time it creates `.venv` and installs the dependencies, then it just opens the app, with no console. It warns if it finds no known agent on the `PATH`.

**Shortcut and toast click.** `.\Iniciar-Cais.cmd --atalho` creates a "Cais" desktop shortcut and registers the `cais://` protocol for your user only (`HKCU\Software\Classes\cais`, no admin): that's what makes a click on a Windows toast open the right tab. To undo: `.\Iniciar-Cais.cmd --remover-protocolo` (removes just that registration and doesn't open the app). If you move the app folder, run `--atalho` again.

The app listens only on `127.0.0.1` and requires a token generated at every start; closing the window stops the server and asks each agent to exit before closing its terminal.

## 5. First steps

1. **Register a Project**: the **＋** button in the sidebar → name + folder (**Choose…** opens the folder picker; in browser mode, type the absolute path). Want **several Projects under one folder** (e.g. everything in `C:\Projects`)? Turn on **Create a subfolder named after the Project**: the "Shop" Project lives in `C:\Projects\Shop`, "Site" in `C:\Projects\Site`, and each has its own conversations. If you pick a folder that already belongs to another Project, the option comes on; renaming the Project later doesn't move the folder.
2. **Choose the default agent (optional)**: in the same dialog, **Default agent** sets what **New conversation** and **Ctrl+T** open in this Project. Empty = the last agent you opened.
3. **Open a conversation**: **New conversation** (or **Ctrl+T**) opens the default agent. The **▾** arrow next to it lists every agent: those not on the `PATH` show disabled as "not found", basic ones carry a "basic" badge. At the end of the list are **Terminal** (a plain terminal in the Project folder) and **Custom command…**. The **+** in the tab strip and the Project menu in the sidebar offer the same list. The first time in a folder, the agent itself asks whether you trust it — answer in the terminal.
4. **Work as usual**: the terminal is real. Ctrl+C with a selection copies; without one, it interrupts. **Ctrl+V**, Ctrl+Shift+V or Shift+Insert paste — including multi-line text, which goes into the prompt without sending. With **files copied in Explorer** or a copied **image** (a screenshot), Ctrl+V attaches: the app saves the file under `C:\Cais\anexos\<project>\<date>\` and pastes the path into the prompt, and the agent reads it from there (Claude Code attaches an image as `[Image #1]`). You can also **drag files** from Explorer onto the tab.
5. **Close the tab** with ✕ (or Ctrl+W outside the terminal): the app asks the agent to exit and closes the terminal.

Every tab, row and menu item shows the **agent badge** (a colored monogram: Cl, Cx, Cu, Gm, or the custom command's initials).

When the agent ends inside the tab (you typed `/exit`, it failed or "couldn't find the conversation"), the banner **"{agent} exited — the terminal stays open"** appears. For Claude Code it offers **Resume here**, which goes back to the same conversation in the same terminal.

### Custom command

**New conversation ▾ → Custom command…** opens a dialog with **name** and **command** (e.g. "Aider", `aider --model sonnet`). **Save and open** saves it and opens the conversation; saved ones show in the agent list and can be **edited**, **removed** or **opened** from the same dialog. A custom command is always basic.

## 6. Conversation history

The Project panel lists conversations — those opened by the app and those started outside it (marked **external**) — with title, origin, last activity, turns and status (working, finished, waiting on you, error, ended). Each row shows the agent, branch, model, +/− lines and the cost estimated by the CLI, when the conversation file has that information.

Actions appear according to what the agent allows (all of them work for Claude Code):

| Action | How |
|---|---|
| **Read the conversation** without opening the agent | click or Enter on the row (eye icon). The reader shows prompts and replies by turn, with search (Ctrl+F), copy message and copy the conversation as Markdown |
| **Resume** where it stopped | **Resume** button |
| **Duplicate** (new conversation from this one) | **Duplicate** button/menu |
| **Duplicate from a turn** | in the reader, on the turn header, or in **Go back to a point… → Duplicate up to here** |
| **Read up to a turn** | **Go back to a point… → Read up to here** |
| **Rename** | F2, double-click the title or menu → Rename (empty returns to the automatic title) |
| **Archive** | menu → Archive; **Show archived** brings it back |
| **Resume last** | button in the Project header |

Every Claude Code conversation opened by the app gets a Timeline checkpoint per turn. Claude Code deletes old conversations by itself: to keep them, turn on **Preferences → Terminal → Keep a copy of conversations** (off by default). Then each conversation is also copied every turn, and the app restores the copy before resuming if the original is gone. The copy made at the end of a turn may still miss the last answer; it catches up on the next turn or when you close the tab. Turning it off stops the copies and keeps the ones already made.

## 7. Topics

Topics organize a Project's conversations by subject:

- **Create**: **New Topic** button, conversation menu → **Move to ▸ New Topic…**, or **New Topic from selection…**.
- **Move**: drag one or more conversations onto the Topic (or onto "No Topic"); or menu → **Move to ▸**.
- **Multi-select**: Ctrl+click, Shift+click (range), Ctrl+A, Esc clears — the action bar appears at the bottom.
- **Topic menu** (right-click the header): rename, color, collapse, reorder, **New conversation in this Topic** (born in the Topic), **Continue topic…** and delete (its conversations go back to "No Topic").
- **Continue topic**: writes a summary of the Topic's conversations and opens a new Claude Code conversation with that context — "merge the conversations into one" without touching the originals.
- **Undo**: Ctrl+Z undoes move, archive and delete Topic (stack of the last 20 actions); Ctrl+Shift+Z / Ctrl+Y redoes.

## 8. Search

**Ctrl+Shift+F** (works inside the terminal too) searches prompts and replies of every Claude Code conversation — in the current Project or all of them. Enter opens the reader at the matching turn; Shift+Enter goes to the tab or resumes the conversation.

## 9. Tabs and live state

**Title by subject.** The tab name (and the conversation's, in history and in Claude Code itself) is a short title of the subject, generated a few seconds after the first prompt — a rambling first prompt with typos becomes a clean title such as **Coupon support at checkout (validation and discount rules)**. If the subject changes mid-conversation, the title follows. To ask for a title right away, type `/titulo-da-sessao` in Claude Code. A name you give with F2 is never replaced. To turn the automatic title off: `CO_TITULO_AUTO=0`.

Each full-agent tab shows what's going on:

| Indicator | Meaning |
|---|---|
| spinning | the agent is working |
| "unseen" mark | finished while you were on another tab |
| pulsing amber | **needs you** (permission prompt or question) |
| red | error |
| gray | the agent exited or the terminal closed |

Basic-agent tabs show the **basic state** badge: they stay "open" until the agent exits. The state codes are explained in [Tab states](tab-states.md).

The window title shows `(N)` with the tabs that need you, and the sidebar highlights the matching Project. With the app out of focus, a tab that needs you flashes the taskbar button and shows a Windows toast; **clicking the toast brings Cais forward on the tab that called** (in a grouped toast, the first one), as long as the `cais://` protocol is registered (section 4). **On launch, Cais picks up where you left off** (Preferences → "On launch, pick up where I left off", on by default): see [Pick up where you left off](restore-session.md).

### Bordo (the panel on the right)

**Ctrl+Shift+E** (or the files button on the tab card) opens **Bordo**: a panel that follows the active tab (or the focused grid panel) and answers what matters in that conversation without opening the reader or scrolling the terminal — Now, Crew, Recap, Group, Files, Check against git, Attachments, Context and cost, Tunnel. Details in [Bordo](bordo.md) and [Check against git](git-check.md).

The tabs at the top of the panel switch to **Tower**, with the topics, replies and controls of the open conversation ([Tower mode](tower.md#next-to-the-conversation)), and to **Tunnel**.

### Tunnel

Agents in different tabs can message each other through the tunnel; a tab group is a channel automatically. **Ctrl+Shift+U** opens the Tunnel view. See [Tunnel](tunnel.md).

### Voice (spoken commands)

Off by default; Portuguese only. Turn it on in **Preferences › Voice › Voice commands**, then hold **F9**, speak and release. Everything runs on your PC, with no LLM. See [Voice commands](voice.md).

## 10. Shortcuts

| Shortcut | Action |
|---|---|
| Ctrl+T | new conversation in the current Project, with its default agent (or the last one used) |
| Ctrl+W | close the current tab (outside the terminal) |
| Ctrl+K | **Go to…** palette: Project, tab, conversation or action |
| Ctrl+Tab / Ctrl+Shift+Tab | next / previous group (or loose tab) |
| Ctrl+Shift+T | new conversation choosing the agent, also from inside the terminal |
| Ctrl+Shift+W / K | same as Ctrl+W / Ctrl+K, also from inside the terminal |
| Alt+Shift+← / → | move the tab |
| Ctrl+Shift+F | search all conversations |
| Ctrl+Shift+L | open/close **Tower** mode: every tab on one screen ([details](tower.md)) |
| Ctrl+Shift+M | turn the tab's Chat mode, with its message box, on or off ([details](composer.md)) |
| Ctrl+Shift+O | open/close the **OpenBot team** ([details](openbot.md)) |
| Ctrl+Shift+E | show/hide the **panel** to the right of the tab (Bordo, Tower and Tunnel) |
| Ctrl+Shift+U | open Bordo in the **Tunnel** view |
| Ctrl+Shift+A | next tab waiting on you |
| Ctrl+Shift+D | detach the group to its own window / bring it back |
| F2 | rename the focused conversation or Topic |
| Ctrl+Z / Ctrl+Shift+Z | undo / redo |
| Shift+F10 | context menu of the focused row |
| Ctrl+V / Ctrl+Shift+V / Shift+Insert | paste into the terminal (multi-line text or image) |
| Esc | close dialog, menu or panel |
| F9 (hold) | with voice on: speak while holding, release to send (configurable key) |

Inside the terminal, Ctrl+C, Ctrl+R, Ctrl+T, Ctrl+K and Esc belong to the agent or the terminal. The full list is in the app, under **Shortcuts** (sidebar footer).

## 11. Where data lives

Everything stays **outside your repositories**, in `%LOCALAPPDATA%\Cais` (to change it, set `CO_DATA_DIR`): the database (`centro.db`), the conversation copies if you turned them on (`sessoes\`), "Continue topic" summaries and, if you turned voice on, its packages and model (`voz\`; delete the folder to free the space). Attachments go to `C:\Cais\anexos` (on your system drive) by default. Conversations contain your prompts — don't commit or copy that folder into a repository.

The app doesn't change any `settings.json` of yours or of your Projects: the hooks that follow Claude Code conversations go only into the conversations it opens (`claude --settings`). By default they reach the app over local HTTP, without starting a process per event (`CO_HOOK_MODO=exec` or `powershell` change that; see [Technical details](technical-details.md#claude-code-hooks)).

Claude Code conversations opened by the app are **isolated from each other**: Claude Code lets local sessions message each other, and the app sets its sessions to refuse messages from other sessions. To change it, set `CO_MENSAGENS_ENTRE_SESSOES` to `hold` (holds them for you to review) or `accept` (back to Claude Code's behavior). It applies to tabs opened after restarting the app. (This is unrelated to the Cais [tunnel](tunnel.md), which has its own channels.)

To start from scratch, close the app and delete `%LOCALAPPDATA%\Cais`.

## 12. Troubleshooting

| Symptom | What to do |
|---|---|
| The agent shows as "not found" in the menu | it's not on the app's `PATH`: check `<command> --version` in a new PowerShell and restart the app. For Claude Code installed elsewhere, set `CO_CLAUDE_BIN` to its path |
| The tab opens the terminal but the agent doesn't show | run the agent command by hand in the tab's terminal to see the error; for a custom command, check it under **Custom command… → Edit** |
| A Cursor or Gemini tab doesn't show "working" | expected: those agents are basic (see section 2) |
| The antivirus blocks or closes Cais | don't turn it off: see [Cais and security software](security-software.md), written for you and for the IT team |
| Resume says "No conversation found" | the conversation was opened under another Claude Code account or config folder; check `CLAUDE_CONFIG_DIR` |
| The Claude Code tab doesn't change state | look at `%LOCALAPPDATA%\Cais\hook.log`; as a test, restart the app with `CO_HOOK_MODO=exec` |
| Blank window | open in browser mode and look at the console (F12); check that WebView2 is installed |
| The tab keeps the start of the prompt as its name | the title by subject takes a few seconds (more on a loaded machine); see `%LOCALAPPDATA%\Cais\titulo.log` — every attempt is logged |
| The attachment went to another folder | without permission to create `C:\Cais`, the app uses `%LOCALAPPDATA%\Cais\anexos`; to choose, set `CO_ANEXOS_DIR`. The attachment notice has "Show in folder" |
| Paste does nothing | the clipboard has no text or image (the app tells you); if it's text from an app with its own format, copy it again as text |
| Clicking the Windows toast doesn't open the tab | the `cais://` protocol isn't registered or points to another folder: run `.\Iniciar-Cais.cmd --atalho` again. With Cais closed, the click just opens the app |
| A conversation runs in the background (`claude --bg`) | the tab opens it with `claude attach`, and its state comes from what Claude writes to disk. Closing the tab or Cais only detaches: the conversation keeps working. After Cais restarts, that conversation keeps the old address of the tunnel: `pares`, `enviar` and topic cards only work again in a new or resumed conversation |
| A tab says the server disconnected | the app reconnects by itself; if the server restarted, it restores the tabs (or offers to reopen them, with "pick up where I left off" off) |
