# Bordo

Bordo is the panel to the right of the terminal. It shows what the agent of the open tab is doing, what it changed and how much it used, without scrolling through the output.

![Bordo following a conversation: now, crew, recap, evidence, files, attachments, context and cost](img/bordo.gif)

Open it with **Ctrl+Shift+E** or the **Panel** button. The views at the top switch between Bordo, [Tower](tower.md#next-to-one-conversation) and [Tunnel](tunnel.md).

## The sections

| Section | What it shows |
|---|---|
| **Now** | the state and for how long, your last request, and what the agent is doing |
| **OpenBot** | [OpenBot agents](openbot.md) working on this tab, and a box to call one |
| **Group** | the other tabs of the group |
| **Crew** | subagents and background commands |
| **Recap** | the last turns: what you asked, what it answered, files and commands |
| **Evidence** | tests and builds the agent ran, whether they passed, and a warning if files changed afterwards |
| **Files** | what the agent edited, in this turn or in the whole conversation. Click a file to see the changes. **also in:** means another open tab edited it too |
| **Check against git** | what really changed in the repository ([below](#check-against-git)) |
| **Attachments** | files and images you sent, to paste again or open |
| **Context and cost** | how full the context window is, the model and the estimated cost |
| **Tunnel** | the channels this tab belongs to |

Bordo reads the file where Claude Code records the conversation. No AI model is used. With other agents, it shows the state, attachments, tunnel and git check.

## Check against git

**Files** lists what the agent edited with its own tools. It can't see changes made by commands, by you or by another agent. **Check against git** covers those, which helps before you review or commit.

![Check against git: what the agent changed, what changed outside it, and the commits](img/conferir-git.gif)

It runs only when you click, and groups the result:

- **Touched by the agent and changed**: files the agent edited that differ from the last commit.
- **Changed outside Files**: changes that came from somewhere else.
- **Touched by the agent, no change in git**: already committed, reverted or ignored.
- **Commits since the conversation started**.

Click a file to see its changes. To refresh, click **Check again**.

Cais only runs git commands that read, and never writes to the repository. It uses the filters from your own git configuration, such as Git LFS, and not the ones defined inside the folder. It needs git 2.31 or newer. For submodules it compares only the commit, and Bordo says so when the project has one. [How this is enforced](architecture.md#security)

## Good to know

- `~` before a number means an estimate. The cost is also an estimate from the agent, not your bill.
- When a test result isn't clear, Evidence says so. Commands Cais didn't recognize are listed too, because one of them may be a test.
- **Open with the default app** opens common documents and images. It asks first for web pages, SVG and zip files, and never opens programs or scripts.
