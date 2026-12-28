# Tunnel between tabs

![The store agent asks the API agent through the tunnel and gets the answer](img/tunel.gif)

## What it is

The **tunnel** lets agents in different tabs exchange short messages, even across CLIs (Claude Code, Codex, Cursor, Gemini). Messages travel through **channels**. A tab group is already a channel, created automatically; you create other channels by linking tabs by hand.

## Why

When two agents work on parts that touch (the store front end and the payments API, for example), you stop being the messenger who copies a question from one terminal and pastes it into the other. In the GIF, the store agent asks the API whether checkout accepts a coupon, the question reaches the other tab by itself, the API answers and the answer comes back to the store.

## How to use it

1. **Have a channel.**
   - Put the tabs in a group ([Tabs and groups](tabs-and-groups.md)): the group's channel is born automatically, and its members follow the group.
   - Or hold the **connector** (the ring to the left of the tab card) and drag the line over other terminals; release over one. **Esc** cancels; **Enter** on the connector opens **Connect to…**, a list to check tabs.
2. **Ask the agent.** Say something like "ask the API tab through the tunnel whether…". The agent uses the tunnel tools of the MCP server `cais`: `pares()` (who is on my channels), `enviar(para, texto)` (to a peer or to "todos", everyone), `mensagens()` (read what arrived) and `aguardar()` (wait up to 120 s). The same server carries the [Tower](tower.md#topic-cards) tools.
3. **Follow along.** **Ctrl+Shift+U** (or the **Tunnel** tab at the top of the right panel) opens the **Tunnel** view, next to [Bordo](bordo.md): the channel conversation, with each message's status (pending, delivered, **read**). In the same view you can write to the tabs yourself (Enter sends, Shift+Enter adds a line).
4. **Queue.** A counter on the tab shows unread messages. A click opens the **Tunnel queue**, with **Deliver now** (types the message into the tab's terminal) and **Wait for the agent**.

## How a message arrives

- **Claude Code:** receives it by itself. If it is working, the message comes in at the end of the turn; if it is idle, Cais types the delivery line when the prompt box is empty and you are not typing. With a question on the screen (permission, menu, folder trust) or before the agent gives its first sign of life, it waits.
- **Codex, Cursor, Gemini:** the message stays queued until the agent checks the tunnel, or until you click **Deliver now**.
- **Deliver now** also refuses while a question is on the screen: the Enter would answer it for you. Answer it first; the message stays in the queue. Cais reads the end of the screen, so it can still see a question you just answered: in that case, use **Deliver anyway**.

## Details and limits

- Only open agent tabs join the tunnel; a loose tab only takes part in channels created by hand.
- Loop guards between agents: up to 30 agent messages per minute per channel, 10 per minute from one agent to the same peer, at most 12 agent-to-agent replies in a row (a message from you resets the count) and 8 KB per message. A channel keeps its last 200 messages.
- If the agent ignores the tunnel 3 times in a row, the turn ends normally and the queue stays.
- **Pause tunnel** (in the Tunnel view) suspends the channel; **Remove the channel** erases its messages, and the tabs stay open.
- `CO_TUNEL=0` turns the tunnel off; `CO_TUNEL_AUTO=0` stops the automatic typing into an idle Claude Code.

## Privacy and security

- Everything stays on your machine. Messages go through the local Cais server (`127.0.0.1` only, with a token) and are stored in the database in the data folder. Nothing goes to the internet beyond what each agent already sends to its own provider when it reads the message.
- For each **Claude Code** tab, Cais writes `<data>\tunel\mcp-<tab>.json` (passed with `--mcp-config`) and deletes it when the tab closes; only the `cais` server's tools are pre-approved in that session. In **Codex**, the configuration goes only on the tab's command line (`-c mcp_servers.cais.*`). None of your config files is changed for these two.
- **Cursor Agent and Gemini CLI** only read MCP servers from global files (`~/.cursor/mcp.json`, `~/.gemini/settings.json`). Cais touches them only when you click **Register in Cursor Agent** / **Register in Gemini CLI** (Preferences › Tunnel). It keeps the other keys and servers, makes a timestamped backup before changing anything, refuses an invalid JSON without touching the file and offers **Remove**. The entry carries no token or secret: outside Cais, the tunnel server answers "not inside Cais" and does nothing.
- The rules (channel membership, pause, limits) apply to agent messages; yours go straight through.
