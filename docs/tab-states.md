# Tab states

![Conversations going through ACTIVE, WAIT, AGENTS and READY (Portuguese UI: ATIVO, AGUARDA, SUBAG, PRONTO)](img/estados.gif)

## What it is

Every full-agent tab (Claude Code) shows what the agent is doing right now. The state appears in three places: on the tab, on its row in **Departures** and on the card above the terminal. States come from Claude Code hooks, which Cais injects only into the conversations it opens.

## Why

Attention is the scarce resource. A tab stuck on a permission prompt shows up at once, wherever you are looking, and the agent doesn't sit idle for minutes without you knowing.

## The codes

| English | Portuguese | Meaning |
|---|---|---|
| `WAIT` | `AGUARDA` | **needs you**: a permission prompt or a question from the agent |
| `ERROR` | `ERRO` | the turn failed; **Dismiss** marks the error as seen |
| `LIMIT` | `LIMITE` | stopped by the account's usage limit, with the time it comes back. Claude resumes on its own; you don't need to do anything |
| `READY` | `PRONTO` | finished the turn (with an "unseen" mark if it happened while you were on another tab) |
| `ACTIVE` | `ATIVO` | working |
| `AGENTS` | `SUBAG` | the main turn is over, but a subagent is still running in the background |
| `IDLE` | `LIVRE` | idle, waiting for the next request |
| `OPEN` | `ABERTA` | basic agent: Cais only knows it is open |
| `ENDED` | `FIM` | the agent exited or the terminal closed |

A `READY` or `IDLE` tab whose last answer ended with a question also says **asked you** in the sidebar, and the question shows up under "Waiting for you" in Home and in the [Tower](tower.md). It goes away when you reply or dismiss it, or after a day. A message from an [OpenBot](openbot.md) agent, from another tab or from a finished background task does not count as your reply.

Departures sorts by urgency: `WAIT` and `ERROR` first, then `READY`, `ACTIVE`/`AGENTS`, `LIMIT`, `IDLE`, `OPEN` and `ENDED`. Each state also has a shape (diamond, triangle, check, spinning arc…): color is never the only signal.

## How to use it

- **Ctrl+Shift+A** jumps to the next tab waiting on you.
- On the card of a `WAIT` tab, an excerpt of the request appears next to the code. You answer in the terminal itself: in the GIF, approving the permission in the terminal takes the tab back to `ACTIVE` and, at the end, to `READY`.
- The top of the sidebar sums up the window ("1 waiting · 2 active"), and the window title shows `(N)` with the tabs that need you, e.g. `(1) loja-online · Cais`.
- With the app out of focus, `WAIT` and `ERROR` also reach you outside the window: see [Notifications](notifications.md).

## How the state is detected

- **Claude Code:** HTTP hooks posted to the local server (`UserPromptSubmit` → working, `Stop` → done, permission `Notification` → waiting, `StopFailure` → error, `SessionEnd` → exited), plus subagent events for `AGENTS`. Details in [Technical details](technical-details.md#claude-code-hooks).
- **Codex CLI:** a reduced version (working / done / approval), read from the terminal: the window title (OSC 0) and the TUI notifications (OSC 9).
- **Any agent:** an invisible end marker (OSC 633) printed when the agent returns to the shell, and a process watcher.

## The usage limit

When a turn stops because of the usage limit, the tab goes to `LIMIT` instead of `ERROR`: no flash, no toast per tab, one notice for all of them. Messages you send meanwhile wait in the [queue](composer.md#the-queue). If the time passes and the conversation doesn't resume by itself, the tab turns to `ERROR` and tells you so.

## Details and limits

- "Needs you" applies **only** to `WAIT` and `ERROR`. A finished, stopped or ended conversation stays neutral.
- When it sees Enter with text in a tab, Cais marks `ACTIVE` at once; the first hook confirms or corrects, and with no hook in 15 s the tab returns to its previous state.
- After you approve a permission, no hook arrives until the end of the turn. So Cais puts the tab back to `ACTIVE` when the conversation file changes.
- Cursor, Gemini and custom commands don't have these states. See [Technical details](technical-details.md#full-vs-basic).
- A `claude` typed by hand in the tab runs without Cais hooks. Use **Resume here** to come back with hooks.
