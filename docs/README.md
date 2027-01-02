# Cais documentation

New here? Start with [Getting started](getting-started.md). It takes you from the installer to your first conversation.

These pages describe Cais on Windows. On a Mac, where the package is still 2.3.0, read [Cais on macOS](macos.md) first: it lists the differences.

## Using Cais

| Page | What you find there |
|---|---|
| [Getting started](getting-started.md) | install, add a project, open a conversation |
| [Tabs, groups and windows](tabs-and-groups.md) | several terminals side by side, and a group on a second monitor |
| [Tab states and alerts](tab-states.md) | what `WAIT`, `READY` and the others mean, and when Windows calls you |
| [Tower](tower.md) | every tab on one screen, and answering from there |
| [Bordo](bordo.md) | the side panel: files, tests, cost, and the check against git |
| [Chat mode and message box](chat.md) | the conversation as a chat, snippets, sending to several tabs, splitting a list between tabs, and the message queue |
| [Tunnel](tunnel.md) | agents in different tabs talking to each other |
| [History, topics and search](history.md) | read, resume, duplicate, organize and find conversations |
| [Voice commands](voice.md) | hold a key and speak (Portuguese only) |
| [OpenBot team](openbot.md) | your OpenBot agents inside Cais |
| [Keyboard shortcuts](shortcuts.md) | all shortcuts and the command palette |
| [Troubleshooting](troubleshooting.md) | common problems and known limitations |

## Reference

| Page | What you find there |
|---|---|
| [Supported agents](agents.md) | what works with each agent |
| [Settings and data](configuration.md) | preferences, data folder, environment variables |
| [Cais on macOS](macos.md) | experimental: how to install, what works and what doesn't |
| [Cais and security software](security-software.md) | what runs, reads, writes and connects, for you and your IT team |

## Development

| Page | What you find there |
|---|---|
| [Building from source](building.md) | setup, tests, installer |
| [Architecture](architecture.md) | how the parts fit, security, hooks, database, modules |
| [Implementation notes](implementation-notes.md) | how specific features behave inside, and known gaps |
| [Local API](api.md) | routes of the local server |
| [OpenBot integration internals](openbot-internals.md) | protocol, levels, tokens, routes |

## Words used in these pages

| Word | Meaning |
|---|---|
| **Project** | a name and a folder. Conversations belong to a Project. |
| **Conversation** | one session with an agent. Claude Code calls it a *session*. |
| **Tab** | an open terminal, with an agent or plain. |
| **Topic** | a group of conversations about the same subject, inside a Project. |
| **Departures** | the list of open tabs in the sidebar, most urgent first. |
| **Bordo** | the panel to the right of the terminal. Portuguese for "on board". |
| **`<data>`** | the Cais data folder: `%LOCALAPPDATA%\Cais` on Windows and `~/Library/Application Support/Cais` on macOS, unless you [changed it](configuration.md#environment-variables). |

## About the images

They show the real app with fictional projects. A scripted demo agent stands in for Claude Code, waits were cut and the mouse pointer was added. The Tower history was generated for the image. The voice GIF simulates the download and the transcription, and the speech is in Portuguese, the only language voice commands understand for now.
