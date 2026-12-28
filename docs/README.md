# Cais documentation

One page per feature: what it is, why it exists, how to use it and its limits. Installing, history, Topics and search are in the [User guide](user-guide.md); the project overview is in the [main README](../README.md).

![Cais overview](img/visao-geral.gif)

## Features

| Page | In one line |
|---|---|
| [Overview](overview.md) | one window for every agent conversation, each in a tab with a real terminal |
| [Tab states](tab-states.md) | `WAIT`, `ACTIVE`, `AGENTS`, `READY`…: whoever needs you shows up first |
| [Tower mode](tower.md) | every tab on one screen: what waits for you, a timeline, topic cards, and answering without switching tabs |
| [Tabs, groups and grid](tabs-and-groups.md) | up to six terminals side by side, in groups with their own layout |
| [Message box](composer.md) | the text box of Chat mode: history, @file, snippets, queue, send to several tabs |
| [Command palette](command-palette.md) | Ctrl+K: any Project, tab, conversation or action by name |
| [Bordo](bordo.md) | the side panel: now, subagents, recap, files, attachments, context and cost |
| [Check against git](git-check.md) | read-only git, on demand: what the agent changed and what changed outside it |
| [Tunnel between tabs](tunnel.md) | agents in different tabs messaging each other, without you as the messenger |
| [OpenBot team](openbot.md) | Ctrl+Shift+O: the OpenBot agents as a team of little bots, with live state, requests and a chat |
| [Detached window](detached-window.md) | a group in its own window, on a second monitor |
| [Pick up where you left off](restore-session.md) | on launch, tabs, groups, active tab and Bordo come back by themselves |
| [Voice commands](voice.md) | hold F9 and speak; local transcription, no LLM (Portuguese only) |
| [Preferences, theme and language](preferences.md) | light or dark, English or Portuguese, sounds, voice and tunnel |
| [Splash screen](splash.md) | the opening screen while the app starts |
| [Notifications and sounds](notifications.md) | flash, badge, Windows toast and sound when you're not looking |
| [`cais://` protocol](protocol.md) | a toast click takes you to the right tab; how to register and remove it |

## Reference

| Page | Contents |
|---|---|
| [User guide](user-guide.md) | first steps, history, Topics, search, shortcuts, troubleshooting |
| [Technical details](technical-details.md) | agents, data folder, hooks, title by subject, `CO_*` variables, limitations |
| [Architecture](architecture.md) | how it works, security, internal names, API, database, modules, performance notes |
| [Cais and security software](security-software.md) | what runs on the machine, network, files, what to do if an antivirus blocks it |
| [Building from source](building.md) | requirements, setup, tests, optional launchers, packaging |

In these pages, `<data>` is the Cais data folder: `%LOCALAPPDATA%\Cais`, or the folder in `CO_DATA_DIR`.

## About the captures

The GIFs were recorded with the real app, running from source, with fictional data (Projects `loja-online`, `api-pagamentos` and `app-mobile`) and the **Portuguese UI**, so state codes appear as `ATIVO`, `AGUARDA`, `SUBAG`, `PRONTO` (in English: `ACTIVE`, `WAIT`, `AGENTS`, `READY`).

- **Demo agent.** The "Claude" tabs run a scripted agent, labeled "demo agent" on screen, not the real Claude Code. It sends real hooks, writes the conversation in the real format and edits real files in a fictional repository. So states, Bordo, Crew, tunnel and git come from the real server.
- **Masked paths.** The beginning of paths was replaced in the page with `D:\dev` (Projects) and `D:\cais-dados` (data). The mouse cursor was drawn on top.
- **Timing.** Waits were cut and playback sped up evenly to fit in 12 s or less. The [splash screen](splash.md) is in real time.
- **Voice.** With no microphone during recording, the voice server's responses were simulated in the page; the screen, indicators, preview, command parser and the send to the tab are real.
- **Detached window.** Shows browser mode (a pop-up window), not the native window.
- **Pick up where you left off.** The "close" was a forced server shutdown, not a normal close.
- Not captured: the `(N)` in the window title (the page has no title bar), Windows toasts and the `cais://` protocol.
