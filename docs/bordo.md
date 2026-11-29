# Bordo

![Bordo following a conversation: Now, Crew, Recap, Files, Attachments and cost](img/bordo.gif)

## What it is

**Bordo** ("on board") is the panel to the right of the terminal. It follows the active tab (or the focused panel of the grid) and shows what matters in that conversation, without opening the reader or scrolling the terminal.

## Why

To answer at a glance "what is this agent doing, what has it changed and how much did it cost?", even when the terminal output scrolled far away.

## How to use it

Open it with the **Bordo** button next to **Go to…**, with **Ctrl+Shift+E**, with the files button on the tab card or from the palette ("Bordo: show" / "Bordo: hide"). Drag its left edge to resize it (280 to 440 px). **Esc** returns focus to the terminal.

Sections, top to bottom:

| Section | What it shows |
|---|---|
| **Now** | the state and for how long; the full request when the tab is waiting on you (with **Go to the terminal**); the last action while the agent works; the start of the last reply; your last prompt |
| **Group** | when the tab is in a group, one line per tab with its state; a click goes to that tab |
| **Crew** | running subagents, background commands and the invocation history |
| **Recap** | the last turns ("prompt → reply · files · commands") and, when Claude Code wrote them, its own recap and the compaction summary |
| **Files** | what the agent edited or created, **this turn** or **in the conversation**, with +/−. A click shows the diff against the last commit; the button next to it opens VS Code. **also in:** marks a file that another open tab of the same Project also edited |
| **Check against git** | see [Check against git](git-check.md) |
| **Attachments** | images and files you sent to the conversation, with thumbnails: **paste again**, **open with the default app**, show in folder |
| **Context and cost** | how much of the context window the last reply used (~), estimated cost, model and compactions |
| **Tunnel** | the tab's channels; a click opens the Tunnel view (**Ctrl+Shift+U**) |

## Details and limits

- Everything comes from the conversation file Claude Code writes (`co/bordo.py`, one incremental pass). **No model is called** to build the Recap or any other section.
- Files changed by commands (Bash) don't show in Files. They show in [Check against git](git-check.md).
- "~" on +/− means an estimate: a Write that may have rewritten an existing file, or an Edit that replaced every occurrence.
- Cost is the CLI's estimate, not billing.
- Codex, Cursor, Gemini and the Terminal show what they can: state, attachments, tunnel and Check against git, without telling apart what the agent did.

## Security

- **Open with the default app** has three levels, decided by the server from the file's real name. Common documents and images open directly. Web pages, svg, zip and similar ask for confirmation. Executables, scripts, shortcuts and installers never open: use "Show in folder".
- The diff is only served for files that **this tab's** agent edited and that are inside the repository of the tab's folder.
