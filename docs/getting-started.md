# Getting started

From the installer to your first conversation, on Windows. On a Mac, [install it this way](macos.md#install) and come back to step 2.

![A conversation starts and works while other tabs wait or finish](img/visao-geral.gif)

## Before you install

You need:

- Windows 10 or 11 (x64) with WebView2, which already comes with Windows 11 and Edge;
- at least one agent installed and signed in. To check, open PowerShell and run one of these:

```powershell
claude --version
codex --version
cursor-agent --version
gemini --version
```

`git` is optional. Cais uses it to [compare changes](bordo.md#check-against-git) and to list files in the message box. Comparing needs git 2.31 or newer.

## 1. Install

1. Download `Cais-Setup-<version>.exe` from the [latest release](https://github.com/antufelipe/cais/releases/latest).
2. Run it. It installs only for your user, without admin rights, and brings its own Python.
3. Leave **Register the cais:// link** checked if you want a click on a notification to open the right tab.

If Windows or your antivirus complains, don't turn the protection off: see [Cais and security software](security-software.md#if-it-was-blocked).

## 2. Add a Project

A Project is a name and a folder. Click **＋** in the sidebar, type the name and choose the folder.

- **Default agent** sets which agent opens first in this Project. Left empty, Cais uses the last one you opened.
- To keep several Projects under one folder, turn on **Create a subfolder named after the Project**.

## 3. Open a conversation

Click **New conversation** or press **Ctrl+T**. The **▾** arrow lists the other agents, a plain **Terminal** and **Custom command…**, for any other CLI (for example, `aider --model sonnet`).

The first time in a folder, the agent asks whether you trust it. Answer in the terminal.

## 4. Work as usual

The tab is a real terminal, so the agent behaves as it does outside Cais.

- **Copy and paste:** Ctrl+C copies when there is a selection and interrupts when there isn't. Ctrl+V pastes, and text with several lines goes in without being sent.
- **Attach files:** paste a screenshot, paste files copied in Explorer, or drag files onto the tab. Cais saves a copy in `C:\Cais\anexos` and puts its path in the prompt.
- **Follow along:** the sidebar lists your tabs, most urgent first. **Ctrl+Shift+A** goes to the next one waiting for you.

## 5. Home

**Alt+0** opens Home, which covers all Projects: what is waiting for you, what finished, what is running, and your recent conversations. Click a Project in the sidebar to see only its conversations.

## 6. Close

- **✕** on a tab asks the agent to exit and closes the terminal.
- If the agent exits by itself, the terminal stays open. With Claude Code, **Resume here** goes back to the same conversation.
- When you close Cais, the agents close too. Next time, [your tabs come back](history.md#pick-up-where-you-left-off).

## Next steps

- Put two agents side by side: [Tabs, groups and windows](tabs-and-groups.md)
- Answer everyone from one screen: [Tower](tower.md)
- Let your agents talk: [Tunnel](tunnel.md)
