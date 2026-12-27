# Bordo

![Bordo following a conversation: Now, Crew, Recap, Files, Attachments and cost](img/bordo.gif)

## What it is

**Bordo** ("on board") is the panel to the right of the terminal. It follows the active tab (or the focused panel of the grid) and shows what matters in that conversation, without opening the reader or scrolling the terminal.

## Why

To answer at a glance "what is this agent doing, what has it changed and how much did it cost?", even when the terminal output scrolled far away.

## How to use it

Open it with the **Panel** button next to **Go to…**, with **Ctrl+Shift+E**, with the files button on the tab card or from the palette ("Panel: show" / "Panel: hide"). The tabs at the top of the panel switch between **Bordo**, [**Tower**](tower.md#next-to-the-conversation) (topics, replies and controls of this conversation) and [**Tunnel**](tunnel.md). The panel reopens on the view you left. Drag its left edge to resize it (280 to 440 px). **Esc** returns focus to the terminal.

Sections, top to bottom:

| Section | What it shows |
|---|---|
| **Now** | the state and for how long; the full request when the tab is waiting on you (with **Go to the terminal**); the last action while the agent works; the start of the last reply; your last prompt |
| **OpenBot** | with the [OpenBot integration](openbot.md) on: which bot is acting on this tab right now and what it is doing, a box to **call** a bot about this tab, the calls in both directions with their answers, and what bots did here before |
| **Group** | when the tab is in a group, one line per tab with its state; a click goes to that tab |
| **Crew** | running subagents, background commands and the invocation history |
| **Recap** | the last turns ("prompt → reply · files · commands") and, when Claude Code wrote them, its own recap and the compaction summary |
| **Evidence** | the tests, checks and builds the agent ran, with pass/fail read from the output, and a warning when files changed after the last one that passed |
| **Files** | what the agent edited or created, **this turn** or **in the conversation**, with +/−. A click shows the diff against the last commit; the button next to it opens VS Code. **also in:** marks a file that another open tab of the same Project also edited |
| **Check against git** | see [Check against git](git-check.md) |
| **Attachments** | images and files you sent to the conversation, with thumbnails: **paste again**, **open with the default app**, show in folder |
| **Context and cost** | how much of the context window the last reply used (~), estimated cost, model and compactions |
| **Tunnel** | the tab's channels; a click opens the Tunnel view (**Ctrl+Shift+U**) |

## Details and limits

- Everything comes from the conversation file Claude Code writes (`co/bordo.py`, one incremental pass). **No model is called** to build the Recap or any other section.
- Commands Cais couldn't classify (your own script, something in the background) are listed under the evidence: there may be a test there, with a result nobody checked.
- Evidence never guesses: when the output was cut by a pipe or has no clear result, it says so. A pass that happened before the last edit is marked as such.
- Files changed by commands (Bash) don't show in Files. They show in [Check against git](git-check.md).
- "~" on +/− means an estimate: a Write that may have rewritten an existing file, or an Edit that replaced every occurrence.
- Cost is the CLI's estimate, not billing.
- Codex, Cursor, Gemini and the Terminal show what they can: state, attachments, tunnel and Check against git, without telling apart what the agent did.

## Security

- **Open with the default app** has three levels, decided by the server from the file's real name. Common documents and images open directly. Web pages, svg, zip and similar ask for confirmation. Executables, scripts, shortcuts and installers never open: use "Show in folder".
- The diff is only served for files that **this tab's** agent edited and that are inside the repository of the tab's folder.
