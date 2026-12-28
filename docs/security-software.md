# Cais and security software

For anyone whose antivirus or EDR (SentinelOne, Defender for Endpoint, CrowdStrike and others) blocks Cais, and for the IT team deciding what to do about it.

Cais opens many terminals and lets AI agents run commands in them. That is its job, and from the outside it looks like something a security product should watch. This page says exactly what Cais does on the machine, so nobody has to guess.

## What runs

| Process | Started by | When | Command line |
|---|---|---|---|
| `pythonw.exe …\app.py` | the shortcut | when you open Cais | direct, no script or shell in between |
| `powershell.exe -NoLogo -NoExit -Command "…"` | Cais | one per tab | plain text: the agent's command and an end marker. A plain Terminal tab has no `-Command` |
| `claude`, `codex`, `cursor-agent`, `gemini` or your own command | the tab's PowerShell | one per agent tab | the agent's own options |
| `python.exe …\co\tunel_mcp.py` | the agent | while the tab is connected to the tunnel | direct |
| `python.exe …\hook_entry.py` | the agent | when a conversation starts | direct |
| `git.exe` | Cais | when you click **Check with git** | read-only commands |
| `claude -p …` | Cais | automatic titles (can be turned off) | the request goes through standard input |
| your browser, Explorer, VS Code or the default app | Cais | when you click a link, a folder or a file | the address or path you clicked |
| `python.exe -m pip install …` | Cais | once, if you turn voice on | fixed versions, prebuilt packages only |

`python.exe` and `pythonw.exe` are the official ones, signed by the Python Software Foundation, inside `%LOCALAPPDATA%\Programs\Cais\runtime`. **The Cais installer and its own files are not signed yet.**

## What Cais does not do

- No encoded commands, no `-ExecutionPolicy Bypass`, no hidden PowerShell. A test in the repository (`tests/test_discreto.py`) fails if one of these comes back.
- No admin rights, service, driver, scheduled task or start with Windows.
- No injection into other processes. It lists the running processes only to know whether an agent is still open in its tab, and it only closes processes it started.
- It never disables, configures or tries to avoid security software.

## Network

- The local server listens only on `127.0.0.1`, on a port that changes at each start, and every call needs a key ([details](architecture.md#security)).
- Cais itself has no telemetry and no update check. It goes to the internet only if you turn voice on (packages from pypi.org, model from huggingface.co). What the agents send is up to each agent.

## What it writes

| Where | What |
|---|---|
| `%LOCALAPPDATA%\Programs\Cais` | the program |
| `%LOCALAPPDATA%\Cais` | your data |
| `C:\Cais\anexos` | attachments, readable only by your Windows account, administrators and, if it exists, the group Codex uses for its sandbox (`CO_ANEXOS_DIR` changes the folder) |
| `HKCU\Software\Classes\cais` | the `cais://` link, only if you accept it in the installer |
| `HKCU\Software\Classes\AppUserModelId\Cais.App` | name and icon of the notifications |

## If it was blocked

1. **Don't turn the protection off.** Send this page to the IT team.
2. Get from the alert: the rule or engine name, the time, the process tree and the Cais version.
3. Match it with `%LOCALAPPDATA%\Cais\terminais.log`. It has one line per terminal opened and closed: time, tab, process ID and type. No command, project or conversation text goes in there.

   ```text
   2026-12-27T21:02:19-03:00 open tab=d78ad8123ab0 pid=15916 cais=7972 kind=claude
   2026-12-27T21:02:34-03:00 close tab=d78ad8123ab0 pid=15916 cais=7972 seconds=14
   ```

4. Check that the installer is the one from the release: compare it with `SHA256SUMS.txt`, or run `gh attestation verify Cais-Setup-<version>.exe --repo antufelipe/cais`, which also shows the commit it was built from. Both exist from version 2.2.18 on.
5. Report the false positive to the vendor with that file.

If the IT team decides to make an exception, keep it narrow: the specific rule from the alert, for the specific parent process (`%LOCALAPPDATA%\Programs\Cais\runtime\pythonw.exe`), on the machines that use Cais. Avoid excluding `powershell.exe`, all of Python or a whole folder of the user: that opens a door for everything else, and the agents that run inside Cais should stay under watch.

An alert about something an **agent** did (a download, a script, a mass change of files) may be right. Look at the tab before calling it a false positive.
