# Settings and data

## Preferences

Open **Preferences** with the icon at the bottom of the sidebar. Everything applies at once.

![Switching to the light theme, to Portuguese and back](img/preferencias-e-tema.gif)

| Group | What you can change |
|---|---|
| **Appearance** | dark, light, or the same as Windows |
| **Terminal** | light terminal in the light theme, GPU acceleration, [reopening tabs](history.md#pick-up-where-you-left-off), [automatic titles](history.md#automatic-titles) and [copies of conversations](history.md#keep-a-copy-of-conversations) |
| **Language** | English or Portuguese |
| **Sound and alerts** | [sounds](tab-states.md#sounds) and volume |
| **Voice** | [voice commands](voice.md) and their key |
| **Tunnel** | [registration in Cursor and Gemini](tunnel.md#cursor-and-gemini) |
| **OpenBot** | [connection](openbot.md#connect) and the welcome kit |

## Where your data is

In `%LOCALAPPDATA%\Cais` (on macOS, `~/Library/Application Support/Cais`), outside your repositories. These pages call it `<data>`. Uninstalling Cais doesn't delete it.

| File or folder | Contents |
|---|---|
| `centro.db` | the database: Projects, topics, tabs, queue, tunnel messages and the search index |
| `sessoes\` | [copies of conversations](history.md#keep-a-copy-of-conversations), if you turned them on |
| `contexto\` | texts created by **Continue topic…** |
| `openbot\` | chats with OpenBot agents |
| `voz\` | voice packages and model |
| `tunel\` | tunnel settings of each open tab |
| `titulo\`, `titulo.log` | work folder and log of automatic titles |
| `hook-settings.json`, `hook.log` | Claude Code hooks and their errors |
| `terminais.log` | when each terminal opened and closed, without commands or conversation text |
| `instancia.json` | port and process of the running Cais |

> These files contain what you wrote to the agents. Don't put them in a repository.

**Attachments** are saved in `C:\Cais\anexos\<project>\<date>`. If Cais can't create that folder, and always on macOS, it uses `<data>\anexos`. Cais never deletes them.

**To start from scratch**, close Cais and delete the data folder.

## Environment variables

You normally don't need them. Set them in Windows and open Cais again.

| Variable | What it changes |
|---|---|
| `CO_DATA_DIR` | the data folder |
| `CO_ANEXOS_DIR` | the attachments folder |
| `CO_CLAUDE_BIN` | the path of Claude Code, if it isn't on the `PATH`. Only the path, without options |
| `CLAUDE_CONFIG_DIR` | Claude Code's own variable. Cais reads the conversations from there |
| `CO_USE_PWSH` | `1` uses PowerShell 7 in the tabs, if installed (Windows) |
| `CO_SHELL` | the path of another zsh for the tabs (macOS) |
| `CO_TITULO_AUTO` | `0` turns automatic titles off |
| `CO_TITULO_MODELO` | the model used for titles. Default: `haiku` |
| `CO_TUNEL` | `0` turns the [tunnel](tunnel.md) off |
| `CO_TUNEL_AUTO` | `0` stops Cais from typing messages into an idle Claude Code |
| `CO_CHAT_PERMISSOES` | `0` stops Cais from holding permission requests for the [chat](chat.md#permissions) and the Tower. The terminal menu decides |
| `CO_TOOLKIT` | `0` doesn't load the Cais plugin in Claude Code |
| `CO_MENSAGENS_ENTRE_SESSOES` | what Claude Code does with messages from other sessions on this computer: `refuse` (default), `hold` or `accept`. It doesn't affect the tunnel |

### For diagnosis and tests

| Variable | What it changes |
|---|---|
| `CO_HOOK_MODO` | how [hooks](architecture.md#claude-code-hooks) reach Cais: `http` (default), `exec` or `powershell` |
| `CO_HOOK_ESTADO_EXEC` | `1` sends `Notification` and `StopFailure` through `exec`, even in `http` mode |
| `CO_META_SEM_CACHE` | `1` turns off the saved cache of conversation details |
| `CO_BUSCA_SEM_FTS` | uses simple search instead of the index, on a new database |
| `CO_CLAUDE_PROJECTS` | tests only: another conversations folder. Claude Code doesn't read it, so resume and duplicate stop working |
