# Tab states and alerts

Each tab shows what its agent is doing, and Windows alerts you when one of them needs you and you are in another program.

![Conversations going through ACTIVE, WAIT, AGENTS and READY, shown in Portuguese](img/estados.gif)

## The states

From most to least urgent, as in the sidebar:

| English | Portuguese | Meaning |
|---|---|---|
| `WAIT` | `AGUARDA` | **needs you**: a permission request or a question |
| `ERROR` | `ERRO` | the turn failed. **Dismiss** marks it as seen |
| `READY` | `PRONTO` | finished the turn |
| `ACTIVE` | `ATIVO` | working |
| `AGENTS` | `SUBAG` | the main turn is over, but a subagent is still running |
| `LIMIT` | `LIMITE` | stopped by your account's usage limit. It shows when the limit resets, and Claude resumes on its own |
| `IDLE` | `LIVRE` | waiting for your next request |
| `OPEN` | `ABERTA` | the agent is open. Cais can't tell what it is doing |
| `ENDED` | `FIM` | the agent exited or the terminal closed |

`ACTIVE` and `AGENTS` have the same urgency. Each state also has its own shape, so you never depend on color alone.

If an answer ended with a question, the sidebar also says **asked you**. That goes away when you reply or dismiss it, or after a day.

Claude Code shows all of these states. Codex shows working, done and approval. The others show only `OPEN` and `ENDED`: see [Supported agents](agents.md).

**Ctrl+Shift+A** goes to the next tab waiting for you.

## Alerts outside the window

They only happen when you are not looking at Cais:

| When | What happens |
|---|---|
| `WAIT` or `ERROR` | the taskbar button flashes and a Windows notification appears. Several at once become a single notification |
| the same tab, 5 minutes without an answer | one reminder, and then silence |
| `READY` | one notification for all finished tabs, at most every 30 seconds. It never flashes |

A number on the taskbar icon counts the tabs that need you. The window title shows the same number, as in `(1) loja-online · Cais`.

Reaching the usage limit doesn't alert you. Cais only calls if the limit resets and the conversation doesn't resume.

### Click a notification to open the tab

This needs the `cais://` link. The installer offers it as an option. If you skipped it, run the installer again. From source, run:

```powershell
.\Iniciar-Cais.cmd --atalho               # creates the desktop shortcut and registers the link
.\Iniciar-Cais.cmd --remover-protocolo    # removes the link
```

If you move the source folder, run `--atalho` again. With more than one copy of Cais, the link belongs to the last one registered. The link can only bring Cais to the front, on a tab: see [how it is protected](architecture.md#security).

### Sounds

There are two: a bell for "needs you" and a low knock for "finished". In **Preferences › Sound and alerts**, each can be off, always on, or on only when you are in another program. By default, only "needs you" plays, and only when you are in another program.

## Good to know

- After you approve a permission, the tab may take a moment to go back to `ACTIVE`, because Claude Code doesn't report the approval.
- If you type `claude` by hand in a tab, Cais can't follow it. Use **Resume here**.
- With notifications turned off in Windows, only the flash remains.
