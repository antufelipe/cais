# Cais and security software

For anyone whose antivirus or EDR (SentinelOne, Defender for Endpoint, CrowdStrike and others) blocks Cais, and for the IT team deciding what to do about it.

Cais opens many terminals and lets AI agents run commands in them. That is its job, and from the outside it looks like something a security product should watch. This page says exactly what Cais does on the machine, so nobody has to guess.

It describes Cais on Windows. For a Mac, see [Cais on macOS](macos.md#security).

## What runs

| Process | Started by | When | Command line |
|---|---|---|---|
| `pythonw.exe …\app.py` | the shortcut | when you open Cais | direct, no script or shell in between |
| `powershell.exe -NoLogo -NoExit -Command "…"` | Cais | one per tab. When Cais starts, it reopens the Claude Code and Terminal tabs from last time, three at a time. Since 2.3.0, tabs of the other agents come back without starting anything, until you click **Open** | plain text: the agent's command and an end marker. A plain Terminal tab has no `-Command` |
| `claude`, `codex`, `cursor-agent`, `gemini` or your own command | the tab's PowerShell | one per agent tab | the agent's own options |
| `OpenConsole.exe`, `conhost.exe` | Cais and Windows | with each tab | the console behind the terminal; `OpenConsole.exe` is signed by Microsoft |
| `msedgewebview2.exe` | Cais | while the window is open | the Microsoft component that draws the window |
| `python.exe …\co\tunel_mcp.py` | the agent | while the tab is connected to the tunnel | direct |
| `pythonw.exe …\hook_entry.py` | Claude Code | when a conversation starts, is resumed, cleared or compacted. The other agents don't run it | direct |
| `git.exe` | Cais | when you click **Check against git**, open the diff of a file, or type `@` to pick a file in the message box | read-only commands, no window. Git may start the filters of your own git configuration, such as `git-lfs`. Filters defined in the folder's configuration are not started, except the standard `git-lfs` commands; if Cais can't turn one off, it doesn't compare the folder. The `@` list only asks for file names and starts no filter |
| `claude -p …` | Cais | automatic titles, once per conversation (up to 3 tries if it fails), on by default (**Preferences → Terminal → Name conversations** turns them off) | the request goes through standard input, no window |
| `pythonw.exe …\co\protocolo.py` | Windows | when you click a notification or a `cais://` link, and in the installer | direct |
| `python.exe …\co\cais_mcp.py` | an OpenBot agent | only if you gave that agent the welcome kit | direct, or through `.cais\cais.cmd` in its folder |
| your browser, Explorer, VS Code (through its `code.cmd`) or the default app | Cais | when you click a link, a folder or a file | the address or path you clicked |
| `python.exe -m pip install …` | Cais | when you turn voice on, until it is installed | prebuilt packages only, no window. `pip` asks Windows for its version through WMI (two queries). Since 2.2.19 every package has a fixed version and hash ([`co/voz.lock`](../co/voz.lock)) and their command launchers are deleted after installing |

`python.exe` and `pythonw.exe` are the official ones, signed by the Python Software Foundation, inside `%LOCALAPPDATA%\Programs\Cais\runtime`. **The Cais installer and its own files are not signed yet**, and neither are some of the libraries it uses, such as `pydantic_core`, `cffi`, `winpty` and the .NET bridge of the window (`ClrLoader.dll`, `Python.Runtime.dll`). Since 2.2.21 the installer no longer brings four unsigned libraries Cais didn't need (`httptools`, `watchfiles`, `PyYAML` and the accelerator of `websockets`). Turning voice on still downloads packages with DLLs, `PyYAML` among them.

This table is for the version from the installer, which is the one to use on a managed machine: its shortcut goes straight to `pythonw.exe`. Running from the source code starts from a script (`Iniciar-Cais.cmd`), and a security product may name that script in the alert for everything opened after it.

### What the agents run is separate

Everything an agent starts is a child of its tab, so it also appears under Cais in the process tree. Agents choose their own command lines. Claude Code, for example, may start `powershell.exe -EncodedCommand …`, and a tool server you configured may use `-ExecutionPolicy Bypass`. Cais neither adds nor hides those. In an alert, look at the **direct parent** of the process: if it is `claude.exe`, `node.exe` or another agent, the command came from the agent, and the same would happen in any terminal.

What Cais adds to Claude Code, in the command line of the tab and without changing your settings: hooks that tell it the state of the conversation, a small plugin, and the tunnel tools (`mcp__cais`), allowed without asking. The project name and the first prompt, when you open a tab with one, are in that command line, so a security product may record them.

## What Cais does not do

- Cais itself uses no encoded commands, no `-ExecutionPolicy Bypass` and no hidden PowerShell. A test in the repository (`tests/test_discreto.py`) looks for the common forms of these.
- Since 2.2.21, opening Cais makes no WMI query. Up to 2.2.20 there were two, `SELECT … FROM Win32_OperatingSystem` and `SELECT Architecture FROM Win32_Processor`: the library that draws the window asks Python for the machine type, and Python asks WMI. Cais now answers with what Windows already told the process (`co/versao_windows.py`), and a test fails if a query, or a hidden `cmd /c ver`, comes back. This covers the code of Cais and Python; an agent, a tool of yours or a Windows component may still use WMI.
- No admin rights, service, driver, scheduled task or start with Windows.
- No injection into other processes. It lists the running processes, every 3 seconds while there is an agent tab open, only to know whether the agent is still there. It only closes the terminals and programs it opened; closing a tab also ends what is running in it.
- It never disables, configures or tries to avoid security software. Nor does it promise that a security product won't raise an alert.

## Network

- The local server listens only on `127.0.0.1`, on a port that changes at each start, and every API call needs a key ([details](architecture.md#security)).
- Cais itself has no telemetry and no update check. Its own code connects to the internet only when you turn voice on (packages from pypi.org, model from huggingface.co).
- **Automatic titles use your Claude Code**: Cais runs `claude -p` once per conversation (up to 3 tries if it fails) with the new prompt (up to 1,500 characters) and up to four earlier ones, and Claude Code sends that to the service your account uses. It is on by default and can be turned off in **Preferences → Terminal → Name conversations**.
- What the agents send is up to each agent. They send what you write, and the files they read, to their own providers.
- The window is Microsoft WebView2, which may make connections of its own.

## What it writes

| Where | What |
|---|---|
| `%LOCALAPPDATA%\Programs\Cais` | the program |
| `%LOCALAPPDATA%\Cais` | your data. This includes **the text of the project's conversations, for search**, including ones never opened in Cais, from the first search made by you or by an agent; the connection file of each open tab; if you turn on **Keep a copy of conversations** (off by default since 2.2.19), a full copy of each Claude Code conversation that goes through Cais, updated as it grows. Versions up to 2.2.18 always made these copies, in `sessoes\`, and updating does not delete them; and, with voice on, the downloaded packages (with DLLs) and the model. In a project with several folders, a copy of the agents, skills and `.mcp.json` of each folder. |
| `%TEMP%` | the temporary profile of the window (WebView2), a new one at each start |
| `C:\Cais\anexos` | attachments. Cais sets the permissions of this folder: readable only by your Windows account, administrators, the system and, if it exists, the group Codex uses for its sandbox (`CO_ANEXOS_DIR` changes the folder) |
| Start menu, desktop and the Windows list of installed apps | the shortcuts and the uninstall entry, by the installer |
| `HKCU\Software\Classes\cais` | the `cais://` link. The option comes checked in the installer and you can uncheck it |
| `HKCU\Software\Classes\AppUserModelId\Cais.App` | name and icon of the notifications |
| `%USERPROFILE%\.claude\projects` | a conversation you duplicate from an earlier point, or one you reopen after Claude Code has deleted it (Cais puts its own copy back) |
| `%USERPROFILE%\.cursor\mcp.json`, `%USERPROFILE%\.gemini\settings.json` | the tunnel entry, only if you register it; the previous file is kept as a backup |
| `.cais`, `.agents\skills\cais` and `.claude\skills\cais` in the folder of an OpenBot agent | the welcome kit, with a key that is only for that agent, only if you use the OpenBot integration. In the automatic mode (off by default) new agents get it without a click |

Uninstalling removes the program, the shortcuts and the `cais://` link. Your data stays: `%LOCALAPPDATA%\Cais`, `C:\Cais\anexos`, the notification entry, the tunnel entries and the kits. To remove the notification entry too, run this in PowerShell:

```powershell
Remove-Item -Path "HKCU:\Software\Classes\AppUserModelId\Cais.App" -Recurse
```

## What it reads outside its folders

- Claude Code conversations in `%USERPROFILE%\.claude\projects` (search, history and, if it is on, the copy) and the list of running sessions in `%USERPROFILE%\.claude\sessions`.
- In your project folders: file names, the files you open, and the agents, skills, commands and `.mcp.json` the project offers.
- With the OpenBot integration on, or when you test the connection: the address and key OpenBot leaves for local programs in `%APPDATA%\OpenBot\automation`.
- The clipboard, when you paste, and the microphone, when you use voice.

Cais has no code that looks for passwords, browser data or cloud credentials. But the copies it keeps can contain secrets that were already in the originals: conversations, attachments, `.mcp.json` and the backups of the Cursor and Gemini settings. They stay on this machine, in plain text. An agent can read whatever your account can, as in any terminal.

## If it was blocked

1. **Don't turn the protection off.** Send this page to the IT team.
2. Get from the alert: the rule or engine name, the time, the process tree with command lines, the action taken (only detected, or blocked) and the Cais version. The log on the machine often has only the file name; the rest is in the security console.
3. Match it with `%LOCALAPPDATA%\Cais\terminais.log`. It has one line per terminal opened and closed: time, tab, process ID and type. No command, project or conversation text goes in there.

   ```text
   2026-12-27T21:02:19-03:00 open tab=d78ad8123ab0 pid=15916 cais=7972 kind=claude
   2026-12-27T21:02:34-03:00 close tab=d78ad8123ab0 pid=15916 cais=7972 seconds=14
   ```

4. Check that the installer is the one from the release: compare it with `SHA256SUMS.txt`, or run `gh attestation verify Cais-Setup-<version>.exe --repo antufelipe/cais`, which also shows the commit it was built from. Both exist from version 2.2.18 on.
5. Report the false positive to the vendor with that file.

If the IT team decides to make an exception, keep it narrow: the specific rule from the alert, for the command line `%LOCALAPPDATA%\Programs\Cais\runtime\pythonw.exe …\app.py`, on the machines that use Cais, and **not inherited by child processes**: the agents are children of that process, and they should stay under watch. That `pythonw.exe` is the standard Python, so an exception for the file alone, by path, hash or signature, would cover any Python script. Prefer a limited time and a test machine. Avoid excluding `powershell.exe`, all of Python or a whole folder of the user: that opens a door for everything else.

### Before you restart or clean up

When a security product stops a process, it may also undo what that process did. That can delete or put in quarantine **files an agent created or changed, including documents outside the project**. Taking an item out of quarantine doesn't always bring those files back.

- Before restarting the computer or accepting a cleanup, copy the files you need to another place, or make sure they are in version control and that the history is somewhere else too.
- Tell the IT team which folders the agents were working in, and ask what was removed and whether it can be restored.
- Don't open the same tabs again until they answer.

An alert about something an **agent** did (a download, a script, a mass change of files) may be right. Look at the tab before calling it a false positive.
