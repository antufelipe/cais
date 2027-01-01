# Troubleshooting

## Agents

| Problem | What to do |
|---|---|
| The agent appears as "not found" | Run `<agent> --version` in a new PowerShell. If it works, restart Cais. If Claude Code is somewhere else, set [`CO_CLAUDE_BIN`](configuration.md#environment-variables) |
| The tab opens, but the agent doesn't start | Run the agent's command in that same terminal to see the error. For your own command, check **Custom command… › Edit** |
| A Codex, Cursor, Gemini or custom tab came back as **PARKED** | Cais can't resume its conversation, so it waits for you. Click **Open** to start a new one ([why](history.md#pick-up-where-you-left-off)) |
| A Cursor or Gemini tab never shows "working" | That is expected: [they don't report it](agents.md) |
| A Claude Code tab doesn't change state | If you typed `claude` by hand, use **Resume here**. Otherwise, check `<data>\hook.log` and try with `CO_HOOK_MODO=exec` |
| "No conversation found" when resuming | The conversation belongs to another Claude Code account or folder. Check `CLAUDE_CONFIG_DIR` |

## Window and terminal

| Problem | What to do |
|---|---|
| The antivirus blocks Cais | Don't turn it off. Follow [these steps](security-software.md#if-it-was-blocked) |
| The window is blank | Check that WebView2 is installed. From source, open with `--navegador` and look at the browser console (F12) |
| "The server disconnected" | Cais reconnects by itself. If the server restarted, your tabs come back |
| "Cais needs git 2.31 or newer" | Your git can't turn off the filters a folder defines, so Cais doesn't compare that folder. Update [git](https://git-scm.com/downloads) |
| "Folder not read: its git configuration has a filter that Cais can't turn off" | Look at the `[filter]` sections of `.git/config` and remove the one you don't use |
| Nothing happens when you paste | The clipboard has no text or image. Copy it again as plain text |
| An attachment went to another folder | Cais couldn't create `C:\Cais`. Choose a folder with `CO_ANEXOS_DIR` |
| Clicking a notification doesn't open the tab | The `cais://` link isn't registered. See [how to register it](tab-states.md#click-a-notification-to-open-the-tab) |
| The title stays as the start of your request | Titles take a few seconds. If it failed, Cais tries again 30 minutes later, up to 3 times: check `<data>\titulo.log`, or name it with **F2** |

## On a Mac

| Problem | What to do |
|---|---|
| macOS says it can't verify `Iniciar-Cais.command` | Expected: Cais isn't signed. Open it [from Terminal](macos.md#install), without turning any protection off |
| "Python 3.12, 3.13, 3.14 ou 3.15 não encontrado" (not found) | Install [Python](https://www.python.org/downloads/) 3.14 and run the script again. The one that comes with macOS is too old |
| `Cais.app` says it can't find the folder | It points to the folder you unpacked, which was moved or deleted. Run `sh Iniciar-Cais.command --atalho` in the new folder. Your data is safe |
| The installation of the packages fails | Check the internet connection and run `sh Iniciar-Cais.command` again: it starts over. If the message mentions **HASHES**, a downloaded package isn't the expected one: don't insist, and open an issue |
| An agent works in Terminal but appears as "not found" in Cais | Cais reads the `PATH` of your shell when it starts: close and open it again |

[Cais on macOS](macos.md#what-doesnt-work) lists what doesn't work there yet.

## Known limitations

- Two copies of Cais on the same data folder get in each other's way. Use one at a time, or set another `CO_DATA_DIR`.
- **Duplicate** from an earlier point copies only the main conversation, without its subagents and large outputs.
- The summary written by `/compact` appears as if you had sent it.
- A conversation running in the background (`claude --bg`) goes on after you close its tab or Cais. If Cais restarts meanwhile, the tunnel and topic cards only work again in a new or resumed conversation.
- Claude Code installed with npm: Cais notices that it closed by the agent's own signals, without watching the process. The same goes for Cursor and Gemini.
- Cost is an estimate from the agent, not your bill.

## Still stuck?

[Open an issue](https://github.com/antufelipe/cais/issues) with your Windows or macOS version, Cais version, agent and what happened. Issues are public, so remove names, paths and keys from anything you paste.
