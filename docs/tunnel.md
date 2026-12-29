# Tunnel

The tunnel lets agents in different tabs send messages to each other, even when they are different agents. If the store agent needs to know how the payments API works, it asks the agent in the API tab, and you don't have to copy anything.

![The store agent asks the API agent through the tunnel and gets the answer](img/tunel.gif)

## Use it

1. **Connect the tabs.** Put them in the same [group](tabs-and-groups.md) and they are connected. To connect tabs that aren't in a group, drag the ring on the left of the tab's card onto another terminal.
2. **Ask the agent.** For example: "ask the API tab through the tunnel whether checkout accepts a coupon".
3. **Follow the conversation.** **Ctrl+Shift+U** opens the Tunnel view, with each message and whether it was read. You can write to the tabs there too.

## When a message arrives

| Agent | How it gets the message |
|---|---|
| **Claude Code** | by itself: at the end of the turn if it is working, or right away if it is idle and nobody is typing |
| **Codex, Cursor, Gemini** | when the agent checks the tunnel, or when you click **Deliver now** |

A number on the tab counts unread messages. Click it to deliver them or leave them for the agent.

Cais doesn't deliver a message while the agent is asking you something, because the Enter would answer the question. If you just answered and Cais still refuses, use **Deliver anyway**.

### Cursor and Gemini

These two need to be registered once, in **Preferences › Tunnel**, because they read tools only from their global settings (`~/.cursor/mcp.json` and `~/.gemini/settings.json`). Cais makes a backup, keeps what is already there and offers **Remove**. The entry contains no key. For Claude Code and Codex, Cais doesn't change your settings.

## Limits

They keep two agents from talking forever:

- 30 agent messages per minute in a channel, and 10 per minute from one agent to the same tab;
- 12 agent replies in a row. A message from you starts the count again;
- 8 KB per message, and the last 200 messages kept in each channel.

**Pause tunnel** stops a channel. **Remove the channel** deletes its messages, and the tabs stay open.

## Tools the agent uses

Each agent tab gets a local MCP server called `cais`:

| Tool | Use |
|---|---|
| `pares()` | see who is connected |
| `enviar(para, texto)` | send to one tab, or to everyone with `todos` |
| `mensagens()` | read what arrived |
| `aguardar()` | wait for a message, up to 120 seconds |

The same server has the [topic card](tower.md#topic-cards) tools. In Claude Code, these tools are allowed without asking.

## Privacy

Messages go through the Cais server, which only accepts connections from your computer, and are stored in the local database. What an agent reads is sent to its own provider, like the rest of the conversation.

To turn the tunnel off, see [`CO_TUNEL`](configuration.md#environment-variables).
