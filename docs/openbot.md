# OpenBot team

If you use [OpenBot](https://openbot.run), you can see and talk to its agents inside Cais, and let them work with your tabs. The integration is off until you turn it on.

## Connect

1. In OpenBot, open an agent, go to **Permissions** and turn on **Local scripts**.
2. In Cais, press **Ctrl+Shift+O** and click **Set up connection**.
3. Pick **Detect automatically**, click **Test connection** and save.

With automatic detection, Cais follows OpenBot when it restarts and doesn't store its key. If you type the port and key yourself, Cais saves the key in plain text in the local database, and you have to type it again whenever OpenBot restarts.

## The team

**Ctrl+Shift+O** shows one card per agent, with its state and last answer. Open one to chat, approve or decline a command, or answer a question. Secret questions and browser takeovers must be answered in OpenBot.

- The chat shows only what went through Cais, because OpenBot doesn't share its history.
- Cais knows an agent is working only when the request came from Cais.
- Answers arrive whole, and attachments aren't supported.
- **New conversation** clears the agent's context in OpenBot, after asking you.
- OpenBot limits messages per hour: 30 for each agent, by default.

## Call an agent from a tab

In [Bordo](bordo.md), the **OpenBot** section has a box to call an agent about the open tab. It receives the tab's title, Project, state and last messages. The answer appears in the same place.

When an agent works on a tab, its face and what it is doing appear on the tab, in the sidebar and in the Tower.

## Let an agent work in Cais

An OpenBot agent can also use Cais by itself: read tabs, talk to them and, if you allow it, give them orders. For that, it needs the welcome kit: click **Welcome to Cais** on its card.

### Levels

| Level | What the agent can do |
|---|---|
| **Read**, the default | see tabs, conversations and evidence |
| **Talk** | also send messages through the tunnel, keep cards in the Tower and ask to be notified |
| **Control** | also write in tabs, open tabs and interrupt agents, only in the Projects you choose |

Answering permission requests for you is a separate switch, off by default.

### What always applies

- You choose the Projects each agent can read and control.
- Everything an agent writes in a tab starts with `[OpenBot · Name]`.
- It can't write while the tab is working, is asking something, or you are typing.
- Each agent can make up to 120 changes per hour, and Cais keeps a record of them.
- **Revoke access** cuts its access immediately.

### Give the tools to your agents

The kit already includes a command-line shortcut with all the tools. To use them as MCP tools, add the server once in OpenBot, with the values from **MCP setup** in the panel. Leave the working directory and the environment variables empty: that is how each agent finds its own key.

For protocol, routes and tokens, see [OpenBot integration internals](openbot-internals.md).
