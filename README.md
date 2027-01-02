<p align="center">
  <img src="assets/cais.png" width="88" alt="">
</p>

<h1 align="center">Cais</h1>

<p align="center">
  <strong>Where your AI agents dock.</strong><br>
  One app to run Claude Code, Codex, Cursor and Gemini side by side, and see which one needs you.<br>
  For Windows, and experimental on macOS.
</p>

<p align="center">
  <a href="https://github.com/antufelipe/cais/releases/latest"><strong>Download for Windows</strong></a> ·
  <a href="docs/macos.md">macOS (experimental)</a> ·
  <a href="docs/getting-started.md">Get started</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="https://cais.hepha.cloud">Website</a>
</p>

![Tower mode: every agent on one screen, with what is waiting for you, a timeline and what happened](docs/img/torre.png)

## What it is for

Running one AI agent in a terminal is easy. With five, you lose track: one has been stuck on a permission prompt for ten minutes, another finished and you didn't notice, and you are copying questions from one window to the other.

Cais puts them all in one window. Each conversation runs in its own tab, with a real terminal in the project's folder, and shows whether the agent is working, finished or waiting for you. Cais runs the agents you already have installed, with your own accounts.

## What you can do

- **See who needs you.** Whoever is waiting comes first in the list, and Windows alerts you when you are in another program. [Tab states and alerts](docs/tab-states.md)
- **Answer from one screen.** Tower mode gathers permission requests, questions and errors from every tab. [Tower](docs/tower.md)
- **Split a list between agents.** When an agent answers with a list of tasks, send each line to the tab you choose and follow what was delivered. [Distribute](docs/chat.md#distribute-a-list)
- **Let agents talk to each other.** The agent in the store tab asks the one in the API tab, and you stop being the messenger. [Tunnel](docs/tunnel.md)
- **Review what changed.** Files, tests, context use and estimated cost of the conversation, next to the terminal. [Bordo](docs/bordo.md)
- **Pick up where you left off.** Tabs and groups come back after a restart, and past conversations can be read and searched. [History](docs/history.md)

![The store agent asks the API agent a question through the tunnel and gets the answer](docs/img/tunel.gif)

<sub>Screens recorded with fictional projects. Cais is available in English and Portuguese.</sub>

## Supported agents

| | Opens in tabs | Tunnel | Live state | History, search and resume |
|---|:---:|:---:|:---:|:---:|
| **Claude Code** | ✓ | ✓ | ✓ | ✓ |
| **Codex CLI** | ✓ | ✓ | working, done, approval | – |
| **Cursor Agent** | ✓ | after a one-time setup | open or closed | – |
| **Gemini CLI** | ✓ | after a one-time setup | open or closed | – |
| **Any other command** | ✓ | – | open or closed | – |

Claude Code has the most complete support. [Full comparison](docs/agents.md)

## Install

1. Download the installer from the [latest release](https://github.com/antufelipe/cais/releases/latest) and run it. It doesn't need admin rights.
2. Have at least one agent installed and signed in: `claude`, `codex`, `cursor-agent` or `gemini`.
3. Open Cais, add a project folder and start a conversation. [Getting started](docs/getting-started.md) shows each step.

Cais runs on Windows 10 and 11 (x64). The installer is not signed yet, so Windows may show a warning; you can [check that the file is the original](docs/security-software.md#if-it-was-blocked).

**On a Mac**, Cais is experimental and stays at [version 2.3.0](https://github.com/antufelipe/cais/releases/tag/v2.3.0) for now. It runs from the source code, needs Python and was tested on one computer only (Apple silicon). There is no signed app, so macOS will probably refuse a double click on the downloaded script. [Cais on macOS](docs/macos.md) shows how to install it, what works and what doesn't.

## Privacy

Cais has no telemetry and no account of its own. Its server only accepts connections from your computer, and your data stays on it, in `%LOCALAPPDATA%\Cais` (on a Mac, `~/Library/Application Support/Cais`). The agents still send what they read to their own providers, as in any terminal, and automatic titles use a little of your Claude quota (you can turn them off). [Everything Cais runs, reads and writes](docs/security-software.md)

## Contributing and support

Found a bug or have an idea? [Open an issue](https://github.com/antufelipe/cais/issues). To run Cais from the code, see [Building from source](docs/building.md); [Architecture](docs/architecture.md) explains how it works inside.

## License

[PolyForm Noncommercial 1.0.0](LICENSE): you can use, study, change and share Cais for noncommercial purposes. Commercial use needs permission from the [author](https://github.com/antufelipe). The code is available to read, but this is not an OSI open source license.

When you share Cais, include the license and this line: `Required Notice: Copyright (c) 2026 antufelipe (https://github.com/antufelipe/cais)`. Third-party components keep their own licenses, such as [xterm.js](static/vendor/LICENSE-xterm.txt) (MIT).
