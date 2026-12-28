# Tower mode

![Tower mode with six fictional conversations (Portuguese UI)](img/torre.png)

## What it is

One screen with every tab: what is waiting for you, what each agent did in the last hours, the topic cards the agents keep, and what happened while you were away. You answer from there, without switching tabs.

Open it with the **Tower** button at the top right, **Ctrl+Shift+L**, or the palette (Ctrl+K). Esc closes it. For one conversation only, without leaving it, use the [Tower view of the right panel](#next-to-the-conversation). The badge on the button counts questions in topic cards.

## Why

Departures tells you *who* needs you. With several agents in parallel, the next questions are *what do they need*, *what have they been doing* and *where did I leave this subject*. Answering them used to take one tab switch each.

## The parts

| Part | What it shows | What you can do there |
|---|---|---|
| **Waiting for you** | permission requests, agent questions, failed turns, requests cut off midway, answers that ended with a question (for a day, until you reply or dismiss it), topic cards with a question, requests made by [OpenBot](openbot.md) agents | Allow, Deny, **Deny and guide** (say what to do instead), pick an option, write an answer, ask to continue, dismiss |
| **Finished** | turns that ended and you haven't looked at, with the last answer | send the next message from there, or mark it as seen |
| **Timeline** | one bar per tab for the last 1, 3, 6 or 24 h: working, subagents, waited for you, usage limit, error, and a tick for each prompt of yours | open a row for the last prompt, last answer, watchers and queue, and send a message to the tab |
| **Topics** | cards the agents keep: next step, findings, question, who they are waiting on | answer, close, reopen, delete, resume the conversation |
| **What happened** | finished, asked for you, failed, hit the limit, newest first, with a line at your last visit | click to go to the tab |

A band at the top appears while the usage limit has conversations stopped, with the time it comes back.

## Next to the conversation

![The Tower view of the right panel, next to the terminal](img/torre-painel.png)

The panel to the right of the terminal has three labeled views: [Bordo](bordo.md), **Tower** and [Tunnel](tunnel.md). The Tower view is the same Tower, cut down to the conversation you are in, and it works beside the terminal and beside [Chat](composer.md). The number on its tab counts what is waiting for you in that conversation.

| Part | What you can do there |
|---|---|
| **Waiting for you** | the same cards as the full screen: allow, deny, answer, ask to continue, dismiss |
| **Topics** | answer the question (or pick an option), **Send a message** about a topic, **Rename**, **Close**, reopen, delete; **Ask for a card** |
| **Queued** | send now or remove |
| **In the background** | subagents, commands and watchers running now (read only) |
| **Last 6 h** | the bar of this tab and what happened in it |
| Footer | **Interrupt** (while it works), **Close the tab** (asks first), **Full Tower** |

- Closing a *topic* closes its card and nothing else. Closing the *tab* ends the agent.
- This view never holds permission requests: the terminal menu is right there and keeps working. The buttons answer it.
- There is no general message box. You are next to the terminal, or to the Chat box, so a second one would only be in the way. The box appears inside a topic, and its message goes to the queue with the topic's name in front.
- With Chat on, permission requests and the queue are already in the conversation, so the panel doesn't repeat them.
- In the Terminal tab there is nothing to show. Agents Cais can't write to show their state without the message actions.

## Topic cards

Each Claude Code tab has an `assunto` tool in the `cais` MCP server (the same one as the [tunnel](tunnel.md)). The agent uses it in work that spans several turns: title, next step, findings, what it is waiting for, and a question for you with up to 4 short answers. Cards live in the Cais database, so they survive compaction and closing the tab, and another conversation of the same Project can list them (`assuntos`) and pick up the work.

After a compaction or a resume, your next prompt carries the open cards of that conversation back to the agent, so it keeps the next step and the findings that the summary drops.

To start, open a row in the timeline and click **Ask for a topic card**.

- Your answer goes to the tab through the [message queue](composer.md#the-queue), prefixed with the card's title.
- If you already answered in the terminal, the card says it may be answered. **Already answered** clears the question and sends nothing.
- Closed cards stay in the last column for 48 h.
- A card belongs to the tab that keeps it. If another open tab of the Project tries to change it, the card stays as it is and Cais sends the request to its tab through the [tunnel](tunnel.md), so both tabs must be in the same group or channel. Once that tab closes, whoever picks up the topic continues the card.

Two more tools let a tab use what other conversations of its Project already found out: `buscar` (search) and `ler_conversa` (read a stretch of one).

### The torre plugin

If a tab runs the `torre` plugin for Claude Code, its cards and watchers show up here by themselves. Renaming, closing, reopening and "Already answered" go back to the session's own card.

## Details and limits

- **Stopped midway**: a tab came back, but its last request had been cut off when the conversation closed. Without this it would look free. **Ask to continue** sends "Continue from where you stopped."; **Dismiss** removes the notice. A turn you stopped with Esc doesn't count; one cut because Cais itself closed the tab does.

- While Tower mode is open, Cais holds Claude's permission requests so **Allow** and **Deny** go straight to the agent, as in [chat mode](composer.md#permissions-in-the-chat). The terminal menu is open at the same time and the first answer wins. Closing the screen lets go at once.
- The history follows the conversation: resume it in another tab, or after restarting Cais, and the timeline is still there.
- The two-sheets icon next to a tab counts files that another tab of the same Project also edited in the last 3 hours.
- The timeline comes from the hook events. Closing a tab in the middle of a turn records the time, so the work stretch ends where it really ended. A background conversation keeps working without a tab: that stretch follows what the conversation wrote, and a silence longer than 15 minutes breaks the bar. When the end of a stretch was not seen (Cais closed, for example), the tooltip says "up to".
- "Agent work" adds up turn time, so parallel tabs add up.
- Basic agents (Cursor, Gemini, custom commands) appear with their open/ended state only.
- Not available in a [detached window](detached-window.md).
- No model is called to build this screen.
