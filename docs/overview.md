# Overview

![From a Project's Home to three conversations in parallel](img/visao-geral.gif)

## What it is

Cais is one window for all your conversations with terminal AI agents (Claude Code, Codex CLI, Cursor Agent, Gemini CLI or a command of your own). Each conversation runs in a **tab** with a real terminal, already in the **Project** folder. The sidebar lists **Departures**, one row per tab, most urgent first.

## Why

If you run several agents at once, you waste time switching windows to find out which one finished, which one is stuck waiting for a permission and which one is still working. In Cais you see it at a glance: each tab's state shows on the tab, in Departures and on the card above the terminal.

## How to use it

1. Register a Project: the **＋** button in the sidebar, with a name and a folder.
2. Click the Project in the sidebar and, on its page, click **New conversation** or press **Ctrl+T**. The **▾** arrow picks another agent; **Ctrl+Shift+T** opens the same choice, also from inside the terminal.
3. Type your request in the tab's terminal, as you would outside Cais.
4. Follow along in Departures: `ACTIVE` (working), `WAIT` (needs you), `READY` (finished) and the other [states](tab-states.md).
5. Switch tabs with **Ctrl+Tab** / **Ctrl+Shift+Tab** (next or previous group, or loose tab), with the arrow keys and Enter in Departures, or with the [command palette](command-palette.md) (**Ctrl+K**). **Alt+0** goes back to Home.

## Home

The **Home** tab (**Alt+0**) covers every Project at once, in this order:

- **Waiting for you**: permissions, questions, errors and turns that were cut, each with the question itself. **Reply** opens the [Tower](tower.md), where the buttons to reply are; **Go to tab** goes to the terminal. It is the same list the Tower shows.
- **Finished**: tabs that finished and you have not looked at yet, with the start of the last answer. Opening Home does not mark them as seen.
- **Working**: your last request and what the agent is doing now.
- **Recent**: the last conversations of all Projects, by the time of their last message, including the ones started outside Cais, with your last request (or who made it) and how it ended. Open tabs are not repeated here, and one Project takes at most half of the list when there are others. **Resume** opens a tab; **Read** shows the conversation without starting the agent.

A section with nothing in it does not show. Click a Project in the sidebar for its page, with the full list of conversations and Topics; **← Home** goes back.

## Details and limits

- Claude Code is the **full** agent: live state, history, Resume, Duplicate, search and backup. The others are **basic**: Cais opens the agent in the folder and knows when it exited. The full table is in [Technical details](technical-details.md#full-vs-basic).
- History, Topics, the conversation reader and search are in the [User guide](user-guide.md).
- The subagent shown in the GIF while the tab is `ACTIVE` also appears in Departures and on the tab card (see the Crew section of [Bordo](bordo.md)).
- The GIFs were recorded with the Portuguese UI, so state codes show as `ATIVO`, `AGUARDA`, `SUBAG`, `PRONTO`…

See also: [Tabs and groups](tabs-and-groups.md) · [Tab states](tab-states.md) · [Bordo](bordo.md)
