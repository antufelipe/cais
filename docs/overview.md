# Overview

![From a Project's Home to three conversations in parallel](img/visao-geral.gif)

## What it is

Cais is one window for all your conversations with terminal AI agents (Claude Code, Codex CLI, Cursor Agent, Gemini CLI or a command of your own). Each conversation runs in a **tab** with a real terminal, already in the **Project** folder. The sidebar lists **Departures**, one row per tab, most urgent first.

## Why

If you run several agents at once, you waste time switching windows to find out which one finished, which one is stuck waiting for a permission and which one is still working. In Cais you see it at a glance: each tab's state shows on the tab, in Departures and on the card above the terminal.

## How to use it

1. Register a Project: the **＋** button in the sidebar, with a name and a folder.
2. On the Project page (its **Home**), click **New conversation** or press **Ctrl+T**. The **▾** arrow picks another agent; **Ctrl+Shift+T** opens the same choice, also from inside the terminal.
3. Type your request in the tab's terminal, as you would outside Cais.
4. Follow along in Departures: `ACTIVE` (working), `WAIT` (needs you), `READY` (finished) and the other [states](tab-states.md).
5. Switch tabs with **Ctrl+Tab** / **Ctrl+Shift+Tab** (next or previous group, or loose tab), with the arrow keys and Enter in Departures, or with the [command palette](command-palette.md) (**Ctrl+K**). **Alt+0** goes back to Home.

## Details and limits

- Claude Code is the **full** agent: live state, history, Resume, Duplicate, search and backup. The others are **basic**: Cais opens the agent in the folder and knows when it exited. The full table is in [Technical details](technical-details.md#full-vs-basic).
- History, Topics, the conversation reader and search are in the [User guide](user-guide.md).
- The subagent shown in the GIF while the tab is `ACTIVE` also appears in Departures and on the tab card (see the Crew section of [Bordo](bordo.md)).
- The GIFs were recorded with the Portuguese UI, so state codes show as `ATIVO`, `AGUARDA`, `SUBAG`, `PRONTO`…

See also: [Tabs and groups](tabs-and-groups.md) · [Tab states](tab-states.md) · [Bordo](bordo.md)
