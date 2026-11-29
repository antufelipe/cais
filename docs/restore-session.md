# Pick up where you left off

![Cais closes and, on reopening, tabs, group, active tab and Bordo come back](img/restaurar-estado.gif)

## What it is

On launch, Cais reopens the tabs of the last run by itself, with their groups, layouts, the tab you were on, the selected Project and [Bordo](bordo.md) (open or closed, and its width).

## Why

Rebooting, updating the app or a crash no longer cost half an hour rebuilding your setup: conversations come back where they stopped, each in its panel.

## How to use it

- It is on by default. To change it: **Preferences › On launch, pick up where I left off**.
- On launch, tabs come back in small batches while the window is already visible, and a notice counts how many came back.
- With it off, startup shows a **Reopen** banner with the Claude Code conversations grouped by tab group (with **Reopen group**) and **Not now**.

## What comes back, and how

| Tab | How it comes back |
|---|---|
| Claude Code | with `--resume` on the same conversation (Cais restores the backup first if Claude Code deleted the original); a tab that never got a prompt comes back as a new conversation |
| Terminal | a new terminal in the same folder |
| Codex, Cursor, Gemini, custom command | reopened in the same folder, **without** resuming the conversation (they don't report a conversation ID); a discreet notice says so |

Groups come back with name, layout, order, panels and their [tunnel](tunnel.md) channel. A group that was in a [detached window](detached-window.md) opens detached again (native window only).

## Details and limits

- It works after a crash too: the state comes from what was already saved.
- A tab closed with ✕ doesn't come back.
- A tab that can't be opened (folder gone, agent removed) becomes a notice and doesn't block the others. If the Project folder doesn't exist at that moment, the tab waits for the next startup.
- Only the last run comes back (plus the tabs it didn't get to restore).
- With another Cais open on the same data folder, automatic restore is off for that startup (the Reopen banner shows instead), so tabs don't open twice.

## Privacy

Restore uses only the local Cais database, in the data folder. The native window loses browser storage at every start, so the active tab, Project and Bordo are mirrored on the local server. Nothing leaves your machine.
