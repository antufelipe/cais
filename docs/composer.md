# Message box (composer)

The text box of [Chat mode](#chat-mode), for writing to the agent. In the terminal there is only the agent's own prompt. The agent is still the real CLI in the terminal. The box only types into it for you: it pastes your text (bracketed paste, so line breaks don't send) and then presses Enter.

It comes and goes with Chat mode: the **Chat** button on the tab's card, **Ctrl+Shift+M**, or "Show this tab as chat" in the palette (Ctrl+K). The choice is remembered per conversation, and an option opens every Claude tab in Chat mode. Tabs of agents without Chat mode use the terminal's prompt.

One exception: a **held** queued message needs you, so its line (Send now, Edit, Remove) also shows under the terminal, without the box. **Edit** opens Chat mode.

## What it adds

| Feature | How |
|---|---|
| Multi-line writing | Enter sends and Shift+Enter starts a new line. The options (sliders icon) switch this to Ctrl+Enter sends. |
| History | ↑ on the first line brings back earlier messages and ↓ returns to your draft. History is shared by all tabs, keeps the last 200 messages, and can be cleared in the options. |
| `@file` | Typing `@` lists files from the tab's folder (`git ls-files` in a repository, otherwise a short scan that skips `node_modules`, `.venv`, `dist`…). ↑/↓ choose a file and Tab or Enter inserts `@path`. |
| Snippets | Ctrl+Space or the **Snippets** button opens a list. Save the current text under a name and insert it later. Variables: `{{projeto}}`, `{{pasta}}`, `{{data}}`, `{{hora}}`, `{{selecao}}` (terminal selection), `{{area}}` (clipboard text), `{{cursor}}` (where the caret lands). Any other `{{field}}` is a blank to fill: Tab jumps to the next one. |
| Attachments | Use the paperclip button, paste an image or a copied file into the box, or drop files on the tab. The file is saved as a normal [attachment](bordo.md) and its path goes into the box instead of the terminal prompt. |
| Send to several tabs | The destination button switches between **This tab**, **Whole group (N)** and a list of chosen tabs. One message goes to each of them. |
| Queue | While the agent is busy, a sent message waits above the box and goes out when it can. Each one shows why it is waiting, with **Send now**, **Edit** and **Remove**. Alt+Enter skips the queue. See [The queue](#the-queue). Turn it off in the options. |

## The queue

The queue lives in the Cais server and its database, not in the window. A message is only removed after Claude Code confirms it (the `UserPromptSubmit` hook), one at a time and in order.

| The message says | When it goes |
|---|---|
| goes when the turn ends | right after the current turn, however short |
| waiting for you to answer the permission / there's a menu open in the terminal | after you answer there. Cais never types over a dialog |
| goes when the limit is back | after the usage limit resets and Claude is free |
| the turn failed | when you dismiss the error, or with **Send now** |
| there's text in the terminal's box / you're typing in the terminal | when that box is empty and you stop |
| the agent didn't confirm | held. Check the terminal, then **Release** or **Remove** it |
| left over from before the app closed | held until you release it, so nothing is sent by surprise |

Closing the tab keeps your queued messages with the conversation. Resume it and they come back **held**: you decide whether to send. Messages put there by a bot show the plug icon and go away with the tab.

`/commands`, `!bash` and `#memory` lines don't start a turn, so they count as delivered after a moment. The queue needs hook-based states (Claude Code).

## Safety

- **Open dialog:** if the agent shows a dialog (trusting the folder, a permission prompt, a picker), the box sends nothing and points you to the terminal. Paste plus Enter would answer the dialog. In the folder-trust dialog the preselected answer is "No, exit".
- **Esc** in the box moves focus to the terminal, where menus and CLI shortcuts work as usual.
- **Ctrl+C** in an empty box interrupts the agent, like in the terminal.

## Chat mode

In a Claude Code tab, the **Chat** button on the tab's card (top right, next to the reader icon), the **Chat** button in the box's bar (or "Show this tab as chat" in the palette, Ctrl+K) covers the terminal with the conversation as chat. The terminal keeps running underneath at the same size and stays the source of truth. **Show terminal** brings it back instantly. You write to the agent through the message box, which only shows in Chat mode.

- **Live updates:** the server follows the conversation file and pushes only what is new over a WebSocket. A reply appears when each block finishes (Claude Code writes the file per block, not token by token). When you open the chat you see the last 12 turns. **Load earlier messages** pages back, and **Reader** opens the whole conversation.
- **Tools:** each tool call is one compact row with its name, a summary and a ✓ / ✗ / spinner. Click the row for the details:
  - Edit, MultiEdit and Write show a diff with line numbers (`+N −M` on the row).
  - Bash and PowerShell show the command and the output. A long output keeps its beginning and its end.
  - TodoWrite shows a checklist.
  - AskUserQuestion shows the options and the chosen answer.
  - Agent/Task shows the subagent's action count and its last tool.
  - Images and attachments show as a note with a count.
- **Copying:** select text and press Ctrl+C, or right-click for **Copy** / **Copy message** (the native window has no browser menu). Each message also has a copy button on hover.
- **Other lines:** slash commands, compaction (with its summary), background-task notices and command output show as small lines between the messages.
- **Working indicator:** "Claude working…" with the tool that is running right now, and an **Interrupt** button that sends Esc to the terminal.
- **Fork and /clear:** when the tab moves to a new conversation, the chat reloads it.

### Workflows and subagents (Tasks footer)

A thin **Tasks** row sits between the conversation and the message box. It shows up only when this conversation has something running or something that ended in the last 15 minutes (at most 6 workflows and 10 subagents).

- **Workflow chips:** name, current phase, active/started agents and the state (running, done, failed, stopped).
- **Subagent chips** (Agent/Task, background ones included): description, state and last tool.
- **Open a subagent:** its conversation replaces the chat list, with the same look, read-only. The first message is labelled **Request**, because it is the prompt from the agent that launched it. **← Back to the main conversation** returns, and the arrows (or `[` and `]`) go to the previous and next subagent. The view follows the subagent live.
- **Open a workflow:** its phases (done, in progress, up next) with their agents. Each agent opens its conversation in the same way, with a link back to the workflow, and `[` / `]` move between the workflow's agents.
- **Keyboard:** Tab reaches the chips, ← and → move between them, Enter opens one. In a view, Esc goes up one level (agent → workflow → main conversation).
- **Live, without polling in the page:** the server reads the session folder at most once a second and sends only the chips that changed, over the same chat WebSocket. When the subagent you are looking at changes, the page fetches only its new lines.
- **How the state is known:**
  - A workflow is done when Claude Code writes its final record.
  - A subagent is done when its metadata says it finished, or when its foreground call returns.
  - A background-task notice can also mark one as stopped or failed.
  - An interrupted agent counts as stopped.
  - Something with no end record and no activity for 30 minutes counts as stopped. A workflow killed together with Claude leaves no other trace.
  - When Claude exits in the tab, anything still marked as running shows as stopped.

### Permissions in the chat

When Claude asks for permission, a card shows the tool, the command or the diff, and the buttons. The menu is also open in the terminal at the same time: whichever answer comes first wins.

- **Deny and guide** denies and tells the agent, in your words, what to do instead. It goes with the denial, so the turn continues in the right direction.
- **While the chat is open,** Cais holds Claude's permission request (a `PermissionRequest` hook) and **Allow** / **Deny** go straight to Claude, with no key press. If nobody answers within 5 minutes, or you type in the terminal, or you close the chat, Cais lets go. Nothing is decided for you: the menu in the terminal decides, as usual.
- **Without the hook** (the request is no longer held, or the agent's state comes only from notifications), the buttons send the keys `1` (allow) and Esc (deny) to the terminal, as if you pressed them there.
- **Allow and don't ask again** shows only when Claude offered that option. It sends the key `2`.
- **Questions (AskUserQuestion):** with one single-choice question, each option is a button that sends its number. With several questions or multiple choice, and to type a different answer, use the terminal.
- **Plan approval (ExitPlanMode):** the card shows the plan. Approve or adjust it in the terminal.
- **Other dialogs** (folder trust, pickers) only show a "Show terminal" card.

### Remembering

- Chat mode is remembered per conversation, so it comes back after a reload or a restart.
- The box's options (sliders icon) have **Open Claude tabs in chat mode**, the default for conversations you haven't switched yet.

### Agents

Only agents whose conversation Cais can read, so Claude Code today. Codex, Cursor and Gemini stay in the terminal.

## Limits

- Outside chat mode, the terminal is still where output appears.
- The chat shows no token-by-token streaming and no thinking text (Claude Code stores thinking blocks empty). Subagent messages stay in the reader. Only their activity shows on the Agent row.
- "Load earlier" pages by turns, but never reads more than 4 MB of the file at once: in a long run with few prompts a page may start in the middle of a turn.
- Slash commands that open a picker (`/model`, `/resume`) are sent like any text. Answer the picker in the terminal.
- Preferences, snippets and history live in the Cais database (`/api/preferencias/compositor`). The queue lives in the database too. Drafts live only in the open window.
